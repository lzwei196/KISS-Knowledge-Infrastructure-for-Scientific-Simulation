"""Real Windows kernel/process ownership; no browser, project, or credentials."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest

from kiss_cli.windows_desktop_native import BackendJob, SingleInstance


pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows kernel handles")


def _start(script, *arguments):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])
    return subprocess.Popen([sys.executable, "-B", "-c", script, *map(str, arguments)],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8", env=env,
                            creationflags=subprocess.CREATE_NO_WINDOW)


def _line(proc):
    result = queue.Queue()
    threading.Thread(target=lambda: result.put(proc.stdout.readline()), daemon=True).start()
    return result.get(timeout=5)


def _finish(proc):
    if proc.poll() is None:
        proc.terminate()
    proc.wait(timeout=5)
    for stream in (proc.stdin, proc.stdout, proc.stderr):
        if stream is not None:
            stream.close()


def test_secondary_process_signals_primary_and_event_auto_resets(tmp_path):
    profile = tmp_path / "isolated-profile"
    primary = SingleInstance(profile)
    try:
        assert primary.primary
        script = """
import json,sys
from pathlib import Path
from kiss_cli.windows_desktop_native import SingleInstance
instance=SingleInstance(Path(sys.argv[1]))
try:
    print(json.dumps({'primary':instance.primary}), flush=True)
    instance.request_existing()
finally:
    instance.close()
"""
        secondary = _start(script, profile)
        try:
            assert json.loads(_line(secondary)) == {"primary": False}
            assert primary.wait_for_activation(5)
            assert not primary.wait_for_activation(0)
            assert secondary.wait(timeout=5) == 0
        finally:
            _finish(secondary)
    finally:
        primary.close()
        primary.close()
    replacement = SingleInstance(profile)
    try:
        assert replacement.primary
        assert not replacement.wait_for_activation(0)
    finally:
        replacement.close()


def test_separate_profiles_do_not_share_activation_or_instance_ownership(tmp_path):
    one, two = SingleInstance(tmp_path / "one"), SingleInstance(tmp_path / "two")
    try:
        assert one.primary and two.primary
        one.request_existing()
        assert not two.wait_for_activation(0)
        assert one.wait_for_activation(0)
        with pytest.raises(ValueError):
            one.wait_for_activation(-1)
    finally:
        one.close()
        two.close()


def test_kernel_releases_instance_after_process_exits_without_cleanup(tmp_path):
    profile = tmp_path / "crashed-profile"
    script = """
import os,sys
from pathlib import Path
from kiss_cli.windows_desktop_native import SingleInstance
instance=SingleInstance(Path(sys.argv[1]))
print(instance.primary, flush=True)
sys.stdin.readline()
os._exit(0)
"""
    owner = _start(script, profile)
    try:
        assert _line(owner).strip() == "True"
        secondary = SingleInstance(profile)
        try:
            assert not secondary.primary
        finally:
            secondary.close()
        owner.stdin.write("exit\n")
        owner.stdin.flush()
        assert owner.wait(timeout=5) == 0
        replacement = SingleInstance(profile)
        try:
            assert replacement.primary
        finally:
            replacement.close()
    finally:
        _finish(owner)


@pytest.mark.parametrize("graceful", [False, True])
def test_backend_job_contains_only_owned_backend_and_descendants(graceful):
    script = """
import subprocess,sys,time
if sys.stdin.readline() != 'start\\n':
    raise SystemExit(2)
child=subprocess.Popen([sys.executable,'-B','-c','import time; time.sleep(60)'], creationflags=subprocess.CREATE_NO_WINDOW)
print(child.pid, flush=True)
sys.stdin.readline()
"""
    unrelated = _start("import time; time.sleep(60)")
    backend = _start(script)
    job = None
    child_handle = None
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    try:
        # The backend has not started work until containment succeeds.
        job = BackendJob(backend)
        backend.stdin.write("start\n")
        backend.stdin.flush()
        child_pid = int(_line(backend))
        child_handle = kernel.OpenProcess(0x00100000, False, child_pid)  # SYNCHRONIZE
        assert child_handle
        assert kernel.WaitForSingleObject(child_handle, 0) == 258
        assert backend.poll() is None
        if graceful:
            backend.stdin.write("stop\n")
            backend.stdin.flush()
            assert backend.wait(timeout=5) == 0
            assert kernel.WaitForSingleObject(child_handle, 0) == 258
        job.close()
        job.close()
        backend.wait(timeout=5)  # Job closure can use exit code zero on Windows.
        assert kernel.WaitForSingleObject(child_handle, 5000) == 0
        assert unrelated.poll() is None, "The job must never terminate an unrelated process"
    finally:
        if job is not None:
            job.close()
        if child_handle:
            kernel.CloseHandle(child_handle)
        _finish(backend)
        _finish(unrelated)


def test_invalid_process_handle_refuses_backend_containment():
    with pytest.raises(OSError) as failure:
        BackendJob(SimpleNamespace(_handle=0))
    assert failure.value.winerror
