"""Windowed launch failures are visible, bounded, and never launch Chrome."""
from __future__ import annotations

import sys
import threading
from types import SimpleNamespace
from unittest import mock

import pytest

from kiss_cli import app, cli, firstrun, gui, runtime_context, runtime_provenance, shellenv, windows_tray


@pytest.fixture
def launch(monkeypatch):
    from kiss_cli import windows_desktop
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(runtime_context, "identity", lambda: {"kind": "host"})
    monkeypatch.setattr(runtime_provenance, "capture", lambda: None)
    monkeypatch.setattr(shellenv, "adopt", lambda: None)
    presenter = mock.Mock()
    monkeypatch.setattr(app, "_report_windows_startup_error", presenter)
    host = mock.Mock(return_value=0)
    monkeypatch.setattr(windows_desktop, "run", host)
    browser = mock.Mock(side_effect=AssertionError("external browser launch"))
    monkeypatch.setattr(gui.webbrowser, "open", browser)
    return SimpleNamespace(host=host, presenter=presenter, browser=browser)


def test_real_noargs_dispatch_uses_embedded_host_without_browser(launch):
    assert cli.main([]) == 0
    launch.host.assert_called_once_with(None, None)
    launch.browser.assert_not_called()
    launch.presenter.assert_not_called()


def test_native_host_failure_is_reported_without_browser_fallback(launch):
    error = RuntimeError("WebView2 unavailable")
    launch.host.side_effect = error
    assert cli.main([]) == 1
    launch.presenter.assert_called_once_with(error, [])
    launch.browser.assert_not_called()


def test_embedded_host_status_is_preserved(launch):
    launch.host.return_value = 1
    assert cli.main([]) == 1
    launch.presenter.assert_not_called()  # host already showed an in-window error


def test_model_and_workroot_choices_reach_embedded_host(launch, tmp_path):
    models, workroot = tmp_path / "models", tmp_path / "workroot"
    assert app.run_app(models, workroot) == 0
    launch.host.assert_called_once_with(models, workroot)


def test_report_redacts_original_and_secondary_errors_before_writing_or_display(tmp_path, monkeypatch):
    secret = "synthetic-startup-secret-123456"
    monkeypatch.setenv("TEST_STARTUP_API_KEY", secret)
    monkeypatch.setattr(firstrun, "data_dir", lambda: tmp_path)
    presenter = mock.Mock()
    monkeypatch.setattr(app, "_show_windows_startup_error", presenter)
    error = PermissionError(f"catalogue failed; token={secret}")
    app._report_windows_startup_error(error, [RuntimeError(f"cleanup {secret}")])
    paths = list((tmp_path / "logs").glob("startup-*.log"))
    assert len(paths) == 1
    diagnostic = paths[0].read_text(encoding="utf-8")
    message = presenter.call_args.args[0]
    assert "PermissionError" in diagnostic and "catalogue failed" in diagnostic
    assert "Cleanup error" in diagnostic
    assert secret not in diagnostic + message
    assert "[redacted]" in diagnostic
    assert str(paths[0]) in message


def test_report_write_failure_does_not_mask_original_or_claim_a_saved_file(monkeypatch):
    monkeypatch.setattr(app, "_write_windows_startup_report", mock.Mock(
        side_effect=PermissionError("logs are not writable")))
    presenter = mock.Mock()
    monkeypatch.setattr(app, "_show_windows_startup_error", presenter)
    app._report_windows_startup_error(ValueError("original KI failure"), [])
    message = presenter.call_args.args[0]
    assert "ValueError: original KI failure" in message
    assert "could not be saved" in message
    assert "Error report:" not in message


def test_native_report_failure_without_stdio_does_not_escape(monkeypatch):
    monkeypatch.setattr(app, "_write_windows_startup_report", mock.Mock(side_effect=OSError("disk")))
    monkeypatch.setattr(app, "_show_windows_startup_error", mock.Mock(side_effect=OSError("UI")))
    monkeypatch.setattr(sys, "stderr", None)
    app._report_windows_startup_error(PermissionError("original"), [])


def test_presenter_uses_foreground_error_not_an_uncaught_traceback(monkeypatch):
    import ctypes
    show = mock.Mock(return_value=1)
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(user32=SimpleNamespace(MessageBoxW=show)),
                        raising=False)
    app._show_windows_startup_error("test message")
    owner, message, title, flags = show.call_args.args
    assert owner is None and message == "test message"
    assert "could not start" in title
    assert flags & 0x10 and flags & 0x10000 and flags & 0x40000


def test_stop_before_window_creation_is_remembered_and_idempotent():
    handle = windows_tray.TrayHandle()
    post = mock.Mock()
    handle.stop()
    handle._attach(123, post)
    handle.stop()
    post.assert_called_once_with(123)
    handle._detach()
    handle.stop()
    post.assert_called_once_with(123)


def test_stop_posts_to_owned_window_and_joins_once_per_call_without_exit(monkeypatch):
    handle = windows_tray.TrayHandle()
    handle.thread = mock.Mock()
    post = mock.Mock()
    exit_process = mock.Mock()
    monkeypatch.setattr(windows_tray.os, "_exit", exit_process)
    handle._attach(456, post)
    handle.stop(timeout=0.25)
    handle.stop(timeout=0.25)
    post.assert_called_once_with(456)
    assert handle.thread.join.call_args_list == [mock.call(0.25), mock.call(0.25)]
    exit_process.assert_not_called()


def test_stop_from_tray_thread_does_not_join_itself():
    handle = windows_tray.TrayHandle()
    handle.thread = threading.current_thread()
    handle.stop()
