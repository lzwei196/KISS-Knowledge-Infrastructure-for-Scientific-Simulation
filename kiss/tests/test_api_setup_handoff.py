"""A setup blocker needs a real request and must stop further agent work."""
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from kiss_cli import api, projectrun, setup


PROVIDER = api.ApiProvider(name="setup-fixture", label="Setup fixture", wire="openai",
                          base_url="https://example.invalid", env_key="SETUP_FIXTURE_KEY",
                          models={"fixture": "fixture"}, default_model="fixture")
REQUEST = {"kind": "download", "title": "Provide the official release",
           "message": "Complete the protected download and place the archive in user-files.",
           "url": "https://example.invalid/official-release"}


@pytest.fixture
def workspace(tmp_path):
    ki, work = tmp_path / "ki", tmp_path / "work"
    ki.mkdir()
    work.mkdir()
    return SimpleNamespace(root=ki), SimpleNamespace(root=work)


def call(name, args, ident="first"):
    return ident, name, args


def run_calls(workspace, monkeypatch, calls, *, execute=None):
    ki, cfg = workspace
    monkeypatch.setenv("SETUP_FIXTURE_KEY", "fixture-only")
    turn = Mock(side_effect=[
        ("", calls, {"role": "assistant", "content": "", "tool_calls": []}),
        ("Provider finished.", [], {"role": "assistant", "content": "Provider finished."}),
    ])
    monkeypatch.setattr(api, "_openai_turn", turn)
    monkeypatch.setattr(api, "tool_schemas", lambda *a, **k: [])
    tool = Mock(wraps=api.execute_tool) if execute is None else Mock(side_effect=execute)
    monkeypatch.setattr(api, "execute_tool", tool)
    output = "".join(api.run(PROVIDER, ki, cfg, "Fixture system", "Fixture setup",
                             setup_mode=True, presentation="log"))
    return output, turn, tool


@pytest.mark.parametrize("request_doc", [None, {}, {**REQUEST, "status": "ready"},
                                         {"kind": "download", "title": "Missing message"}])
def test_setup_cannot_report_waiting_without_a_current_action(workspace, request_doc):
    ki, cfg = workspace
    projectrun.report(cfg.root, {"stage": "software", "status": "working", "summary": "Checking"})
    progress = cfg.root / "runs/project-run.json"
    before = progress.read_bytes()
    if request_doc is not None:
        (cfg.root / setup.REQUEST_FILE).write_text(json.dumps(request_doc), encoding="utf-8")
    with pytest.raises(api.ToolError, match="request_user_action"):
        api.execute_tool("report_project_progress", {
            "stage": "software", "status": "waiting_for_user", "summary": "Need a download"},
            ki, cfg, setup_mode=True)
    assert progress.read_bytes() == before


def test_setup_progress_accepts_a_real_outstanding_request(workspace):
    ki, cfg = workspace
    setup.request_user(cfg.root, REQUEST)
    api.execute_tool("report_project_progress", {
        "stage": "software", "status": "waiting_for_user", "summary": "Waiting for the release"},
        ki, cfg, setup_mode=True)
    assert projectrun.load(cfg.root)["status"] == "waiting_for_user"


def test_historical_request_cannot_back_setup_waiting(workspace, monkeypatch):
    ki, cfg = workspace
    setup.request_user(cfg.root, REQUEST)
    monkeypatch.setattr(setup, "_request_history", lambda *a: {"status": "historical"})
    with pytest.raises(api.ToolError, match="request_user_action"):
        api.execute_tool("report_project_progress", {
            "stage": "software", "status": "waiting_for_user", "summary": "Old request"},
            ki, cfg, setup_mode=True)
    assert not (cfg.root / "runs/project-run.json").exists()


def test_project_progress_contract_is_unchanged(workspace):
    ki, cfg = workspace
    api.execute_tool("report_project_progress", {
        "stage": "understanding", "status": "waiting_for_user", "summary": "Existing project contract"},
        ki, cfg, project_mode=True)
    assert projectrun.load(cfg.root)["status"] == "waiting_for_user"


