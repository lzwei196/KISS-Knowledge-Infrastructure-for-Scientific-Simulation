"""The embedded window's private backend owns its HTTP and worker shutdown."""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from unittest import mock
import urllib.request

import pytest

from kiss_cli import app, cli, firstrun, gui, runtime_context, runtime_provenance


@pytest.fixture
def serving(monkeypatch, tmp_path):
    catalog = mock.MagicMock(models_dir=tmp_path / "models")
    catalog.__len__.return_value = 0
    monkeypatch.setattr(gui, "Catalog", mock.Mock(return_value=catalog))
    monkeypatch.setattr(gui.ki_guard, "enroll_catalogue", lambda _: {"errors": {}})
    monkeypatch.setattr(gui.settings, "apply_to_env", lambda: None)
    monkeypatch.setattr(firstrun, "data_dir", lambda: tmp_path / "app-state")
    monkeypatch.setattr(runtime_context, "identity", lambda: {"kind": "native"})
    monkeypatch.setattr(runtime_provenance, "capture", lambda: None)
    monkeypatch.setattr(gui.ki_updates, "active_library_root", lambda _: None)
    monkeypatch.setattr(gui.ki_updates, "UpdateManager", mock.Mock())
    monkeypatch.setattr(gui.obs_access, "refresh_catalogue", lambda: None)
    monkeypatch.setattr(gui.atexit, "register", mock.Mock())
    monkeypatch.setattr(gui.atexit, "unregister", mock.Mock())
    cleanup = mock.Mock()
    monkeypatch.setattr(gui, "_stop_everything", cleanup)
    return SimpleNamespace(root=tmp_path, cleanup=cleanup)


def test_real_loopback_server_stops_from_event_and_releases_listener(serving):
    ready = threading.Event()
    stop = threading.Event()
    outcome = {}

    def run():
        try:
            outcome["result"] = gui.serve(
                serving.root / "models", port=0, open_browser=False,
                workroot=serving.root / "work", auto_update=True,
                on_ready=lambda url: (outcome.update(url=url), ready.set()), stop_event=stop)
        except Exception as error:
            outcome["error"] = error
            ready.set()

    thread = threading.Thread(target=run)
    thread.start()
    try:
        assert ready.wait(5), outcome
        assert "error" not in outcome, outcome
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(outcome["url"], timeout=3) as response:
            assert response.status == 200
            assert b"GeoForge" in response.read()
    finally:
        stop.set()
        thread.join(5)
    assert not thread.is_alive()
    assert outcome.get("result") == 0, outcome
    serving.cleanup.assert_called_once()
    port = int(outcome["url"].split(":")[-1].rstrip("/"))
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=.2)


def test_failed_ready_report_preserves_original_error_and_cleans_once(serving, monkeypatch):
    original = PermissionError("status not writable")
    serving.cleanup.side_effect = RuntimeError("secondary shutdown failure")
    with pytest.raises(PermissionError) as raised:
        gui.serve(serving.root / "models", port=0, open_browser=False,
                  workroot=serving.root / "work", stop_event=threading.Event(),
                  on_ready=mock.Mock(side_effect=original))
    assert raised.value is original
    assert any("secondary shutdown failure" in note for note in original.__notes__)
    serving.cleanup.assert_called_once()


@pytest.mark.parametrize("command", ["", "stop\n"])
def test_initial_eof_or_stop_does_not_discover_or_start_models(tmp_path, monkeypatch, command):
    from kiss_cli import desktop_server
    monkeypatch.setattr(sys, "stdin", io.StringIO(command))
    discover = mock.Mock(side_effect=AssertionError("models must not start"))
    monkeypatch.setattr(app, "_ensure_models", discover)
    path = tmp_path / "status.json"
    assert desktop_server.run(path, "n" * 32) == 0
    assert json.loads(path.read_text())["state"] == "stopped"
    discover.assert_not_called()


def test_invalid_start_and_unwritable_report_exit_without_native_modal(tmp_path, monkeypatch):
    from kiss_cli import desktop_server
    monkeypatch.setattr(sys, "stdin", io.StringIO("not-a-start\n"))
    monkeypatch.setattr(app, "_write_windows_startup_report", mock.Mock(side_effect=OSError("read-only")))
    popup = mock.Mock(side_effect=AssertionError("child must never open a native popup"))
    monkeypatch.setattr(app, "_show_windows_startup_error", popup)
    cleanup = mock.Mock()
    monkeypatch.setattr(gui, "_stop_everything", cleanup)
    path = tmp_path / "status.json"
    assert desktop_server.run(path, "n" * 32) == 1
    result = json.loads(path.read_text())
    assert result["state"] == "failed" and result["error_type"] == "ValueError"
    assert "start command" in result["error"]
    assert "report_path" not in result
    assert result["nonce"] == "n" * 32 and result["pid"] == os.getpid()
    popup.assert_not_called()
    cleanup.assert_called_once()


def test_failed_status_and_report_are_redacted(tmp_path, monkeypatch):
    from kiss_cli import desktop_server
    secret = "test-desktop-token-123456"
    monkeypatch.setenv("TEST_DESKTOP_API_KEY", secret)
    monkeypatch.setattr(firstrun, "data_dir", lambda: tmp_path)
    path = tmp_path / "status.json"
    original = PermissionError(f"locked token={secret}")
    desktop_server._record_failure(path, {"nonce": "n" * 32, "pid": 123}, original,
                                   [RuntimeError(f"cleanup {secret}")])
    result = json.loads(path.read_text())
    report = Path(result["report_path"]).read_text(encoding="utf-8")
    assert secret not in path.read_text() + report
    assert "PermissionError" in result["error"] and "locked" in result["error"]
    assert "[redacted]" in report and "Cleanup error" in report


