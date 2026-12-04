"""A native CLI that writes a valid request and keeps running is stopped by the host.

The API route already ends its own turn after ``request_user_action``. A CLI agent
writes ``setup-request.json`` with a shell tool and then keeps working: retrying
downloads, renaming binaries or looping on the same blocker. These checks use
isolated fixture providers, never the user's pending setup, to prove that the
shared host notices the waiting request while the CLI is still running, ends the
CLI tree within a bounded time, performs no post-request host work and keeps
Stop and binding checks in charge.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from kiss_cli import api, install, processes, providers, runnable, setup, setup_jobs
from .test_gui_setup_jobs import ready
from .test_setup_final_runtime import case


REQUEST = {"kind": "download", "title": "Supply the official release",
           "message": "Download the protected archive and provide the file."}
FIXTURE = "handoff-running-fixture"
# Generous for a slow machine, far below the old behaviour of waiting for the CLI to exit.
BOUND = 8.0


class FakeProcess:
    """Stands in for ``subprocess.Popen``: terminate() is what the host must call."""

    def __init__(self):
        self.terminated = threading.Event()
        self.terminated_at = None
        self.returncode = None

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated_at = time.monotonic()
        self.returncode = 1
        self.terminated.set()

    kill = terminate


def register_fixture_cli(monkeypatch, provider):
    fake = providers.Provider(name=FIXTURE, binary="fixture", argv=["fixture"],
                              output="text", label="Fixture CLI")
    monkeypatch.setitem(providers.PROVIDERS, fake.name, fake)
    monkeypatch.setattr(providers, "run", provider)
    return f"cli:{FIXTURE}"


def host_spies(c, monkeypatch):
    """Record any host work performed after the provider stream ended."""
    observed = SimpleNamespace(post_provider=[], finished=False, attempts=[])

    def preflight(*args, **kwargs):
        if observed.finished:
            observed.post_provider.append("preflight")
        return install.Step("preflight", False, "fixture engine requires a download")

    monkeypatch.setattr(install, "run_preflight", preflight)

    def operation(label, result):
        def run(*args, **kwargs):
            if observed.finished:
                observed.post_provider.append(label)
            return result
        return run

    monkeypatch.setattr(runnable, "find_binary", operation("find_binary", None))
    monkeypatch.setattr(install, "place_agent_install", operation("place_agent_install", (None, [])))
    monkeypatch.setattr(install, "place_where_the_ki_expects", operation("place_where_ki_expects", []))
    monkeypatch.setattr(runnable, "check", operation("probe", runnable.Verdict("Demo")))
    original_attempt = processes.terminate_attempt

    def terminate_attempt(project, turn_id):
        observed.attempts.append((Path(project), turn_id))
        return original_attempt(project, turn_id)

    monkeypatch.setattr(processes, "terminate_attempt", terminate_attempt)
    return observed


def running_cli(c, observed, *, request_state="waiting", silent=True, lifetime=None,
                before_request=None, session_id="fixture-session"):
    """A fixture CLI stream: write the request, then keep running until terminated.

    ``silent`` models a CLI inside a long tool call that prints nothing; the host
    cannot rely on output to notice the request. ``lifetime`` makes the CLI exit by
    itself after that many seconds instead of waiting to be terminated.
    """
    timeline = SimpleNamespace(request_at=None, ended_at=None, work_after_request=0,
                               proc=None, provider_calls=0)

    def provider(prov, prompt, cwd, *args, session_out=None, runtime_events=None, **kwargs):
        timeline.provider_calls += 1
        proc = FakeProcess()
        timeline.proc = proc
        runtime_events["_process_handle"] = proc
        runtime_events["process"] = {"state": "running", "pid": None}
        yield "Fixture CLI started.\n"
        if before_request:
            before_request()
        if request_state == "malformed":
            (c.root / setup.REQUEST_FILE).write_text(json.dumps({
                "kind": "download", "title": "Missing explanation"}), encoding="utf-8")
        elif request_state == "ready":
            # One atomic write: request_user followed by resume leaves a real
            # waiting request on disk for a moment, which the host rightly
            # treats as a handoff. The answered state is the fixture here.
            (c.root / setup.REQUEST_FILE).write_text(json.dumps({
                **REQUEST, "id": "fixture-ready", "status": "ready",
                "user_note": "Already supplied", "created_at": time.time()}), encoding="utf-8")
        elif request_state == "waiting":
            setup.request_user(c.root, REQUEST)
        timeline.request_at = time.monotonic()
        if session_out is not None:
            session_out["session_id"] = session_id
            session_out["produced"] = True
        deadline = time.monotonic() + (lifetime if lifetime is not None else 20.0)
        while not proc.terminated.is_set() and time.monotonic() < deadline:
            timeline.work_after_request += 1
            if not silent:
                yield "still working on the blocker\n"
            time.sleep(0.05)
        timeline.ended_at = time.monotonic()
        if session_out is not None:
            session_out["returncode"] = proc.returncode if proc.terminated.is_set() else 0
            if not proc.terminated.is_set():
                proc.returncode = 0
        observed.finished = True
        yield "\n\n[Fixture CLI exited 1]" if proc.terminated.is_set() else "\nFixture CLI finished.\n"

    return provider, timeline


def run_setup(c, monkeypatch, provider, *, installation_only=False):
    want = register_fixture_cli(monkeypatch, provider)
    c.handler._stream_agent_setup({"model": "Demo", "provider": want, "agent_mode": "direct",
                                   "installation_only": installation_only})
    return setup_jobs.status(c.workroot, "Demo")


@pytest.mark.parametrize("silent", [True, False])
@pytest.mark.parametrize("installation_only", [False, True])
def test_running_cli_is_stopped_once_its_request_is_valid(ready, monkeypatch, silent, installation_only):
    c = ready
    before = (c.ki.root / "SKILL.md").read_bytes(), (c.live.root / "SKILL.md").read_bytes()
    observed = host_spies(c, monkeypatch)
    provider, timeline = running_cli(c, observed, silent=silent)
    job = run_setup(c, monkeypatch, provider, installation_only=installation_only)
    assert job["state"] == "waiting_for_user", (job, "".join(c.output))
    assert timeline.provider_calls == 1
    assert timeline.proc.terminated.is_set(), "the host never ended the running CLI"
    assert timeline.proc.terminated_at - timeline.request_at < BOUND
    assert observed.post_provider == []
    assert observed.attempts == [(c.root, job["turn_id"])]
    assert setup.request(c.root)["status"] == "waiting"
    assert not c.handler._status_for(c.ki)["can_run"]
    assert not (c.root / "installation-test.json").exists()
    assert before == ((c.ki.root / "SKILL.md").read_bytes(), (c.live.root / "SKILL.md").read_bytes())
    # The CLI's own conversation survives the interruption so the answer resumes it.
    assert setup.cli_session(c.root, FIXTURE) == "fixture-session"
    log = "".join(c.output)
    assert "asked for a user action" in log


@pytest.mark.parametrize("request_state", ["malformed", "ready", "absent"])
def test_running_cli_without_a_valid_waiting_request_is_left_alone(ready, monkeypatch, request_state):
    c = ready
    observed = host_spies(c, monkeypatch)
    provider, timeline = running_cli(c, observed, request_state=request_state, lifetime=2.5)
    job = run_setup(c, monkeypatch, provider)
    assert job["state"] == "failed", (job, "".join(c.output))
    assert not timeline.proc.terminated.is_set()
    assert observed.attempts == []
    assert "preflight" in observed.post_provider
    assert not c.handler._status_for(c.ki)["can_run"]


def test_stop_during_a_running_cli_request_stays_a_cancellation(ready, monkeypatch):
    c = ready
    observed = host_spies(c, monkeypatch)

    def stop():
        job = setup_jobs.status(c.workroot, "Demo")
        setup_jobs.stop(c.workroot, "Demo", job["id"])

    provider, timeline = running_cli(c, observed, before_request=stop)
    job = run_setup(c, monkeypatch, provider)
    assert job["state"] == "cancelled", (job, "".join(c.output))
    assert timeline.proc.terminated.is_set()
    assert observed.post_provider == []
    assert "asked for a user action" not in "".join(c.output)
    assert not c.handler._status_for(c.ki)["can_run"]


def test_interrupted_cli_request_never_restarts_a_fresh_cli(ready, monkeypatch):
    """A resumed CLI that asks again must pause, not be replaced by a new process."""
    c = ready
    setup.request_user(c.root, REQUEST)
    setup.resume(c.root, "Here is the archive")
    (c.root / setup.CLI_SESSION_FILE).write_text(json.dumps({
        FIXTURE: {"id": "earlier-session", "saved_at": time.time()}}), encoding="utf-8")
    monkeypatch.setattr(providers.Provider, "can_resume", lambda self: True)
    observed = host_spies(c, monkeypatch)
    provider, timeline = running_cli(c, observed, session_id="earlier-session")
    job = run_setup(c, monkeypatch, provider)
    assert job["state"] == "waiting_for_user", (job, "".join(c.output))
    assert timeline.provider_calls == 1
    assert timeline.proc.terminated.is_set()
    assert setup.request(c.root)["status"] == "waiting"
    assert setup.cli_session(c.root, FIXTURE) == "earlier-session"


CHILD = r"""
import json, os, subprocess, sys, time
from pathlib import Path
root = Path(sys.argv[1])
grandchild = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
print("GRANDCHILD", grandchild.pid, flush=True)
(root / "setup-request.json").write_text(json.dumps({
    "id": "fixture", "status": "waiting", "kind": "download",
    "title": "Supply the official release",
    "message": "Download the protected archive and provide the file.",
    "created_at": time.time()}), encoding="utf-8")