@pytest.mark.parametrize("payload", [
    {}, {**REQUEST, "message": "  "}, {**REQUEST, "title": 12},
    {**REQUEST, "kind": "invented"}, {**REQUEST, "kind": []},
])
def test_malformed_setup_request_does_not_persist_false_waiting(workspace, payload):
    ki, cfg = workspace
    with pytest.raises(api.ToolError, match="request_user_action"):
        api.execute_tool("request_user_action", payload, ki, cfg, setup_mode=True)
    assert not (cfg.root / setup.REQUEST_FILE).exists()
    assert not (cfg.root / "runs/project-run.json").exists()


@pytest.mark.parametrize("method", ["request_user_action", "write_work_file"])
def test_valid_setup_request_stops_the_batch_and_next_model_turn(workspace, monkeypatch, method):
    ki, cfg = workspace
    args = REQUEST if method == "request_user_action" else {
        "path": setup.REQUEST_FILE, "content": json.dumps({**REQUEST, "status": "waiting"})}
    output, turn, tool = run_calls(workspace, monkeypatch, [call(method, args),
        call("write_work_file", {"path": "should-not-run.txt", "content": "unwanted work"}, "later")])
    assert turn.call_count == 1
    assert tool.call_count == 1
    assert "waiting for your answer" in output
    assert setup.request(cfg.root)["status"] == "waiting"
    assert not (cfg.root / "should-not-run.txt").exists()


@pytest.mark.parametrize("payload", [{}, {**REQUEST, "message": ""}])
def test_invalid_request_does_not_stop_later_tool_or_provider_recovery(workspace, monkeypatch, payload):
    _, cfg = workspace
    _, turn, tool = run_calls(workspace, monkeypatch, [call("request_user_action", payload),
        call("write_work_file", {"path": "recovery.txt", "content": "inspect next"}, "later")])
    assert turn.call_count == 2 and tool.call_count == 2
    assert (cfg.root / "recovery.txt").read_text() == "inspect next"
    assert not (cfg.root / setup.REQUEST_FILE).exists()


@pytest.mark.parametrize("content", ["not JSON", "{}", json.dumps({**REQUEST, "status": "ready"}),
                                     json.dumps({"kind": "download", "title": "No message"})])
def test_incomplete_or_ready_direct_request_does_not_end_turn(workspace, monkeypatch, content):
    _, cfg = workspace
    _, turn, tool = run_calls(workspace, monkeypatch, [
        call("write_work_file", {"path": setup.REQUEST_FILE, "content": content}),
        call("write_work_file", {"path": "recovery.txt", "content": "continue"}, "later")])
    assert turn.call_count == 2 and tool.call_count == 2
    assert (cfg.root / "recovery.txt").exists()


def test_failed_request_call_does_not_use_an_older_request_to_end_turn(workspace, monkeypatch):
    _, cfg = workspace
    setup.request_user(cfg.root, REQUEST)
    def execute(name, *args, **kwargs):
        if name == "request_user_action":
            raise api.ToolError("request could not be saved")
        return "checked"
    _, turn, tool = run_calls(workspace, monkeypatch, [call("request_user_action", REQUEST),
        call("list_work_files", {}, "later")], execute=execute)
    assert turn.call_count == 2 and tool.call_count == 2


def test_an_unrelated_write_does_not_turn_an_old_request_into_a_new_handoff(workspace, monkeypatch):
    _, cfg = workspace
    setup.request_user(cfg.root, REQUEST)
    _, turn, tool = run_calls(workspace, monkeypatch, [
        call("request_user_action", {}),
        call("write_work_file", {"path": "recovery.txt", "content": "inspect next"}, "later")])
    assert turn.call_count == 2 and tool.call_count == 2
    assert (cfg.root / "recovery.txt").read_text() == "inspect next"
