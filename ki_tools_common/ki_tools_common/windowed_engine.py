"""
windowed_engine.py - Run a Windows GUI-subsystem engine to completion.

Several Fortran engines ship their Windows build as a GUI-subsystem program
(Intel QuickWin: CE-QUAL-W2 v5 is one). Such a build writes nothing to stdout,
keeps its status window open after "Normal termination" until a person clicks
Close, and reports run-time errors in a modal dialog instead of exiting. Driven
by subprocess.run() it therefore never returns: a scripted run only ends by
timeout, whether the model finished or failed in its first second.

run_windowed_engine() starts the engine, watches the files the engine itself
writes (a completion marker, a stop-reason file) and the engine's windows
(an error dialog), and ends the process as soon as the outcome is known::

    from ki_tools_common.windowed_engine import run_windowed_engine
    result = run_windowed_engine([binary], run_dir,
                                 done_markers=[("snp.opt", "Normal termination")],
                                 error_files=["w2.err"], timeout=7200)
    result["status"]      # "completed" | "error" | "timeout" | "exited"
    result["detail"]      # marker found / stop reason / dialog text / exit code

"exited" means the process ended by itself before any marker was seen; its
return code decides. On Linux the same call degrades to a watched subprocess:
the marker and error-file checks work the same, only the dialog check is
Windows-specific.

ensure_output_dirs() creates the folders that an engine expects to exist for
its outputs. CE-QUAL-W2's control files name output paths like
'.\\DeGrayFish_habitat\\habitat.csv'; the official examples ship those folders
empty, which file manifests and clean copies lose, and the Intel runtime stops
with "file not found" when it cannot create the file.
"""

import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

__all__ = ["run_windowed_engine", "ensure_output_dirs", "error_dialogs", "ERROR_DIALOG_TITLES"]

#: Title prefixes of the modal dialogs a GUI-subsystem Fortran/C runtime shows instead of exiting.
ERROR_DIALOG_TITLES = (
    "Intel(r) Visual Fortran run-time error",
    "Intel(R) Fortran run-time error",
    "Microsoft Visual C++ Runtime Library",
    "Fortran runtime error",
)

_BACKSLASH = chr(92)
_TAIL_BYTES = 65536


def _tail_contains(path, text):
    try:
        size = os.path.getsize(path)
    except OSError:
        return False
    try:
        with open(path, "rb") as handle:
            if size > _TAIL_BYTES:
                handle.seek(size - _TAIL_BYTES)
            tail = handle.read()
    except OSError:
        return False
    return text.encode("utf-8", "replace") in tail


def _file_text(path, limit=600):
    try:
        if os.path.getsize(path) == 0:
            return ""
        with open(path, "r", errors="replace") as handle:
            return handle.read(limit).strip()
    except OSError:
        return ""


def error_dialogs(pid, titles=ERROR_DIALOG_TITLES):
    """Return [(title, text)] for visible top-level windows of ``pid`` whose title starts with one of ``titles``.

    Windows only (returns [] elsewhere). The text is gathered from the dialog's child controls with
    WM_GETTEXT, which is how the Intel Fortran runtime exposes its 'forrtl: severe ...' message.
    """
    if os.name != "nt":
        return []
    import ctypes
    import ctypes.wintypes as wt

    user32 = ctypes.windll.user32
    EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    WM_GETTEXT = 0x000D
    SMTO_ABORTIFHUNG = 0x0002

    def window_text(hwnd):
        buf = ctypes.create_unicode_buffer(4096)
        result = ctypes.c_size_t()
        user32.SendMessageTimeoutW(hwnd, WM_GETTEXT, 4096, buf, SMTO_ABORTIFHUNG, 500, ctypes.byref(result))
        return buf.value

    def title(hwnd):
        length = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value

    found = []
    tops = []

    def collect(hwnd, _lparam):
        owner = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd):
            tops.append(hwnd)
        return True

    user32.EnumWindows(EnumProc(collect), 0)
    for hwnd in tops:
        name = title(hwnd).strip()
        if not name.startswith(titles):
            continue
        texts = []

        def child(hwnd_child, _lparam):
            value = window_text(hwnd_child).strip()
            if value:
                texts.append(value)
            return True

        user32.EnumChildWindows(hwnd, EnumProc(child), 0)
        found.append((name, chr(10).join(texts)))
    return found


