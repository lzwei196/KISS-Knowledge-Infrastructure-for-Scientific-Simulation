"""Real stdio MCP requests cross the dedicated process boundary.

The child gets only isolated project/host state. A startup guard records and
rejects network, credentials, GUI startup and further process launches. The
wire client deliberately does not use the server's MCP SDK implementation.
"""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
import sys
import threading
import time

import pytest

from kiss_cli import projectrun
from kiss_cli.runtime_service import RuntimeService
from .test_project_verification import case, pv, _passing
from .test_runtime_service import service_case, _project_bytes


SOURCE = Path(__file__).resolve().parents[2]
PRIVATE = "private-mcp-sentinel-73e7e"
PROTOCOL_VERSION = "2025-11-25"


def _child_environment(tmp_path, *, block_sdk=False):
    guard = tmp_path / "guard"
    guard.mkdir(exist_ok=True)
    attempts = guard / "blocked-attempts.txt"
    code = '''import asyncio
import importlib.abc
import os
from pathlib import Path
import platform
import socket
import subprocess
import sys

# Windows' first uname() can query `ver`; warm this OS metadata before the
# inspection prohibition. No model, provider or network work is allowed.
platform.uname()
attempts = Path(ATTEMPTS)

def forbidden(*args, **kwargs):
    with attempts.open("a", encoding="utf-8") as stream:
        stream.write("blocked external work\\n")
    raise AssertionError("Inspection attempted external work")

class ImportGuard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname in {"kiss_cli.gui", "kiss_cli.cli"}:
            forbidden()
        if BLOCK_SDK and (fullname == "mcp" or fullname.startswith("mcp.")):
            raise ModuleNotFoundError("Test SDK is unavailable", name=fullname)
        return None

sys.meta_path.insert(0, ImportGuard())
real_connect = socket.socket.connect
socketpair_code = getattr(socket.socketpair, "__code__", None)

def guarded_connect(sock, address):
    # Python 3.11 implements Windows' event-loop wakeup socketpair with a
    # loopback TCP pair. Permit only that exact stdlib call site, not general
    # localhost access (which could otherwise reach a live Desktop service).
    if (socketpair_code is not None and sys._getframe(1).f_code is socketpair_code
            and isinstance(address, tuple) and address[0] in {"127.0.0.1", "::1"}):
        return real_connect(sock, address)
    return forbidden()

socket.socket.connect = guarded_connect
socket.socket.connect_ex = forbidden
for name in ("create_connection", "getaddrinfo"):
    setattr(socket, name, forbidden)
# Preserve the class for SDK type annotations and asyncio's Windows subclass;
# blocking its constructor still rejects every actual process launch.
subprocess.Popen.__init__ = forbidden
from kiss_cli import secret_store
for name in ("get_secret", "set_secret", "delete_secret"):
    setattr(secret_store, name, forbidden)
'''.replace("ATTEMPTS", repr(str(attempts))).replace("BLOCK_SDK", repr(block_sdk))
    (guard / "sitecustomize.py").write_text(code, encoding="utf-8")
    system = {"SYSTEMROOT", "WINDIR", "COMSPEC", "PATH", "PATHEXT", "TEMP", "TMP",
              "PROCESSOR_ARCHITECTURE", "PROCESSOR_ARCHITEW6432", "PROCESSOR_IDENTIFIER"}
    environment = {key: value for key, value in os.environ.items() if key.upper() in system}
    for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "GEOFORGE_FLOW_KEYS",
                "GEOFORGE_FLOW_REGISTRY", "GEOFORGE_KI_GUARD_HOME", "GEOFORGE_KI_VERIFICATION_HOME"):
        if key in os.environ:
            environment[key] = os.environ[key]
    environment.update({
        "GEOFORGE_APP_DATA_DIR": str(tmp_path / "app-state"),
        "PYTHONPATH": os.pathsep.join(map(str, [guard, SOURCE / "kiss", SOURCE / "ki_tools_common"])),
        "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1",
    })
    return environment, attempts


