"""Windows handle ownership for one Desktop window and its backend tree."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import functools
import hashlib
import math
import os
from pathlib import Path


class _BasicLimitInformation(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_longlong),
        ("PerJobUserTimeLimit", ctypes.c_longlong),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _IoCounters(ctypes.Structure):
    _fields_ = [(name, ctypes.c_ulonglong) for name in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
        "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]


class _ExtendedLimitInformation(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimitInformation),
        ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


@functools.lru_cache(maxsize=1)
def _api():
    if os.name != "nt":
        raise OSError("Native Desktop handles require Windows")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    declarations = {
        "CreateMutexW": ([ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR], wintypes.HANDLE),
        "CreateEventW": ([ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR], wintypes.HANDLE),
        "SetEvent": ([wintypes.HANDLE], wintypes.BOOL),
        "WaitForSingleObject": ([wintypes.HANDLE, wintypes.DWORD], wintypes.DWORD),
        "CloseHandle": ([wintypes.HANDLE], wintypes.BOOL),
        "CreateJobObjectW": ([ctypes.c_void_p, wintypes.LPCWSTR], wintypes.HANDLE),
        "SetInformationJobObject": ([wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD], wintypes.BOOL),
        "AssignProcessToJobObject": ([wintypes.HANDLE, wintypes.HANDLE], wintypes.BOOL),
    }
    for name, (arguments, result) in declarations.items():
        function = getattr(kernel, name)
        function.argtypes, function.restype = arguments, result
    return kernel


def _close(handle) -> None:
    if handle and not _api().CloseHandle(handle):
        raise ctypes.WinError(ctypes.get_last_error())


class SingleInstance:
    """Kernel lifetime, scoped to a normalized local user-profile path.

    The mutex is an existence token, not an owned thread lock. Once every
    handle closes, a later launch becomes primary without a stale PID file.
    """

    def __init__(self, profile: Path):
        self._event = self._mutex = None
        self.primary = False
        identity = os.path.normcase(str(Path(profile).resolve())).encode("utf-8")
        name = "Local\\GeoForgeDesktop-" + hashlib.sha256(identity).hexdigest()
        api = _api()
        # Create the shared event first, so a secondary's immediate signal
        # cannot disappear before the primary has opened its event handle.
        self._event = api.CreateEventW(None, False, False, name + "-activate")
        if not self._event:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            self._mutex = api.CreateMutexW(None, False, name + "-instance")
            last_error = ctypes.get_last_error()
            if not self._mutex:
                raise ctypes.WinError(last_error)
            self.primary = last_error != 183  # ERROR_ALREADY_EXISTS
        except BaseException:
            _close(self._event)
            self._event = None
            raise

    def request_existing(self) -> None:
        if not self._event:
            raise RuntimeError("Desktop instance handles are closed")
        if not _api().SetEvent(self._event):
            raise ctypes.WinError(ctypes.get_last_error())

    def wait_for_activation(self, timeout: float) -> bool:
        if not self._event:
            raise RuntimeError("Desktop instance handles are closed")
        if not math.isfinite(timeout) or timeout < 0:
            raise ValueError("Activation timeout must be finite and nonnegative")
        milliseconds = math.ceil(min(timeout, 0xFFFFFFFE / 1000) * 1000)
        result = _api().WaitForSingleObject(self._event, milliseconds)
        if result == 0:  # WAIT_OBJECT_0; the auto-reset event consumes the signal.
            return True
        if result == 258:  # WAIT_TIMEOUT
            return False
        raise ctypes.WinError(ctypes.get_last_error())

    def close(self) -> None:
        event, mutex = self._event, self._mutex
        self._event = self._mutex = None
        try:
            _close(mutex)
        finally:
            _close(event)


class BackendJob:
    """Own only the assigned backend and descendants through a Windows Job.

    Construct while the child waits for the host's start handshake. The host
    must request graceful shutdown first; closing this handle contains any
    remaining owned processes, including after a host crash.
    """

    def __init__(self, proc):
        self._handle = None
        api = _api()
        handle = api.CreateJobObjectW(None, None)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            limits = _ExtendedLimitInformation()
            limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not api.SetInformationJobObject(handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
                raise ctypes.WinError(ctypes.get_last_error())
            if not api.AssignProcessToJobObject(handle, int(proc._handle)):
                raise ctypes.WinError(ctypes.get_last_error())
        except BaseException:
            _close(handle)
            raise
        self._handle = handle

    def close(self) -> None:
        handle, self._handle = self._handle, None
        _close(handle)
