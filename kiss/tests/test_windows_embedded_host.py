"""Host readiness, private process control, and embedded-page boundaries."""
import base64
import json
import subprocess
import threading
from types import SimpleNamespace

import pytest

from kiss_cli import app, windows_desktop as host, windows_desktop_native as native


class _Pipe:
    def __init__(self, events):
        self.events, self.closed = events, False

    def write(self, data):
        self.events.append(("write", data))

    def flush(self):
        self.events.append(("flush",))

    def close(self):
        self.closed = True
        self.events.append(("pipe-close",))


class _Process:
    pid = 12345

    def __init__(self, events, *, timeout=False):
        self.events = events
        self.stdin = _Pipe(events)
        self.returncode = None
        self.timeout = timeout

    def wait(self, timeout):
        self.events.append(("wait", timeout))
        if self.timeout:
            self.timeout = False
            raise subprocess.TimeoutExpired("owned fixture", timeout)
        self.returncode = 0
        return self.returncode

    def poll(self):
        return self.returncode

    def kill(self):
        self.events.append(("kill",))
        self.returncode = -1


@pytest.fixture
def backend(tmp_path):
    value = host.Backend(tmp_path, None, None)
    yield value
    value.stop(timeout=0)


def _record(backend, **updates):
    row = {"protocol": 1, "nonce": backend.nonce, "pid": 12345,
           "state": "ready", "url": "http://127.0.0.1:45897/"}
    row.update(updates)
    backend.status_path.write_text(json.dumps(row), encoding="utf-8")
    return row


def test_status_requires_this_launch_nonce_process_and_valid_loopback_url(backend):
    backend.process = _Process([])
    expected = _record(backend)
    assert backend.status() == expected
    _record(backend, state="failed", error="fixture startup failure", url=None)
    assert backend.status()["state"] == "failed"


@pytest.mark.parametrize("changes", [
    {"nonce": "another launch"}, {"pid": 98765}, {"pid": 12345.0},
    {"protocol": 2}, {"protocol": True}, {"protocol": 1.0},
])
def test_status_rejects_other_launch_or_malformed_identity(backend, changes):
    backend.process = _Process([])
    _record(backend, **changes)
    assert backend.status() == {}


@pytest.mark.parametrize("raw", ["{", "[]", "null"])
def test_partial_or_nonobject_status_is_not_ready(backend, raw):
    backend.process = _Process([])
    backend.status_path.write_text(raw, encoding="utf-8")
    assert backend.status() == {}


@pytest.mark.parametrize("url", [
    "https://127.0.0.1:45897/", "http://localhost:45897/", "http://example.invalid:45897/",
    "http://user@127.0.0.1:45897/", "http://127.0.0.1:0/", "http://127.0.0.1:65536/",
    "http://127.0.0.1:45897/other", "http://127.0.0.1:45897/?x=1", "file:///C:/fixture.html",
])
def test_ready_status_cannot_select_an_arbitrary_address(backend, url):
    backend.process = _Process([])
    _record(backend, url=url)
    with pytest.raises(RuntimeError, match="invalid address"):
        backend.status()


def test_backend_is_contained_before_start_handshake(backend, monkeypatch):
    events = []
    process = _Process(events)

    def popen(command, **kwargs):
        events.append(("spawn", command))
        assert kwargs["stdin"] == subprocess.PIPE
        assert kwargs["stdout"] == kwargs["stderr"] == subprocess.DEVNULL
        return process

    def contain(value):
        assert value is process
        assert not any(event[0] == "write" for event in events)
        events.append(("contain",))
        return SimpleNamespace(close=lambda: events.append(("job-close",)))

    monkeypatch.setattr(host.subprocess, "Popen", popen)
    monkeypatch.setattr(native, "BackendJob", contain)
    backend.start()
    assert [row[0] for row in events] == ["spawn", "contain", "write", "flush"]
    assert events[2] == ("write", b"start\n")
    command = events[0][1]
    assert command[command.index("--status") + 1] == str(backend.status_path)
    assert command[command.index("--nonce") + 1] == backend.nonce


def test_containment_failure_never_authorizes_child_start(backend, monkeypatch):
    events = []
    process = _Process(events)
    monkeypatch.setattr(host.subprocess, "Popen", lambda *_a, **_k: process)

    def fail_assignment(_process):
        raise OSError("fixture assignment refused")

    monkeypatch.setattr(native, "BackendJob", fail_assignment)
    with pytest.raises(OSError, match="assignment refused"):
        backend.start()
    assert events == [("kill",), ("wait", 5)]
    assert not any(row == ("write", b"start\n") for row in events)