def test_discovery_failure_keeps_original_error_and_never_opens_child_popup(tmp_path, monkeypatch):
    from kiss_cli import desktop_server
    release = threading.Event()
    calls = []
    def read(_limit):
        if not calls:
            calls.append("start")
            return "start\n"
        release.wait(5)
        return ""
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(readline=read))
    monkeypatch.setattr(firstrun, "data_dir", lambda: tmp_path)
    original = PermissionError("catalogue cannot be read")
    monkeypatch.setattr(app, "_ensure_models", mock.Mock(side_effect=original))
    cleanup = mock.Mock(side_effect=RuntimeError("secondary cleanup failed"))
    monkeypatch.setattr(gui, "_stop_everything", cleanup)
    popup = mock.Mock(side_effect=AssertionError("no popup in child"))
    monkeypatch.setattr(app, "_show_windows_startup_error", popup)
    status = tmp_path / "status.json"
    try:
        assert desktop_server.run(status, "n" * 32) == 1
    finally:
        release.set()
    result = json.loads(status.read_text())
    assert result["state"] == "failed" and result["error_type"] == "PermissionError"
    assert "catalogue cannot be read" in result["error"]
    assert "secondary cleanup failed" in Path(result["report_path"]).read_text()
    cleanup.assert_called_once()
    popup.assert_not_called()


def test_private_dispatch_retains_global_models_and_uses_worker_wrapper(tmp_path, monkeypatch):
    from kiss_cli import desktop_server, shellenv
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(shellenv, "adopt", lambda: None)
    monkeypatch.setattr(runtime_provenance, "capture", lambda: None)
    run = mock.Mock(return_value=0)
    monkeypatch.setattr(desktop_server, "run", run)
    wrapper = mock.Mock(wraps=cli._worker_entry)
    monkeypatch.setattr(cli, "_worker_entry", wrapper)
    assert cli.main(["--models", str(tmp_path / "models"), "_desktop-server",
                     "--status", str(tmp_path / "status.json"), "--nonce", "n" * 32,
                     "--workroot", str(tmp_path / "work")]) == 0
    run.assert_called_once_with(tmp_path / "status.json", "n" * 32,
                                tmp_path / "models", tmp_path / "work")
    if os.name == "nt":
        assert wrapper.call_args.args[0] is cli.cmd_desktop_server


_CHILD = r'''
import sys
from pathlib import Path
from unittest import mock
from kiss_cli import app, cli, gui
marker = Path(sys.argv[1])
original = gui._stop_everything
def cleanup():
    original()
    with marker.open("a", encoding="utf-8") as stream:
        stream.write("cleanup\n")
gui._stop_everything = cleanup
with mock.patch.object(gui.ki_guard, "enroll_catalogue", return_value={"errors": {}}), \
     mock.patch.object(gui.obs_access, "refresh_catalogue"), \
     mock.patch.object(app, "_show_windows_startup_error", side_effect=AssertionError("no child popup")):
    raise SystemExit(cli.main(sys.argv[2:]))
'''


@pytest.mark.parametrize("ending", ["stop", "eof"])
def test_real_child_control_pipe_waits_for_start_then_serves_and_exits(tmp_path, ending):
    # KI enrollment is a dependency fixture, not an accepted/scientific KI.
    # Child CLI dispatch, stdin control, HTTP server and cleanup are real.
    models = tmp_path / "models"
    models.mkdir()
    status = tmp_path / "status.json"
    marker = tmp_path / "cleanup.log"
    env = dict(os.environ)
    env.update(PYTHONDONTWRITEBYTECODE="1", GEOFORGE_DATABASE_OFFLINE="1",
               GEOFORGE_APP_DATA_DIR=str(tmp_path / "app-state"),
               GEOFORGE_FLOW_KEYS=str(tmp_path / "keys"),
               GEOFORGE_FLOW_REGISTRY=str(tmp_path / "registry"),
               GEOFORGE_KI_GUARD_HOME=str(tmp_path / "guard"),
               GEOFORGE_KI_VERIFICATION_HOME=str(tmp_path / "verification"))
    # The base interpreter has one process, like the frozen EXE. Windows venv
    # launchers introduce an extra process; their PID differs from the service.
    command = [sys._base_executable, "-B", "-c", _CHILD, str(marker), "--models", str(models),
               "_desktop-server", "--status", str(status), "--nonce", "n" * 32,
               "--workroot", str(tmp_path / "work")]
    proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, env=env, text=True,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    latest = {}
    def until_state(wanted):
        nonlocal latest
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if status.exists():
                latest = json.loads(status.read_text())
                if latest["state"] == wanted:
                    return latest
            assert proc.poll() is None, (proc.returncode, latest, proc.stderr.read())
            time.sleep(.025)
        pytest.fail(f"no {wanted} status: {latest}")
    try:
        until_state("starting")
        assert not (tmp_path / "work").exists()
        proc.stdin.write("start\n")
        proc.stdin.flush()
        ready = until_state("ready")
        assert ready["pid"] == proc.pid and ready["nonce"] == "n" * 32
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(ready["url"], timeout=3) as response:
            assert response.status == 200
        if ending == "stop":
            proc.stdin.write("stop\n")
            proc.stdin.flush()
        else:
            proc.stdin.close()
        assert proc.wait(timeout=8) == 0, (latest, proc.stderr.read())
        assert json.loads(status.read_text())["state"] == "stopped"
        assert marker.read_text().splitlines() == ["cleanup"]
        port = int(ready["url"].split(":")[-1].rstrip("/"))
        with pytest.raises(OSError):
            socket.create_connection(("127.0.0.1", port), timeout=.2)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            if stream is not None:
                stream.close()
