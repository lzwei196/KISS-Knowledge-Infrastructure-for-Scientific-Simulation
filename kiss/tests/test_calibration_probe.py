"""Capability inspection must never initialize numerical DLLs in HTTP threads."""
import copy
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from kiss_cli import calibration, cli, execution, gui, sessions


@pytest.fixture
def framework(tmp_path, monkeypatch):
    root = tmp_path / "framework"
    for relative in ("calibration_kit/__init__.py",
                     "calibration_kit/CALIBRATION_YAML_SCHEMA.md",
                     "calibration_kit/CALIBRATION_FRAMEWORK_DESIGN.md"):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# Capability fixture; no optimizer or model.\n", encoding="utf-8")
    monkeypatch.setenv("GEOFORGE_CALIBRATION_FRAMEWORK", str(root))
    monkeypatch.setattr(calibration, "_PROBE_CACHE", None)
    return root


def verified(root, *, ready=True):
    status = {
        "available": True, "ready": ready,
        "repository": calibration.FRAMEWORK_REPOSITORY,
        "commit": calibration.FRAMEWORK_COMMIT,
        "engine_root": str(root), "mode": "shared-engine", "probe_state": "verified",
        "dependencies": {name: {"available": True, "version": "fixture"}
                         for name in calibration.REQUIRED_DEPENDENCIES},
        "backend_modules": {name: {"available": True} for name in calibration.BACKEND_MODULES},
    }
    if not ready:
        status["backend_modules"]["spotpy.database.ram"] = {
            "available": False, "error": "Fixture cannot discover RAM writer"}
    return status


def result(status):
    return execution.ProcessRun("succeeded" if status["ready"] else "failed",
                                0 if status["ready"] else 1, json.dumps(status))


@pytest.mark.parametrize("ready", [True, False])
def test_verified_ready_and_exit_one_unready_are_cached_as_evidence(framework, monkeypatch, ready):
    launch = Mock(return_value=result(verified(framework, ready=ready)))
    monkeypatch.setattr(execution, "run_process", launch)
    first = calibration.framework_status()
    first["dependencies"]["numpy"]["available"] = False
    second = calibration.framework_status()
    assert second == verified(framework, ready=ready)
    assert launch.call_count == 1
    command = launch.call_args.args[0]
    assert command == [sys.executable, "-m", "kiss_cli", "calibration-status"]
    assert launch.call_args.kwargs["timeout"] == 15
    assert launch.call_args.kwargs["env"]["GEOFORGE_CALIBRATION_FRAMEWORK"] == str(framework)
    assert launch.call_args.kwargs["env"]["PYTHONDONTWRITEBYTECODE"] == "1"