@pytest.mark.parametrize("timeout,job_terminates", [(False, True), (True, True), (True, False)])
def test_stop_requests_graceful_exit_then_closes_job_and_uses_bounded_fallback(
        backend, timeout, job_terminates):
    events = []
    process = _Process(events, timeout=timeout)
    backend.process = process

    def close_job():
        events.append(("job-close",))
        if job_terminates:
            process.returncode = -1

    backend._job = SimpleNamespace(close=close_job)
    directory = backend.status_path.parent
    backend.stop(timeout=0.25)
    assert events[:4] == [("write", b"stop\n"), ("flush",), ("pipe-close",), ("wait", 0.25)]
    assert events[4] == ("job-close",)
    assert (("kill",) in events) == (timeout and not job_terminates)
    assert not directory.exists()
    previous = list(events)
    backend.stop(timeout=0)
    assert events == previous


@pytest.mark.parametrize("url,allowed", [
    ("about:blank", True), ("http://127.0.0.1:45897/", True),
    ("http://127.0.0.1:45897/project?id=fixture#results", True),
    ("http://127.0.0.1:45898/", False), ("http://localhost:45897/", False),
    ("https://127.0.0.1:45897/", False), ("http://user@127.0.0.1:45897/", False),
    ("http://127.0.0.1:45897@example.invalid/", False),
    ("file:///C:/fixture.html", False), ("javascript:alert(1)", False),
    ("data:text/html,fixture", False), ("http://127.0.0.1:invalid/", False),
])
def test_privileged_view_navigation_stays_on_exact_service_origin(url, allowed):
    navigation = host.Navigation(None, None)
    assert not navigation.allowed("http://127.0.0.1:45897/")
    navigation.url = "http://127.0.0.1:45897/"
    assert navigation.allowed(url) is allowed


def test_external_link_uses_an_unprivileged_owned_window():
    calls = []
    webview = SimpleNamespace(create_window=lambda *args, **kwargs: calls.append((args, kwargs)))
    navigation = host.Navigation(webview, None)
    navigation._open_link("https://example.invalid/help")
    navigation._open_link("file:///C:/fixture.html")
    assert len(calls) == 1
    assert calls[0][0][1] == "https://example.invalid/help"
    assert calls[0][1]["js_api"] is None


@pytest.mark.parametrize("page", [host.LOADING_HTML, host._page("Startup failed", "Fixture 路径 & <error>")])
def test_only_registered_host_html_can_use_webview2_data_navigation(page):
    navigation = host.Navigation(None, None)
    uri = "data:text/html;charset=utf-8;base64," + base64.b64encode(page.encode("utf-8")).decode("ascii")
    assert not navigation.allowed(uri)
    navigation.allow_html(page)
    assert navigation.allowed(uri)
    altered = "data:text/html;charset=utf-8;base64," + base64.b64encode((page + " ").encode("utf-8")).decode("ascii")
    assert not navigation.allowed(altered), "Registration authorizes exact bytes, not every data URL"
    assert not navigation.allowed("data:text/html,<script>window.untrusted=true</script>")
    navigation.url = "http://127.0.0.1:45897/"
    assert navigation.allowed(uri), "The registered error page remains available after startup"


def test_real_pywebview_bridge_exposes_only_intended_picker_methods(monkeypatch):
    util = pytest.importorskip("webview.util")
    api = app._DesktopApi(SimpleNamespace(dangerous_function=lambda: None))
    api._window = SimpleNamespace(destroy=lambda: None)
    scripts = []
    events = SimpleNamespace(before_load=threading.Event(), loaded=threading.Event(),
                             _pywebviewready=threading.Event())
    window = SimpleNamespace(_js_api=api, _functions={}, _expose_lock=threading.Lock(),
                             events=events, run_js=scripts.append)
    monkeypatch.setattr(util, "load_js_files", lambda *_: ("fixture bootstrap", "%(functions)s"))
    util.inject_pywebview("edgechromium", window)
    assert events.loaded.wait(3)
    functions = json.loads(scripts[-1])
    assert {row["func"] for row in functions} == {"choose_file", "choose_project_parent"}