class _Wire:
    def __init__(self, command, *, cwd, env):
        self.process = subprocess.Popen(
            command, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, encoding="utf-8", bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.lines = Queue()
        self.stdout = []
        self.stderr = []

        def read_stdout():
            for line in self.process.stdout:
                self.stdout.append(line)
                self.lines.put(line)
            self.lines.put(None)

        def read_stderr():
            self.stderr.extend(self.process.stderr)

        self.readers = [threading.Thread(target=read_stdout, daemon=True),
                        threading.Thread(target=read_stderr, daemon=True)]
        for reader in self.readers:
            reader.start()

    def send(self, method, params=None, *, ident=None):
        message = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        if ident is not None:
            message["id"] = ident
        self.process.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
        self.process.stdin.flush()

    def receive(self, identifiers):
        expected = set(identifiers)
        messages = {}
        deadline = time.monotonic() + 15
        while expected:
            try:
                line = self.lines.get(timeout=max(0.01, deadline - time.monotonic()))
            except Empty:
                pytest.fail("MCP response timed out: " + "".join(self.stderr))
            assert line is not None, "MCP stopped before response: " + "".join(self.stderr)
            try:
                message = json.loads(line)
            except ValueError:
                pytest.fail("Non-protocol stdout: " + line)
            assert isinstance(message, dict) and message.get("jsonrpc") == "2.0"
            if "id" not in message:
                continue
            assert message["id"] in expected, message
            messages[message["id"]] = message
            expected.remove(message["id"])
        return messages

    def request(self, ident, method, params=None):
        self.send(method, params, ident=ident)
        return self.receive([ident])[ident]

    def initialize(self):
        response = self.request(1, "initialize", {
            "protocolVersion": PROTOCOL_VERSION, "capabilities": {},
            "clientInfo": {"name": "geoforge-transport-test", "version": "1"},
        })
        assert "error" not in response, response
        assert response["result"]["protocolVersion"] == PROTOCOL_VERSION
        assert "tools" in response["result"]["capabilities"]
        self.send("notifications/initialized", {})
        return response["result"]

    def close(self, *, clean=True):
        if self.process.stdin and not self.process.stdin.closed:
            self.process.stdin.close()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=5)
            if clean:
                pytest.fail("MCP server did not stop on stdin EOF")
        for reader in self.readers:
            reader.join(timeout=2)
        self.process.stdout.close()
        self.process.stderr.close()
        if clean:
            assert self.process.returncode == 0, "".join(self.stderr)


@contextmanager
def _server(tmp_path, project, *, arguments=None, project_env=None):
    pytest.importorskip("mcp", reason="Install kiss-ki[mcp] to run actual transport tests")
    env, attempts = _child_environment(tmp_path)
    if project_env is not None:
        env["GEOFORGE_PROJECT"] = str(project_env)
    cwd = tmp_path / "启动 elsewhere with spaces"
    cwd.mkdir(exist_ok=True)
    command = [sys.executable, "-m", "kiss_cli.mcp_server"]
    command += ["--project", str(project)] if arguments is None else arguments
    wire = _Wire(command, cwd=cwd, env=env)
    clean = False
    try:
        yield wire
        clean = True
    finally:
        wire.close(clean=clean)
    assert not attempts.exists(), "The server attempted forbidden external work"
    assert not list(cwd.iterdir()), "Launch directory was modified"
    assert PRIVATE not in "".join(wire.stdout + wire.stderr)


def _tool_response(response, *, ok=True):
    assert "error" not in response, response
    result = response["result"]
    assert result.get("isError", False) is (not ok)
    envelope = result["structuredContent"]
    assert envelope["schema_version"] == "geoforge.runtime.v1"
    assert envelope["ok"] is ok
    assert result["content"] == [{"type": "text", "text": result["content"][0]["text"]}]
    assert json.loads(result["content"][0]["text"]) == envelope
    return envelope


@pytest.mark.parametrize("verified", [False, True])
def test_actual_stdio_handshake_discovery_calls_and_eof(service_case, tmp_path, monkeypatch, verified):
    project, ki, manifest, *_ = service_case
    if verified:
        _passing(monkeypatch)
        assert pv.verify(project, ki, manifest)["ok"]
    direct = RuntimeService(project)
    expected = direct.call("inspect_project", {"project_id": direct.project_id})
    expected_bindings = direct.call("inspect_bindings", {"project_id": direct.project_id})
    before = _project_bytes(project)
    with _server(tmp_path, project) as wire:
        assert wire.initialize()["serverInfo"]["name"] == "geoforge"
        listed = wire.request(2, "tools/list", {})["result"]["tools"]
        assert {row["name"] for row in listed} == {"get_capabilities", "inspect_project", "inspect_bindings"}
        assert all(row["annotations"]["readOnlyHint"] is True for row in listed)
        assert all(row["annotations"]["destructiveHint"] is False for row in listed)
        caps = _tool_response(wire.request(3, "tools/call", {"name": "get_capabilities", "arguments": {}}))
        assert caps["result"]["project_id"] == direct.project_id
        inspected = _tool_response(wire.request(4, "tools/call", {
            "name": "inspect_project", "arguments": {"project_id": direct.project_id},
        }))
        assert inspected == expected
        bindings = _tool_response(wire.request(5, "tools/call", {
            "name": "inspect_bindings", "arguments": {"project_id": direct.project_id},
        }))
        assert bindings == expected_bindings
    assert _project_bytes(project) == before


