"""Private backend lifecycle for an embedded Desktop window.

The parent first contains this process, then sends ``start\n`` on stdin.
``stop\n`` or EOF requests graceful shutdown. Status files describe this
specific launch; they never grant scientific readiness or execution approval.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
import time
import traceback


def _write_status(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".desktop-status-", suffix=".tmp", dir=path.parent)
    temp = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        # A Windows parent polling the old record can briefly hold it without
        # FILE_SHARE_DELETE. Retain atomic replacement, with a bounded retry.
        for attempt in range(40):
            try:
                os.replace(temp, path)
                break
            except PermissionError:
                if os.name != "nt" or attempt == 39:
                    raise
                time.sleep(.025)
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass


def _safe(text: str) -> str:
    from .ki_investigation import redact
    try:
        return redact(text)
    except Exception:
        return "Error details could not be safely recorded."


def _record_failure(path: Path, identity: dict, error: Exception, secondary: list[Exception]) -> None:
    from . import app

    diagnostic = _safe("".join(traceback.format_exception(error)))
    for extra in secondary:
        diagnostic += "\nCleanup error: " + _safe(f"{type(extra).__name__}: {extra}")
    payload = {**identity, "state": "failed", "error_type": type(error).__name__,
               "error": _safe(f"{type(error).__name__}: {error}")[:4000]}
    try:
        payload["report_path"] = str(app._write_windows_startup_report(diagnostic))
    except Exception:
        pass  # Never claim a report was saved when writing failed.
    try:
        if path.is_absolute():
            _write_status(path, payload)
    except Exception:
        # The parent also watches this child's exit status. An unwritable
        # status location must not create a hidden modal traceback dialog.
        pass
    if sys.stderr is not None:
        try:
            print(diagnostic, file=sys.stderr)
        except Exception:
            pass


def run(status: Path, nonce: str, models_dir: Path | None = None,
        workroot: Path | None = None) -> int:
    from . import app, gui

    identity = {"protocol": 1, "pid": os.getpid(), "nonce": nonce}
    stop = threading.Event()
    cleanup_owned_by_serve = False
    try:
        status = Path(status)
        if not status.is_absolute():
            raise ValueError("Desktop status path must be absolute")
        if not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", nonce):
            raise ValueError("Invalid Desktop launch nonce")
        _write_status(status, {**identity, "state": "starting"})
        control = sys.stdin
        if control is None:
            raise RuntimeError("Desktop backend requires its parent's control pipe")
        initial = control.readline(128)
        if initial == "" or initial in {"stop\n", "stop\r\n"}:
            _write_status(status, {**identity, "state": "stopped"})
            return 0
        if initial not in {"start\n", "start\r\n"}:
            raise ValueError("Desktop backend did not receive a valid start command")

        def watch_parent():
            try:
                # Any subsequent command or EOF ends this one launch. There
                # is no command execution channel on this private pipe.
                control.readline(128)
            except (OSError, ValueError):
                pass
            finally:
                stop.set()

        threading.Thread(target=watch_parent, name="geoforge-desktop-control", daemon=True).start()
        if stop.is_set():
            _write_status(status, {**identity, "state": "stopped"})
            return 0
        resolved, error = app._ensure_models(models_dir)
        if error:
            raise RuntimeError(error)
        if stop.is_set():
            _write_status(status, {**identity, "state": "stopped"})
            return 0

        def ready(url: str):
            nonlocal cleanup_owned_by_serve
            # gui.serve invokes this inside its shutdown finally boundary.
            cleanup_owned_by_serve = True
            _write_status(status, {**identity, "state": "ready", "url": url})

        result = gui.serve(
            models_dir=resolved if resolved is not None else models_dir,
            port=0, host="127.0.0.1", open_browser=False, auto_update=True,
            workroot=workroot, on_ready=ready, stop_event=stop,
        )
        _write_status(status, {**identity, "state": "stopped"})
        return result
    except Exception as error:
        secondary = []
        if not cleanup_owned_by_serve:
            try:
                gui._stop_everything()
            except Exception as cleanup_error:
                secondary.append(cleanup_error)
        _record_failure(status, identity, error, secondary)
        return 1
    finally:
        stop.set()
