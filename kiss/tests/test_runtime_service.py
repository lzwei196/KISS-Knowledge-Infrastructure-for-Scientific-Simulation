"""The assistant boundary preserves Desktop evidence without exposing private UI data.

All projects and signatures are synthetic. These checks exercise the shared
Flow/status readers; no database, model or native preflight runs during reads.
Flow's external synchronization lock is allowed, but project files are immutable.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import socket
import subprocess
import urllib.request

import pytest

from kiss_cli import flowgate, obs_access, project_status, projectrun
from kiss_cli import setup as setup_flow
from kiss_cli.runtime_service import MAX_RESPONSE_BYTES, RuntimeService, ServiceError
from .test_project_verification import case, pv, _passing, _forbid_checks


PRIVATE = "private-token-and-extraction-code-7ef97b"
PRIVATE_URL = "https://private.example.invalid/download?token=" + PRIVATE


@pytest.fixture
def service_case(case, monkeypatch, tmp_path):
    project, ki, man, cfg, config = case
    monkeypatch.setenv("GEOFORGE_FLOW_REGISTRY", str(tmp_path / "host-registry"))
    flow = flowgate.load()
    ctx = flow.states.FlowContext.load(project)
    ctx.state = flow.states.State.PLANNING
    ctx.selected_kis = [ki.name]
    ctx.save()
    return project, ki, man, cfg, config


def _project_bytes(project):
    return {p.relative_to(project).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in project.rglob("*") if p.is_file()}


def _forbid_external_work(monkeypatch):
    def forbidden(*_args, **_kwargs):
        pytest.fail("Read-only service attempted network, credentials or execution")

    for name in ("get_secret", "set_secret", "delete_secret"):
        monkeypatch.setattr(obs_access.secret_store, name, forbidden)
    for name in ("token", "token_configured", "search_catalogue", "refresh_catalogue", "Client"):
        monkeypatch.setattr(obs_access, name, forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(urllib.request, "urlopen", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    _forbid_checks(monkeypatch)


def _inspect(service):
    return service.call("inspect_project", {"project_id": service.project_id})


def test_capabilities_do_not_probe_credentials_or_equate_detection_with_readiness(service_case, monkeypatch):
    project, *_ = service_case
    _forbid_external_work(monkeypatch)
    actual_find = importlib.util.find_spec

    def find(name, *args, **kwargs):
        if name == "rasterio":
            return None
        return actual_find(name, *args, **kwargs)

    monkeypatch.setattr(importlib.util, "find_spec", find)
    before = _project_bytes(project)
    service = RuntimeService(project)
    reply = service.call("get_capabilities", {})
    assert reply["schema_version"] == "geoforge.runtime.v1"
    assert reply["ok"] is True
    result = reply["result"]
    assert result["project_id"] == service.project_id
    assert {op["name"] for op in result["operations"]} == {"get_capabilities", "inspect_project", "inspect_bindings"}
    assert result["mutation_operations"] is False
    assert result["dependencies"]["rasterio"] == {"detection": "missing", "usability": "not_checked"}
    assert all(row["usability"] == "not_checked" for row in result["dependencies"].values())
    assert result["database"] == {
        "integration": "implemented", "exposure": "not_exposed",
        "authentication": "not_checked", "connectivity": "not_checked",
    }
    assert _project_bytes(project) == before


def test_dependency_discovery_failure_is_unknown_without_leaking_exception(service_case, monkeypatch):
    project, *_ = service_case
    actual_find = importlib.util.find_spec

    def find(name, *args, **kwargs):
        if name == "rasterio":
            raise OSError(PRIVATE_URL)
        return actual_find(name, *args, **kwargs)

    monkeypatch.setattr(importlib.util, "find_spec", find)
    _forbid_external_work(monkeypatch)
    reply = RuntimeService(project).call("get_capabilities", {})
    assert reply["ok"] is True
    assert reply["result"]["dependencies"]["rasterio"] == {
        "detection": "unknown", "usability": "not_checked",
    }
    assert PRIVATE not in json.dumps(reply)


def test_returned_capabilities_cannot_mutate_future_operation_contracts(service_case):
    project, *_ = service_case
    service = RuntimeService(project)
    result = service.call("get_capabilities", {})["result"]
    result["operations"][0]["name"] = "approve"
    result["operations"][0]["input_schema"]["properties"]["private"] = PRIVATE
    result["operations"].clear()
    result["mutation_operations"] = True
    fresh = service.call("get_capabilities", {})
    assert fresh["ok"] is True
    assert {row["name"] for row in fresh["result"]["operations"]} == {"get_capabilities", "inspect_project", "inspect_bindings"}
    assert fresh["result"]["mutation_operations"] is False
    assert PRIVATE not in json.dumps(fresh)


def test_oversized_result_is_replaced_by_a_bounded_error(service_case, monkeypatch):
    project, *_ = service_case
    service = RuntimeService(project)
    # A future result provider must still pass the common UTF-8 byte limit.
    monkeypatch.setattr(service, "get_capabilities", lambda: {"excess": "海" * MAX_RESPONSE_BYTES})
    reply = service.call("get_capabilities", {})
    assert not reply["ok"] and reply["error"]["code"] == "response_too_large"
    assert "result" not in reply
    assert len(json.dumps(reply, ensure_ascii=False).encode("utf-8")) < MAX_RESPONSE_BYTES


def test_inspection_matches_shared_desktop_facts_and_never_rewrites_project(service_case, monkeypatch):
    project, ki, *_ = service_case
    _forbid_external_work(monkeypatch)
    desktop = project_status.snapshot(project)
    before = _project_bytes(project)
    reply = _inspect(RuntimeService(project))
    assert reply["ok"] is True, reply
    result = reply["result"]
    assert result["selected_kis"] == [ki.name]
    for key in ("flow_state", "stage", "status", "next_actor", "execution_complete",
                "saved_flow_completed", "preflight_currentness", "scientific_validation",
                "data_preparation_complete", "completion_scope", "ready_to_start"):
        assert result["progress"][key] == desktop["progress"][key]
    for key in ("available", "total", "severity"):
        assert result["data"][key] == desktop["data_summary"][key]
    assert result["kis"][0]["verification"] == {"state": "unverified", "can_run": False}
    assert result["kis"][0]["identity"] is None
    assert _project_bytes(project) == before


def test_reported_ki_selection_cannot_introduce_an_identity_lookup(service_case, monkeypatch):
    project, *_ = service_case
    ctx = flowgate.load().states.FlowContext.load(project)
    ctx.selected_kis = []
    ctx.save()
    (project / "runs" / projectrun.STATE_FILE).write_text(
        json.dumps({"selected_kis": ["InjectedKI"], "summary": PRIVATE}), encoding="utf-8")
    assert project_status.snapshot(project)["progress"]["selected_kis"] == ["InjectedKI"]

    def forbidden(*args, **kwargs):
        pytest.fail("An agent report introduced a selected KI identity lookup")

    monkeypatch.setattr(pv, "status", forbidden)
    _forbid_external_work(monkeypatch)
    before = _project_bytes(project)
    reply = _inspect(RuntimeService(project))
    assert reply["ok"] is True, reply
    assert reply["result"]["selected_kis"] == [] and reply["result"]["kis"] == []
    assert "InjectedKI" not in json.dumps(reply) and PRIVATE not in json.dumps(reply)
    assert _project_bytes(project) == before


def test_report_and_pending_review_content_never_cross_assistant_boundary(service_case, monkeypatch):
    project, *_ = service_case
    report = {"status": "failed", "summary": PRIVATE, "goal": PRIVATE_URL,
              "private_manual_delivery": {"extraction_code": PRIVATE}, "token": PRIVATE}
    (project / "runs" / projectrun.STATE_FILE).write_text(json.dumps(report), encoding="utf-8")
    setup_flow.request_user(project, {
        "kind": "login", "title": PRIVATE, "message": PRIVATE_URL,
        "url": PRIVATE_URL, "command": PRIVATE, "resume_hint": PRIVATE,
    })
    desktop = project_status.snapshot(project)
    assert PRIVATE in json.dumps(desktop)
    _forbid_external_work(monkeypatch)
    before = _project_bytes(project)
    reply = _inspect(RuntimeService(project))
    assert reply["ok"] is True, reply
    assert reply["result"]["progress"]["status"] == desktop["progress"]["status"]
    encoded = json.dumps(reply)
    assert PRIVATE not in encoded and "private.example.invalid" not in encoded
    assert "request" not in reply["result"] and "summary" not in reply["result"]["progress"]
    assert _project_bytes(project) == before


@pytest.mark.parametrize("fault", ["raise", "projection_error"])
def test_raw_status_errors_are_replaced_by_fixed_protocol_error(service_case, monkeypatch, fault):
    project, *_ = service_case
    snapshot = project_status.snapshot(project)

    def broken(*args, **kwargs):
        if fault == "raise":
            raise ValueError(PRIVATE_URL)
        return {**snapshot, "errors": [PRIVATE_URL]}

    monkeypatch.setattr(project_status, "snapshot", broken)
    reply = _inspect(RuntimeService(project))
    assert reply["ok"] is False
    assert reply["error"]["code"] == "project_status_unavailable"
    assert PRIVATE not in json.dumps(reply)


@pytest.mark.parametrize("operation,arguments,code", [
    ("get_capabilities", {"project": PRIVATE_URL}, "invalid_arguments"),
    ("get_capabilities", None, "invalid_arguments"),
    ("get_capabilities", [], "invalid_arguments"),
    ("inspect_project", {}, "invalid_arguments"),
    ("inspect_project", {"project_id": 123}, "invalid_arguments"),
    ("inspect_project", {"project_id": "other-project"}, "project_mismatch"),
    ("approve", {}, "unknown_operation"),
    ("run_ki_tool", {"command": PRIVATE_URL}, "unknown_operation"),
])
def test_only_declared_read_operations_and_exact_arguments_are_accepted(service_case, operation, arguments, code):
    project, *_ = service_case
    before = _project_bytes(project)
    reply = RuntimeService(project).call(operation, arguments)
    assert reply["ok"] is False
    assert reply["error"]["code"] == code
    assert PRIVATE not in json.dumps(reply)
    assert _project_bytes(project) == before


def test_project_argument_cannot_redirect_a_bound_connection(service_case, tmp_path):
    project, *_ = service_case
    service = RuntimeService(project)
    other = tmp_path / "other-project"
    other.mkdir()
    before = _project_bytes(project)
    reply = service.call("inspect_project", {"project_id": service.project_id, "project": str(other)})
    assert not reply["ok"] and reply["error"]["code"] == "invalid_arguments"
    assert _project_bytes(project) == before and not list(other.iterdir())


@pytest.mark.parametrize("kind", ["relative", "missing", "file"])
def test_binding_requires_an_existing_absolute_project_directory(tmp_path, kind):
    target = tmp_path / "missing"
    if kind == "relative":
        target = Path("relative-project")
    elif kind == "file":
        target.write_text("not a project", encoding="utf-8")
    with pytest.raises(ServiceError) as error:
        RuntimeService(target)
    assert error.value.code == "invalid_project"


def test_unrelated_launch_directory_does_not_change_selected_project(tmp_path, monkeypatch):
    project = (tmp_path / "地理 project with spaces").resolve()
    project.mkdir()
    monkeypatch.setenv("GEOFORGE_FLOW_KEYS", str(tmp_path / "keys"))
    monkeypatch.setenv("GEOFORGE_FLOW_REGISTRY", str(tmp_path / "registry"))
    flowgate.load().states.FlowContext.load(project).save()
    service = RuntimeService(project)
    elsewhere = tmp_path / "launch"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    _forbid_external_work(monkeypatch)
    result = _inspect(service)
    assert result["ok"] is True
    assert RuntimeService(project).project_id == service.project_id
    assert result["result"]["progress"]["flow_state"] == "NEW"
    assert not list(elsewhere.iterdir())


@pytest.mark.parametrize("damage", ["missing", "forged"])
def test_missing_or_forged_flow_state_cannot_look_like_a_ready_project(service_case, damage):
    project, *_ = service_case
    state = project / "runs/flow-state.json"
    if damage == "missing":
        state.unlink()
    else:
        doc = json.loads(state.read_text(encoding="utf-8"))
        doc["state"] = "COMPLETED"
        doc["selected_kis"] = [PRIVATE]
        state.write_text(json.dumps(doc), encoding="utf-8")
    before = _project_bytes(project)
    reply = _inspect(RuntimeService(project))
    assert reply["ok"] is False
    assert reply["error"]["code"] == ("project_state_missing" if damage == "missing" else "project_status_unavailable")
    assert PRIVATE not in json.dumps(reply)
    assert _project_bytes(project) == before


@pytest.mark.parametrize("missing", ["key", "registry"])
def test_workspace_signature_alone_cannot_replace_host_authority(service_case, monkeypatch, tmp_path, missing):
    project, *_ = service_case
    # Point at empty isolated host state. Never delete actual keys or registry
    # data, and do not let inspection create replacement signing material.
    isolated = tmp_path / ("empty-" + missing)
    variable = "GEOFORGE_FLOW_KEYS" if missing == "key" else "GEOFORGE_FLOW_REGISTRY"
    monkeypatch.setenv(variable, str(isolated))
    before = _project_bytes(project)
    reply = _inspect(RuntimeService(project))
    assert not reply["ok"] and reply["error"]["code"] == "project_status_unavailable"
    assert _project_bytes(project) == before
    if missing == "key":
        assert not isolated.exists()
    else:
        assert all(p.name.endswith(".state.lock") for p in isolated.rglob("*") if p.is_file())


def test_concurrent_flow_change_does_not_publish_mixed_project_observations(service_case, monkeypatch):
    project, *_ = service_case
    original = project_status.snapshot

    def changing(*args, **kwargs):
        result = original(*args, **kwargs)
        ctx = flowgate.load().states.FlowContext.load(project)
        ctx.state = flowgate.load().states.State.REPLAN_REQUIRED
        ctx.save()
        return result

    monkeypatch.setattr(project_status, "snapshot", changing)
    reply = _inspect(RuntimeService(project))
    assert not reply["ok"] and reply["error"]["code"] == "project_changed"
    assert "result" not in reply


def test_changed_host_registry_cannot_leave_a_stale_workspace_signature_current(service_case, monkeypatch):
    project, *_ = service_case
    original = project_status.snapshot
    before = _project_bytes(project)

    def changing(*args, **kwargs):
        result = original(*args, **kwargs)
        registry = flowgate.load().receipts.registry_entry(project)
        doc = json.loads(registry.read_text(encoding="utf-8"))
        doc["current"]["state"] = "f" * 64
        doc["private_note"] = PRIVATE_URL
        registry.write_text(json.dumps(doc), encoding="utf-8")
        return result

    monkeypatch.setattr(project_status, "snapshot", changing)
    reply = _inspect(RuntimeService(project))
    assert not reply["ok"]
    assert reply["error"]["code"] in {"project_changed", "project_status_unavailable"}
    assert "result" not in reply and PRIVATE not in json.dumps(reply)
    assert _project_bytes(project) == before


@pytest.mark.parametrize("name", ["../outside", "bad/name", "bad\\name", ".", "..", "X" * 129])
def test_invalid_selected_ki_names_are_rejected_before_identity_lookup(service_case, monkeypatch, name):
    project, *_ = service_case
    ctx = flowgate.load().states.FlowContext.load(project)
    ctx.selected_kis = [name]
    ctx.save()
    calls = []
    monkeypatch.setattr(pv, "status", lambda *a, **k: calls.append(a) or pytest.fail("Invalid KI reached lookup"))
    before = _project_bytes(project)
    reply = _inspect(RuntimeService(project))
    assert reply["ok"] is False
    assert not calls
    assert _project_bytes(project) == before


@pytest.mark.parametrize("damage", [None, "runtime", "forged_receipt"])
def test_only_current_authenticated_verification_exposes_identity(service_case, monkeypatch, damage):
    project, ki, man, cfg, config = service_case
    _passing(monkeypatch)
    verified = pv.verify(project, ki, man)
    assert verified["ok"], verified
    receipt = verified["receipt"]
    if damage == "runtime":
        cfg.python = str(project / "different-python")
        config.write_text(cfg.dumps(), encoding="utf-8")
    elif damage == "forged_receipt":
        location = pv._receipt_path(project, ki.name)
        forged = json.loads(location.read_text(encoding="utf-8"))
        forged["ki_content_digest"] = "f" * 64
        forged["detail"] = PRIVATE_URL
        location.write_text(json.dumps(forged), encoding="utf-8")
    _forbid_external_work(monkeypatch)
    before = _project_bytes(project)
    result = _inspect(RuntimeService(project))
    assert result["ok"] is True, result
    row = result["result"]["kis"][0]
    assert row["name"] == ki.name
    if damage is None:
        assert row["verification"] == {"state": "verified", "can_run": True}
        assert row["identity"] == {
            "ki_sha256": receipt["ki_content_digest"],
            "runtime_binding_sha256": receipt["runtime_identity"],
            "manifest_sha256": receipt["effective_manifest_digest"],
        }
    else:
        assert row["verification"] == {"state": "stale", "can_run": False}
        assert row["identity"] is None
    assert PRIVATE not in json.dumps(result)
    assert _project_bytes(project) == before