@pytest.mark.parametrize("name,arguments,code", [
    ("get_capabilities", {"private": PRIVATE}, "invalid_arguments"),
    ("inspect_project", {}, "invalid_arguments"),
    ("inspect_project", {"project_id": 123}, "invalid_arguments"),
    ("inspect_project", {"project_id": PRIVATE}, "project_mismatch"),
    ("inspect_bindings", {}, "invalid_arguments"),
    ("inspect_bindings", {"project_id": PRIVATE}, "project_mismatch"),
    ("approve", {"private": PRIVATE}, "unknown_operation"),
])
def test_tool_failures_are_structured_redacted_and_leave_connection_usable(service_case, tmp_path, name, arguments, code):
    project, *_ = service_case
    before = _project_bytes(project)
    with _server(tmp_path, project) as wire:
        wire.initialize()
        failed = _tool_response(wire.request(2, "tools/call", {"name": name, "arguments": arguments}), ok=False)
        assert failed["error"]["code"] == code
        _tool_response(wire.request(3, "tools/call", {"name": "get_capabilities", "arguments": {}}))
    assert _project_bytes(project) == before


def test_private_saved_report_does_not_leak_over_wire(service_case, tmp_path):
    project, *_ = service_case
    (project / "runs" / projectrun.STATE_FILE).write_text(json.dumps({
        "status": "failed", "summary": PRIVATE, "goal": "https://private.invalid/?token=" + PRIVATE,
    }), encoding="utf-8")
    service = RuntimeService(project)
    before = _project_bytes(project)
    with _server(tmp_path, project) as wire:
        wire.initialize()
        result = _tool_response(wire.request(2, "tools/call", {
            "name": "inspect_project", "arguments": {"project_id": service.project_id},
        }))
        assert result["result"]["progress"]["status"] == "failed"
    assert _project_bytes(project) == before


def test_concurrent_requests_produce_distinct_valid_responses_and_clean_eof(service_case, tmp_path):
    project, *_ = service_case
    service = RuntimeService(project)
    before = _project_bytes(project)
    with _server(tmp_path, project) as wire:
        wire.initialize()
        wire.send("tools/call", {"name": "get_capabilities", "arguments": {}}, ident=2)
        wire.send("tools/call", {"name": "inspect_project", "arguments": {"project_id": service.project_id}}, ident=3)
        replies = wire.receive([2, 3])
        assert _tool_response(replies[2])["result"]["project_id"] == service.project_id
        assert _tool_response(replies[3])["result"]["project_id"] == service.project_id
    assert _project_bytes(project) == before


@pytest.mark.parametrize("explicit", [False, True])
def test_project_environment_fallback_and_explicit_argument_precedence(service_case, tmp_path, explicit):
    project, *_ = service_case
    arguments = ["--project", str(project)] if explicit else []
    environment_project = tmp_path / "missing-env-project" if explicit else project
    with _server(tmp_path, project, arguments=arguments, project_env=environment_project) as wire:
        wire.initialize()
        result = _tool_response(wire.request(2, "tools/call", {"name": "get_capabilities", "arguments": {}}))
        assert result["result"]["project_id"] == RuntimeService(project).project_id


@pytest.mark.parametrize("mode", ["missing_project", "invalid_project", "empty_project", "missing_sdk", "invalid_arguments", "help"])
def test_startup_errors_and_help_need_no_gui_or_sdk(tmp_path, mode):
    env, attempts = _child_environment(tmp_path, block_sdk=True)
    project = tmp_path / "existing-project"
    project.mkdir()
    if mode == "empty_project":
        env["GEOFORGE_PROJECT"] = str(project)
    arguments = {
        "missing_project": [],
        "invalid_project": ["--project", str(tmp_path / PRIVATE)],
        "empty_project": ["--project", ""],
        "missing_sdk": ["--project", str(project)],
        "invalid_arguments": ["--unknown", PRIVATE],
        "help": ["--help"],
    }[mode]
    completed = subprocess.run(
        [sys.executable, "-m", "kiss_cli.mcp_server", *arguments], cwd=tmp_path, env=env,
        input="", capture_output=True, text=True, encoding="utf-8", timeout=15,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert not attempts.exists()
    assert PRIVATE not in completed.stdout + completed.stderr
    assert "Traceback" not in completed.stderr
    if mode == "help":
        assert completed.returncode == 0
        assert "--project" in completed.stdout and not completed.stderr
    else:
        assert completed.returncode == 2
        assert not completed.stdout and "geoforge-mcp:" in completed.stderr
        if mode == "empty_project":
            assert "Select an existing absolute project" in completed.stderr
    assert not list(project.iterdir())
