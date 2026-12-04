"""Every setup host route must pause before probing an unanswered request."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from kiss_cli import api, install, install_locations, providers, runnable, setup, setup_intent, setup_jobs
from .test_gui_setup_jobs import ready
from .test_setup_final_runtime import case


REQUEST = {"kind": "download", "title": "Supply the official release",
           "message": "Download the protected archive and provide the file."}


def exercise(c, monkeypatch, *, kind="api", installation_only=False,
             request_state="waiting", after_request=None):
    observed = SimpleNamespace(provider_calls=0, post_provider=[], finished=False)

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

    def provider(*args, **kwargs):
        observed.provider_calls += 1
        if request_state != "absent":
            if request_state == "malformed":
                (c.root / setup.REQUEST_FILE).write_text(json.dumps({
                    "kind": "download", "title": "Missing explanation"}), encoding="utf-8")
            else:
                setup.request_user(c.root, REQUEST)
                if request_state == "ready":
                    setup.resume(c.root, "Already supplied")
                elif request_state == "historical":
                    monkeypatch.setattr(setup, "_request_history", lambda *a: {"status": "historical"})
        observed.finished = True
        if after_request:
            after_request(observed)
        yield "Fixture provider ended after its handoff.\n"

    if kind == "api":
        monkeypatch.setattr(api, "run", provider)
        provider_name = "api:deepseek"
    else:
        fake = providers.Provider(name="handoff-fixture", binary="fixture", argv=["fixture"],
                                  output="text", label="Fixture CLI")
        monkeypatch.setitem(providers.PROVIDERS, fake.name, fake)
        monkeypatch.setattr(providers, "run", provider)
        provider_name = "cli:handoff-fixture"
    c.handler._stream_agent_setup({"model": "Demo", "provider": provider_name, "agent_mode": "direct",
                                   "installation_only": installation_only})
    observed.job = setup_jobs.status(c.workroot, "Demo")
    return observed


@pytest.mark.parametrize("kind", ["api", "cli"])
@pytest.mark.parametrize("installation_only", [False, True])
def test_waiting_request_pauses_all_host_routes_before_final_work(ready, monkeypatch, kind, installation_only):
    c = ready
    before = (c.ki.root / "SKILL.md").read_bytes(), (c.live.root / "SKILL.md").read_bytes()
    result = exercise(c, monkeypatch, kind=kind, installation_only=installation_only)
    assert result.job["state"] == "waiting_for_user", (result.job, c.output)
    assert result.provider_calls == 1
    assert result.post_provider == []
    assert setup.request(c.root)["status"] == "waiting"
    assert not c.handler._status_for(c.ki)["can_run"]
    assert not (c.root / "installation-test.json").exists()
    assert before == ((c.ki.root / "SKILL.md").read_bytes(), (c.live.root / "SKILL.md").read_bytes())


@pytest.mark.parametrize("request_state", ["absent", "ready", "historical", "malformed"])
@pytest.mark.parametrize("installation_only", [False, True])
def test_nonwaiting_or_invalid_request_does_not_skip_final_verification(
        ready, monkeypatch, request_state, installation_only):
    result = exercise(ready, monkeypatch, request_state=request_state, installation_only=installation_only)
    assert result.job["state"] == "failed", (result.job, ready.output)
    assert result.provider_calls == 1
    assert ("probe" if installation_only else "preflight") in result.post_provider
    assert not ready.handler._status_for(ready.ki)["can_run"]


@pytest.mark.parametrize("kind", ["api", "cli"])
@pytest.mark.parametrize("installation_only", [False, True])
def test_stop_dominates_a_new_waiting_request(ready, monkeypatch, kind, installation_only):
    c = ready
    def stop(_observed):
        job = setup_jobs.status(c.workroot, "Demo")
        setup_jobs.stop(c.workroot, "Demo", job["id"])
    result = exercise(c, monkeypatch, kind=kind, installation_only=installation_only, after_request=stop)
    assert result.job["state"] == "cancelled"
    assert result.post_provider == []
    assert not c.handler._status_for(c.ki)["can_run"]


@pytest.mark.parametrize("changed", ["source", "active", "location", "selected_ki", "case_binding"])
@pytest.mark.parametrize("installation_only", [False, True])
def test_changed_setup_binding_cannot_be_accepted_as_a_clean_handoff(
        ready, monkeypatch, changed, installation_only):
    c = ready
    def change(observed):
        if changed in {"source", "active"}:
            target = c.ki.root if changed == "source" else c.live.root
            (target / "SKILL.md").write_text("Changed during fixture provider", encoding="utf-8")
        elif changed == "location":
            original = install_locations.resolve
            monkeypatch.setattr(install_locations, "resolve", lambda *a, **k:
                                c.workroot / "replacement" if observed.finished else original(*a, **k))
        elif changed == "selected_ki":
            c.handler._ki = lambda _name: SimpleNamespace(name="Demo", root=c.library / "other")
        else:
            monkeypatch.setattr(setup_intent, "require_current", lambda *a, **k:
                                (_ for _ in ()).throw(ValueError("fixture project binding changed")))
    result = exercise(c, monkeypatch, installation_only=installation_only, after_request=change)
    assert result.job["state"] == "failed", (result.job, c.output)
    assert result.post_provider == []
    assert setup.request(c.root)["status"] == "waiting", "retain the unanswered request for diagnosis"
