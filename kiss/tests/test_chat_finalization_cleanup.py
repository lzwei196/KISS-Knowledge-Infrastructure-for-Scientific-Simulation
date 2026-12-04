"""A failed post-turn refresh cannot leave a completed request looking alive.

The GUI handler, session persistence, Stop, and calibration refresh are real.
Only the provider and initial Flow routing are synthetic; no native model,
external service, real credentials, or user application state is involved.
"""
from __future__ import annotations

import socket
import time
from types import SimpleNamespace

import pytest

from kiss_cli import calibration, flowrun, gui, projectrun, sessions


@pytest.fixture
def chat(tmp_path, monkeypatch):
    for key in ("GEOFORGE_APP_DATA_DIR", "GEOFORGE_FLOW_KEYS", "GEOFORGE_FLOW_REGISTRY",
                "GEOFORGE_KI_GUARD_HOME", "GEOFORGE_KI_VERIFICATION_HOME"):
        monkeypatch.setenv(key, str(tmp_path / key))

    def forbidden(*_args, **_kwargs):
        pytest.fail("This local finalization test must not access network or credentials")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(gui.obs_access.secret_store, "get_secret", forbidden)
    monkeypatch.setattr(gui.settings, "load", lambda: {})

    workroot = tmp_path / "work"
    session = sessions.create(workroot, [], "api:deepseek",
                              project_parent=tmp_path / "projects", project_name="Finalization fixture")
    project = sessions.project_path(workroot, session)
    handler = object.__new__(gui.Handler)
    handler.workroot = workroot
    handler.catalog = SimpleNamespace(get=lambda name: {}[name])
    ctx = SimpleNamespace(handler=handler, workroot=workroot, session=session,
                          project=project, sid=session["id"], opened=0, closed=0,
                          pieces=[], provider_calls=0, stop=False, inspection=False,
                          flow_message=None)

    def open_stream():
        ctx.opened += 1

    def end_stream():
        ctx.closed += 1

    def provider(_want, _task, out, *_args, **_kwargs):
        ctx.provider_calls += 1
        out("Synthetic provider reply; no scientific work was performed.")
        if ctx.stop:
            assert gui._stop_agent_run(ctx.sid) == {"ok": True, "stopped": True}

    handler._open_stream = open_stream
    handler._end_stream = end_stream
    handler._chunk = lambda text: ctx.pieces.append(text) or True
    handler._chat_auto = provider
    handler._json = lambda payload, status=200: pytest.fail(f"Unexpected HTTP {status}: {payload}")
    monkeypatch.setattr(gui.Handler, "_project_setup_ok", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(flowrun, "inspection_requested", lambda *_args, **_kwargs: ctx.inspection)
    monkeypatch.setattr(flowrun, "pre", lambda *_args, **_kwargs:
                        flowrun.Pre(names=[], gated=False, message=ctx.flow_message))
    try:
        yield ctx
    finally:
        gui._LIVE_AGENT_RUNS.pop(ctx.sid, None)
        gui._PROJECT_OPERATIONS.pop(ctx.sid, None)
        gui._PROJECT_OPERATION_GENERATIONS.pop(ctx.sid, None)


def _run(chat):
    chat.handler._stream_session_chat(chat.sid, {"message": "Local synthetic finalization check"})


def _saved_reply(chat):
    reopened = sessions.load(chat.workroot, chat.sid)
    return "\n".join(sessions.message_text(message)
                     for message in reopened["messages"] if message["role"] == "assistant")


def _assert_finished(chat, *, expected_closes=1):
    live = gui._LIVE_AGENT_RUNS[chat.sid]
    assert live.get("finished_at"), "The completed HTTP request remained an active turn"
    status = gui._agent_run_snapshot(chat.sid)
    assert status["state"] == "finished" and status["process_alive"] is False
    assert chat.sid not in gui._PROJECT_OPERATIONS
    assert (chat.opened, chat.closed) == (1, expected_closes), "An opened stream must close exactly once"
    assert gui._stop_agent_run(chat.sid) == {"ok": False, "stopped": False, "reason": "no live turn"}
    with gui._LIVE_AGENT_RUNS_LOCK:
        gui._prune_agent_runs_locked(time.time() + gui._FINISHED_AGENT_RUN_TTL + 1)
    assert chat.sid not in gui._LIVE_AGENT_RUNS, "A finished entry cannot remain forever"


@pytest.mark.parametrize("stopped", [False, True])
def test_calibration_refresh_error_finishes_stream_and_preserves_honest_history(chat, stopped):
    chat.stop = stopped
    # Use a real filesystem failure, not a mocked exception from ensure_project:
    # its atomic status writer expects this path to be a file.
    (chat.project / "calibration" / "framework.tmp").mkdir()
    _run(chat)
    _assert_finished(chat)
    saved = _saved_reply(chat)
    delivered = "".join(chat.pieces)
    for text in (saved, delivered):
        assert "Synthetic provider reply" in text
        assert "framework.tmp" in text, "The actual refresh failure was hidden from the user"
        assert any(word in text.lower() for word in ("failed", "could not", "error"))
    assert chat.provider_calls == 1, "Bookkeeping failure must never replay the provider"
    if stopped:
        state = projectrun.load(chat.project)
        assert state["status"] == "idle" and state["summary"] == projectrun.STOPPED_SUMMARY


def test_normal_turn_closes_once_and_preserves_reply(chat):
    _run(chat)
    _assert_finished(chat)
    assert chat.provider_calls == 1
    assert _saved_reply(chat) == "Synthetic provider reply; no scientific work was performed."


def test_inspection_closes_once_without_project_or_calibration_finalization(chat, monkeypatch):
    chat.inspection = True

    def forbidden(*_args, **_kwargs):
        pytest.fail("Read-only inspection must not finalize scientific project state")

    monkeypatch.setattr(projectrun, "begin_turn", forbidden)
    monkeypatch.setattr(projectrun, "finish_turn", forbidden)
    monkeypatch.setattr(calibration, "ensure_project", forbidden)
    _run(chat)
    _assert_finished(chat)
    assert chat.provider_calls == 1
    assert _saved_reply(chat) == "Synthetic provider reply; no scientific work was performed."


def test_flow_answer_closes_once_without_starting_provider(chat):
    chat.flow_message = "The local Flow answered; no provider was started."
    _run(chat)
    _assert_finished(chat)
    assert chat.provider_calls == 0
    assert _saved_reply(chat) == chat.flow_message


def test_early_flow_answer_report_failure_still_finishes(chat, monkeypatch):
    chat.flow_message = "The Flow answered before finalization."

    def fail_report(*_args, **_kwargs):
        raise OSError("fixture project report unavailable")

    monkeypatch.setattr(projectrun, "finish_turn", fail_report)
    _run(chat)
    _assert_finished(chat)
    assert chat.provider_calls == 0
    assert chat.flow_message in _saved_reply(chat)
    assert "fixture project report unavailable" in _saved_reply(chat)


def test_stream_open_failure_terminalizes_registered_turn_without_provider(chat):
    def fail_open():
        chat.opened += 1
        raise ConnectionAbortedError("fixture browser closed while headers were sent")

    chat.handler._open_stream = fail_open
    _run(chat)
    _assert_finished(chat, expected_closes=0)
    assert chat.handler.close_connection is True
    assert chat.provider_calls == 0
    assert "fixture browser closed" in _saved_reply(chat)


@pytest.mark.parametrize("inspection", [False, True])
def test_history_persistence_failure_does_not_leave_turn_active(chat, monkeypatch, inspection, caplog):
    chat.inspection = inspection
    original_save = sessions.save

    def fail_assistant_save(workroot, session):
        if any(message.get("role") == "assistant" for message in session["messages"]):
            raise OSError("fixture session history unavailable")
        return original_save(workroot, session)

    monkeypatch.setattr(sessions, "save", fail_assistant_save)
    if inspection:
        def forbidden(*_args, **_kwargs):
            pytest.fail("Inspection error cleanup must not write scientific state")

        monkeypatch.setattr(projectrun, "begin_turn", forbidden)
        monkeypatch.setattr(projectrun, "finish_turn", forbidden)
        monkeypatch.setattr(calibration, "ensure_project", forbidden)
    _run(chat)
    _assert_finished(chat)
    assert chat.provider_calls == 1
    assert "fixture session history unavailable" in "".join(chat.pieces)
    assert "fixture session history unavailable" in caplog.text
    # The append-only transcript succeeded before the compact session save failed.
    assert "Synthetic provider reply" in (chat.project / "memory/transcript.jsonl").read_text(encoding="utf-8")


def test_stream_close_failure_is_reported_without_second_close(chat):
    def fail_close():
        chat.closed += 1
        raise OSError("fixture stream close unavailable")

    chat.handler._end_stream = fail_close
    _run(chat)
    _assert_finished(chat)
    assert "fixture stream close unavailable" in _saved_reply(chat)
    assert chat.provider_calls == 1


def test_secondary_cleanup_errors_preserve_first_error_and_terminal_state(chat, monkeypatch, caplog):
    (chat.project / "calibration" / "framework.tmp").mkdir()
    original_save = sessions.save

    def fail_error_save(workroot, session):
        if any("framework.tmp" in message.get("text", "") for message in session["messages"]):
            raise OSError("fixture diagnostic persistence unavailable")
        return original_save(workroot, session)

    def fail_close():
        chat.closed += 1
        raise OSError("fixture secondary close error")

    monkeypatch.setattr(sessions, "save", fail_error_save)
    chat.handler._end_stream = fail_close
    _run(chat)
    # Keep the first cause available even when later reporting/closure fails.
    assert "framework.tmp" in gui._agent_run_snapshot(chat.sid)["finalization_error"]
    _assert_finished(chat)
    assert "framework.tmp" in caplog.text
    assert "fixture diagnostic persistence unavailable" in caplog.text
    assert "fixture secondary close error" in caplog.text
    assert chat.provider_calls == 1


def test_cleanup_terminalizes_only_its_owned_event(chat):
    captured = {}

    def provider(_want, _task, out, *_args, runtime_events=None, **_kwargs):
        captured["owned"] = runtime_events
        captured["replacement"] = {"provider": "replacement fixture"}
        gui._register_agent_run(chat.sid, captured["replacement"])
        out("The owned synthetic provider finished.")

    chat.handler._chat_auto = provider
    _run(chat)
    assert captured["owned"].get("finished_at")
    assert not captured["replacement"].get("finished_at")
    assert gui._LIVE_AGENT_RUNS[chat.sid] is captured["replacement"]
    assert chat.sid not in gui._PROJECT_OPERATIONS
    assert (chat.opened, chat.closed) == (1, 1)


def test_finalization_diagnostics_redact_credentials_everywhere(chat, monkeypatch, caplog):
    secrets = ("fixture-sensitive-env-123", "fixture-sensitive-token-123", "fixture-sensitive-password-123")
    monkeypatch.setenv("GEOFORGE_TEST_API_KEY", secrets[0])

    def fail_refresh(*_args, **_kwargs):
        raise OSError(f"fixture failed: {secrets[0]} token={secrets[1]} password={secrets[2]}")

    monkeypatch.setattr(calibration, "ensure_project", fail_refresh)
    _run(chat)
    diagnostic = gui._agent_run_snapshot(chat.sid)["finalization_error"]
    _assert_finished(chat)
    for text in (diagnostic, _saved_reply(chat), "".join(chat.pieces), caplog.text):
        assert "fixture failed" in text and "[redacted]" in text
        assert all(secret not in text for secret in secrets)


def test_failed_turn_is_terminal_before_operation_claim_is_released(chat, monkeypatch):
    (chat.project / "calibration" / "framework.tmp").mkdir()
    original_release = gui._release_project_operation
    released = []

    def checked_release(sid, token):
        assert gui._LIVE_AGENT_RUNS[sid].get("finished_at")
        assert chat.closed == 1 and sid in gui._PROJECT_OPERATIONS
        released.append(sid)
        original_release(sid, token)

    monkeypatch.setattr(gui, "_release_project_operation", checked_release)
    _run(chat)
    _assert_finished(chat)
    assert released == [chat.sid]
