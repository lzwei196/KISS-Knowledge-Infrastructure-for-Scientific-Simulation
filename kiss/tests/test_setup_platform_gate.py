"""Setup never starts an agent against a contract that cannot pass on this platform."""
from pathlib import Path

from kiss_cli import api, doctor, ki_lock, ki_platform_lint as lint, providers, setup_jobs
from .test_gui_setup_jobs import ready
from .test_setup_final_runtime import case


def unsupported(platform="windows"):
    return lint.Verdict("Demo", platform, "unsupported", "stub", None, [
        lint.Finding("linux-linker-probe", lint.BLOCK, platform, "runs `ldd`, a Linux-only linker probe: ldd", 12),
        lint.Finding("extensionless-executable", lint.WARN, platform, "no .exe", 20)])


def supported(platform="windows"):
    return lint.Verdict("Demo", platform, "declared", "recipe", "kiss.windows.yaml", [])


def spy_providers(monkeypatch):
    calls = []

    def provider(*args, **kwargs):
        calls.append(1)
        yield "Fixture provider completed.\n"

    monkeypatch.setattr(api, "run", provider)
    monkeypatch.setattr(providers, "run", provider)
    return calls


def test_unsupported_contract_refuses_setup_before_any_provider_or_job(ready, monkeypatch):
    c = ready
    monkeypatch.setattr(lint, "host_verdict", lambda ki, **kw: unsupported())
    calls = spy_providers(monkeypatch)
    c.handler._stream_agent_setup({"model": "Demo", "provider": "api:deepseek", "agent_mode": "direct"})
    status, payload = c.responses[-1]
    assert status == 409
    assert "not available on Windows" in payload["error"] and "line 12" in payload["error"]
    assert payload["platform"]["status"] == "unsupported" and payload["platform"]["blocking"] == 1
    assert calls == []
    assert c.output == []
    assert setup_jobs.status(c.workroot, "Demo") is None


def test_explicit_override_still_runs_the_agent(ready, monkeypatch):
    c = ready
    monkeypatch.setattr(lint, "host_verdict", lambda ki, **kw: unsupported())
    calls = spy_providers(monkeypatch)
    c.handler._stream_agent_setup({"model": "Demo", "provider": "api:deepseek", "allow_unsupported_platform": True,
                                    "agent_mode": "direct"})
    assert calls == [1]
    assert setup_jobs.status(c.workroot, "Demo") is not None


def test_verified_installation_on_this_machine_is_never_refused(ready, monkeypatch):
    c = ready
    monkeypatch.setattr(lint, "host_verdict", lambda ki, **kw: unsupported())
    monkeypatch.setattr(c.handler, "_status_for", lambda ki, **kw: {"state": "verified", "can_run": True})
    calls = spy_providers(monkeypatch)
    c.handler._stream_agent_setup({"model": "Demo", "provider": "api:deepseek", "agent_mode": "direct"})
    assert calls == [1]


def test_supported_contract_is_unchanged(ready, monkeypatch):
    c = ready
    monkeypatch.setattr(lint, "host_verdict", lambda ki, **kw: supported())
    calls = spy_providers(monkeypatch)
    c.handler._stream_agent_setup({"model": "Demo", "provider": "api:deepseek", "agent_mode": "direct"})
    assert calls == [1]
    status = c.handler._status_for(c.ki)
    assert "platform_support" not in status


def test_status_label_says_not_available_instead_of_setup_needed(ready, monkeypatch):
    c = ready
    monkeypatch.setattr(lint, "host_verdict", lambda ki, **kw: unsupported())
    status = c.handler._status_for(c.ki)
    assert status["label"] == "Not available on Windows"
    assert status["can_run"] is False
    assert status["platform_support"] == {"status": "unsupported", "route": "stub", "blocking": 1,
                                          "codes": ["linux-linker-probe"]}
    assert status["primary_error"]["name"] == "platform-unsupported"
    assert "line 12" in status["primary_error"]["detail"]


def test_status_read_survives_a_lint_failure(ready, monkeypatch):
    c = ready

    def broken(ki, **kw):
        raise RuntimeError("lint exploded")

    monkeypatch.setattr(lint, "host_verdict", broken)
    status = c.handler._status_for(c.ki)
    # Stage 8: a lock-less KI is "No installation lock for <platform>", not "Setup needed".
    assert status["label"] == ki_lock.no_lock_label() and "platform_support" not in status
    assert status["lock_coverage"]["covered"] is False


def test_doctor_records_platform_findings_as_information_only(ready, monkeypatch):
    c = ready
    monkeypatch.setattr(lint, "host_verdict", lambda ki, **kw: unsupported())
    findings = doctor.check_ki(c.ki)
    platform = [f for f in findings if f.check == "platform-windows"]
    assert len(platform) == 1 and platform[0].severity == doctor.INFO
    assert platform[0].detail.startswith("linux-linker-probe:")
    assert not any(f.severity == doctor.BLOCK and f.check.startswith("platform-") for f in findings)


def test_real_fixture_contract_is_supported_on_this_host(ready):
    """The Demo fixture's own preflight has no platform-specific expectation."""
    c = ready
    verdict = lint.host_verdict(c.ki)
    assert verdict is None or verdict.supported, verdict and verdict.to_dict()
    assert isinstance(Path(c.ki.root), Path)