def _end(proc, grace):
    """Give the engine ``grace`` seconds to exit on its own, then kill it."""
    try:
        proc.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            pass
    return proc.returncode


def run_windowed_engine(cmd, cwd, *, done_markers=(), error_files=(), timeout=3600.0, poll=2.0,
                        grace=5.0, env=None, dialog_titles=ERROR_DIALOG_TITLES):
    """Run ``cmd`` in ``cwd`` until a completion marker, a stop reason, an error dialog, exit or timeout.

    done_markers: iterable of (relative file, text); the run is complete when the text appears in the
                  file's tail (CE-QUAL-W2 writes 'Normal termination at ...' to snp.opt).
    error_files:  relative files whose non-empty content is a stop reason (CE-QUAL-W2: w2.err).
    Returns a dict with status ("completed" | "error" | "timeout" | "exited"), returncode, elapsed (s),
    detail (text), stdout and stderr (what the engine wrote, usually nothing for a GUI build), and
    dialog ([(title, text)] of error dialogs seen).
    """
    cwd = str(cwd)
    markers = [(os.path.join(cwd, rel), text) for rel, text in done_markers]
    stop_files = [os.path.join(cwd, rel) for rel in error_files]
    started = time.monotonic()
    out = tempfile.TemporaryFile(mode="w+b")
    err = tempfile.TemporaryFile(mode="w+b")
    proc = subprocess.Popen(list(cmd), cwd=cwd, stdin=subprocess.DEVNULL, stdout=out, stderr=err, env=env)
    status, detail, dialogs = None, "", []
    try:
        while True:
            code = proc.poll()
            if code is not None:
                marker = next((text for path, text in markers if _tail_contains(path, text)), None)
                stop = next((_file_text(path) for path in stop_files if _file_text(path)), "")
                if marker:
                    status, detail = "completed", f"{marker!r} written; engine exited with code {code}"
                elif stop:
                    status, detail = "error", stop
                else:
                    status, detail = "exited", f"engine exited with code {code} before any completion marker"
                break
            marker = next((text for path, text in markers if _tail_contains(path, text)), None)
            if marker:
                status, detail = "completed", f"{marker!r} written; engine window closed by the runner"
                break
            stop = next((_file_text(path) for path in stop_files if _file_text(path)), "")
            if stop:
                status, detail = "error", stop
                break
            dialogs = error_dialogs(proc.pid, dialog_titles)
            if dialogs:
                status = "error"
                detail = chr(10).join(f"{name}: {text}" if text else name for name, text in dialogs)
                break
            if time.monotonic() - started > timeout:
                status, detail = "timeout", f"no completion marker, stop reason or error dialog within {timeout:g} s"
                break
            time.sleep(poll)
        code = _end(proc, grace if status in ("completed", "error") else 0.1)
    finally:
        if proc.poll() is None:
            proc.kill()
    out.seek(0)
    err.seek(0)
    result = {
        "status": status,
        "returncode": code,
        "elapsed": round(time.monotonic() - started, 1),
        "detail": detail,
        "stdout": out.read().decode("utf-8", "replace"),
        "stderr": err.read().decode("utf-8", "replace"),
        "dialog": dialogs,
    }
    out.close()
    err.close()
    return result


_QUOTED_RELATIVE_PATH = re.compile("['\"]?" + re.escape("." + _BACKSLASH) + "([^'\"," + re.escape(_BACKSLASH) + "/]+)" + "[" + re.escape(_BACKSLASH) + "/]")


def ensure_output_dirs(run_dir, config_files):
    """Create the first-level folders named by '.\\<folder>\\<file>' paths in the given config files.

    Returns the folders created. Only paths relative to the run directory are considered, and only
    their first component is created (the engine creates the files). Unreadable files are skipped.
    """
    run_dir = Path(run_dir)
    created = []
    for config in config_files:
        try:
            text = Path(config).read_text(errors="replace")
        except OSError:
            continue
        for folder in _QUOTED_RELATIVE_PATH.findall(text):
            folder = folder.strip()
            if not folder or folder in (".", ".."):
                continue
            target = run_dir / folder
            if not target.exists():
                target.mkdir(parents=True)
                created.append(folder)
    return created