def test_probe_cache_expires_and_changes_with_framework_binding(framework, tmp_path, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(calibration.time, "monotonic", lambda: now[0])
    launch = Mock(return_value=result(verified(framework)))
    monkeypatch.setattr(execution, "run_process", launch)
    calibration.framework_status()
    now[0] += calibration._PROBE_READY_TTL + 1
    calibration.framework_status()
    assert launch.call_count == 2
    other = tmp_path / "other-framework"
    monkeypatch.setattr(calibration, "framework_root", lambda: other)
    launch.return_value = result(verified(other))
    assert calibration.framework_status()["engine_root"] == str(other)
    assert launch.call_count == 3


@pytest.mark.parametrize("process,kind", [
    (execution.ProcessRun("not_launched", None), "not_launched"),
    (execution.ProcessRun("timed_out", None), "timeout"),
    (execution.ProcessRun("failed", 2, "{}"), "failed"),
    (execution.ProcessRun("succeeded", 0, "not json"), "invalid_output"),
    (execution.ProcessRun("succeeded", 0, '{"ready":true}'), "invalid_output"),
])
def test_probe_failures_do_not_invent_missing_dependencies(framework, monkeypatch, process, kind):
    launch = Mock(return_value=process)
    monkeypatch.setattr(execution, "run_process", launch)
    state = calibration.framework_status()
    assert state["ready"] is False and state["available"] is True
    assert state["probe_state"] == "error" and state["probe_error"]["kind"] == kind
    assert state["dependencies"] == state["backend_modules"] == {}
    assert "not verified" in state["probe_error"]["message"]
    assert calibration.framework_status() == state
    assert launch.call_count == 1
    assert calibration._PROBE_CACHE[1] <= calibration.time.monotonic() + calibration._PROBE_FAILURE_TTL


@pytest.mark.parametrize("alter", [
    lambda value: value.update(engine_root="different framework"),
    lambda value: value["dependencies"]["numpy"].update(available=False),
    lambda value: value.update(ready="true"),
    lambda value: value["backend_modules"].pop("spotpy.database.ram"),
])
def test_inconsistent_probe_evidence_fails_closed(framework, monkeypatch, alter):
    state = verified(framework)
    alter(state)
    monkeypatch.setattr(execution, "run_process", Mock(return_value=result(state)))
    assert calibration.framework_status()["probe_error"]["kind"] == "invalid_output"


def test_concurrent_requests_share_one_child(framework, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    def probe(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        return result(verified(framework))
    launch = Mock(side_effect=probe)
    monkeypatch.setattr(execution, "run_process", launch)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(calibration.framework_status)
        assert entered.wait(5)
        second = pool.submit(calibration.framework_status)
        release.set()
        assert first.result(timeout=5) == second.result(timeout=5) == verified(framework)
    assert launch.call_count == 1


def test_real_timeout_reaps_child(framework, monkeypatch):
    monkeypatch.setattr(calibration, "_PROBE_TIMEOUT", .1)
    before = set(execution.LIVE_PROCESSES)
    state = calibration._framework_probe(
        framework, [sys.executable, "-c", "import time; time.sleep(30)"], dict(os.environ))
    assert state["probe_error"]["kind"] == "timeout"
    assert set(execution.LIVE_PROCESSES) == before


def test_cli_uses_direct_probe_without_recursion_or_startup_scans(framework, monkeypatch, capsys):
    from kiss_cli import runtime_provenance, shellenv
    state = verified(framework)
    state["engine_root"] = str(framework / "\U0001f30f-framework")
    direct = Mock(return_value=state)
    monkeypatch.setattr(calibration, "framework_status_direct", direct)
    forbidden = Mock(side_effect=AssertionError("diagnostic child must not recurse or scan startup state"))
    monkeypatch.setattr(calibration, "framework_status", forbidden)
    monkeypatch.setattr(shellenv, "adopt", forbidden)
    monkeypatch.setattr(runtime_provenance, "capture", forbidden)
    assert cli.main(["calibration-status"]) == 0
    output = capsys.readouterr().out
    assert output.isascii()  # Round-trips through a frozen Windows cp936 pipe.
    assert json.loads(output) == state
    direct.assert_called_once_with()


def test_probe_failure_run_and_prompt_keep_unknown_distinct_from_missing(framework, tmp_path, monkeypatch):
    state = calibration._probe_failure(framework, "timeout", "Capability check timed out; usability not verified.")
    monkeypatch.setattr(calibration, "framework_status", lambda: copy.deepcopy(state))
    with pytest.raises(RuntimeError, match="Capability check timed out"):
        calibration.run_project(project=tmp_path, ki_name="Demo", ki_path=tmp_path,
                                obs_shape_by_var={"Q": "point"})
    prompt = calibration.prompt_block(tmp_path)
    assert "usability has not been verified" in prompt
    assert "not ready in this build" not in prompt
    assert not list((tmp_path / "calibration/runs").iterdir())


def test_threaded_ki_selection_probes_in_child_and_keeps_http_responsive(framework, tmp_path, monkeypatch):
    workroot = tmp_path / "work"
    session = sessions.create(workroot)
    real_import = calibration.importlib.import_module
    def import_module(name, *args, **kwargs):
        if name.split(".", 1)[0] in {"numpy", "spotpy", "pymoo"}:
            raise AssertionError("numerical library imported into HTTP process: " + name)
        return real_import(name, *args, **kwargs)
    monkeypatch.setattr(calibration.importlib, "import_module", import_module)
    launch = Mock(wraps=execution.run_process)
    monkeypatch.setattr(execution, "run_process", launch)
    class Handler(gui.Handler):
        catalog = SimpleNamespace(models_dir=tmp_path / "models")
        repo_root = library_root = tmp_path
        _validate_binding = lambda self, req: None
        _browser_write_allowed = lambda self: (True, "")
    Handler.workroot = workroot
    server = gui.GeoForgeHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with closing(HTTPConnection(*server.server_address, timeout=25)) as connection:
            connection.request("POST", f"/api/session/{session['id']}/update",
                               body=json.dumps({"models": []}),
                               headers={"Content-Type": "application/json"})
            response = connection.getresponse()
            assert response.status == 200, response.read()
            assert json.loads(response.read())["models"] == []
        with closing(HTTPConnection(*server.server_address, timeout=3)) as connection:
            connection.request("GET", "/api/runtime/identity")
            response = connection.getresponse()
            assert response.status == 200
            response.read()
            connection.request("GET", f"/api/session/{session['id']}/calibration")
            response = connection.getresponse()
            assert response.status == 200
            state = json.loads(response.read())
        assert state["probe_state"] == "verified", state
        assert set(state["dependencies"]) == set(calibration.REQUIRED_DEPENDENCIES)
        assert launch.call_count == 1
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)
    assert not thread.is_alive()