print("REQUEST WRITTEN", flush=True)
deadline = time.monotonic() + 25
while time.monotonic() < deadline:
    print("still working on the blocker", flush=True)
    time.sleep(0.2)
"""


def pid_alive(pid: int) -> bool:
    if os.name == "nt":
        listing = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                                 capture_output=True, text=True).stdout
        return str(pid) in listing
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_real_child_process_tree_ends_after_its_request(ready, monkeypatch):
    c = ready
    observed = host_spies(c, monkeypatch)
    timeline = SimpleNamespace(proc=None, grandchild=None, request_at=None)

    def provider(prov, prompt, cwd, *args, session_out=None, runtime_events=None, **kwargs):
        proc = subprocess.Popen([sys.executable, "-I", "-c", CHILD, str(c.root)], cwd=str(cwd),
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding="utf-8", bufsize=1)
        timeline.proc = proc
        runtime_events["_process_handle"] = proc
        runtime_events["process"] = {"state": "running", "pid": proc.pid}
        try:
            for line in proc.stdout:
                if line.startswith("GRANDCHILD "):
                    timeline.grandchild = int(line.split()[1])
                elif line.startswith("REQUEST WRITTEN"):
                    timeline.request_at = time.monotonic()
                yield line
        finally:
            proc.stdout.close()
            rc = proc.wait(timeout=30)
            if session_out is not None:
                session_out["returncode"] = rc
                session_out["produced"] = True
            observed.finished = True
        yield f"\n\n[Fixture CLI exited {rc}]"

    job = run_setup(c, monkeypatch, provider)
    ended_at = time.monotonic()
    try:
        assert job["state"] == "waiting_for_user", (job, "".join(c.output))
        assert timeline.proc.poll() is not None
        assert timeline.request_at is not None
        assert ended_at - timeline.request_at < BOUND + 5
        assert observed.post_provider == []
        assert setup.request(c.root)["status"] == "waiting"
        deadline = time.monotonic() + 10
        while pid_alive(timeline.grandchild) and time.monotonic() < deadline:
            time.sleep(0.2)
        assert not pid_alive(timeline.grandchild), "a detached grandchild survived the handoff"
    finally:
        for pid in (getattr(timeline.proc, "pid", None), timeline.grandchild):
            if pid and pid_alive(pid):
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"] if os.name == "nt"
                               else ["kill", "-9", str(pid)], capture_output=True)
