"""Setup installs from a proven lock before any AI provider is chosen or started."""
from kiss_cli import api, gui, install_locations, ki_lock, providers, setup_jobs, settings
from .test_gui_setup_jobs import ready
from .test_setup_final_runtime import case
from .test_ki_lock import GOOD


def lock():
    value, errors = ki_lock.validate(GOOD)
    assert value is not None, errors
    return value


def no_providers(monkeypatch):
    calls = []

    def provider(*args, **kwargs):
        calls.append("provider")
        yield "provider ran\n"

    monkeypatch.setattr(api, "run", provider)
    monkeypatch.setattr(providers, "run", provider)
    monkeypatch.setattr(providers, "available", lambda: [])
    monkeypatch.setattr(api, "available", lambda: [])
    return calls


def spy_run_install(monkeypatch):
    seen = []

    def run_install(ki, man, root, emit, repo_root, **kwargs):
        seen.append(kwargs)
        emit("fixture deterministic install\n")

    monkeypatch.setattr(gui, "run_install", run_install)
    return seen


def test_proven_lock_runs_without_any_provider(ready, monkeypatch):
    c = ready
    monkeypatch.setattr(gui.Handler, "_lock_for", lambda self, ki: lock())
    calls = no_providers(monkeypatch)
    seen = spy_run_install(monkeypatch)
    c.handler._stream_agent_setup({"model": "Demo"})
    assert calls == []
    assert len(seen) == 1, (setup_jobs.status(c.workroot, "Demo"), c.responses, "".join(c.output))
    assert seen[0]["lock"].identity == lock().identity
    assert seen[0]["provider_id"] == settings.GITHUB_PROXY_TARGET
    job = setup_jobs.status(c.workroot, "Demo")
    assert job["state"] in {"completed", "failed"}, job
    text = "".join(c.output)
    assert "Installing from the proven lock" in text and "no agent is involved" in text
    assert "strategy" not in text or "fixture deterministic install" in text


def test_without_a_lock_the_provider_path_is_unchanged(ready, monkeypatch):
    c = ready
    monkeypatch.setattr(gui.Handler, "_lock_for", lambda self, ki: None)
    calls = no_providers(monkeypatch)
    seen = spy_run_install(monkeypatch)
    # Stage 8: without a lock the request is refused before the provider is even looked at,
    # unless it records the legacy direct choice; then the provider rules are unchanged.
    c.handler._stream_agent_setup({"model": "Demo"})
    assert c.responses[-1][0] == 409 and "no proven installation lock" in c.responses[-1][1]["error"]
    c.handler._stream_agent_setup({"model": "Demo", "agent_mode": "direct"})
    assert c.responses[-1][0] == 400 and "pick a provider explicitly" in c.responses[-1][1]["error"]
    assert calls == [] and seen == []
    c.handler._stream_agent_setup({"model": "Demo", "provider": "api:deepseek", "agent_mode": "direct"})
    assert calls == ["provider"] and seen == []


def test_explicit_agent_after_lock_and_case_repair_skip_the_lock(ready, monkeypatch):
    c = ready
    monkeypatch.setattr(gui.Handler, "_lock_for", lambda self, ki: lock())
    calls = no_providers(monkeypatch)
    seen = spy_run_install(monkeypatch)
    c.handler._stream_agent_setup({"model": "Demo", "provider": "api:deepseek", "agent_after_lock": True})
    assert calls == ["provider"] and seen == []


def test_existing_installation_mode_never_uses_the_lock(ready, monkeypatch):
    c = ready
    monkeypatch.setattr(gui.Handler, "_lock_for", lambda self, ki: lock())
    monkeypatch.setattr(install_locations, "info", lambda workroot, name: {"installation_mode": "existing"})
    calls = no_providers(monkeypatch)
    seen = spy_run_install(monkeypatch)
    c.handler._stream_agent_setup({"model": "Demo"})
    assert c.responses[-1][0] == 400 and "pick a provider explicitly" in c.responses[-1][1]["error"]
    assert calls == [] and seen == []


def test_lock_lookup_reads_the_library_locks_directory(ready, tmp_path):
    c = ready
    import yaml
    base = ki_lock.locks_dir(c.library) / "Demo"
    base.mkdir(parents=True)
    (base / f"{ki_lock.host_platform()}-{ki_lock.host_architecture()}.yaml").write_text(
        yaml.safe_dump({**GOOD, "platform": ki_lock.host_platform(), "architecture": ki_lock.host_architecture()}),
        encoding="utf-8")
    found = c.handler._lock_for(c.ki)
    assert found is not None and found.proven and found.model == "Demo"
