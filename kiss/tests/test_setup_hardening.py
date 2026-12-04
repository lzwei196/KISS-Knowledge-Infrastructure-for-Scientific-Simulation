"""Stage 7 hardening: headroom per lock, job phase consistency, one lock-route verdict, per-package update acceptance."""
import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from kiss_cli import gui, ki_lock, published_acceptance, setup as setup_flow, setup_capacity, setup_jobs
from .test_ki_lock import GOOD
from .test_gui_setup_jobs import ready  # noqa: F401 - fixture
from .test_setup_final_runtime import case  # noqa: F401 - fixture


def lock(**overrides):
    doc = copy.deepcopy(GOOD)
    doc.update(overrides)
    value, errors = ki_lock.validate(doc)
    assert value is not None, errors
    return value


# ----------------------------------------------------------------- headroom

def test_lock_estimate_counts_cache_unpacked_tree_build_scratch_and_pins():
    doc = copy.deepcopy(GOOD)
    doc["artifacts"] = [{"name": "release", "kind": "archive", "url": "https://example.invalid/demo.zip",
                         "sha256": "a" * 64, "size": 100 * setup_capacity.MIB}]
    doc["toolchain"] = [{"name": "7zr", "kind": "file", "url": "https://example.invalid/7zr.exe",
                         "sha256": "b" * 64, "size": 1 * setup_capacity.MIB, "member": "7zr.exe"}]
    total, words = setup_capacity.lock_estimate(lock(**doc))
    expected = (101 * setup_capacity.MIB                              # download cache
                + 100 * setup_capacity.MIB * setup_capacity.UNPACK_FACTOR + 1 * setup_capacity.MIB   # unpacked
                + setup_capacity.BUILD_SCRATCH_BYTES                  # GOOD has a build step
                + 2 * setup_capacity.PIN_BYTES)                       # two pins
    assert total == expected
    assert "download cache" in words and "build scratch" in words and "2 Python pin(s)" in words
    doc["build"] = {"steps": []}
    doc["python"] = {"requirements": []}
    total_plain, words_plain = setup_capacity.lock_estimate(lock(**doc))
    assert total_plain == 101 * setup_capacity.MIB + 401 * setup_capacity.MIB
    assert "build scratch" not in words_plain and "pin" not in words_plain
    assert setup_capacity.human(3 * setup_capacity.GIB) == "3.0 GiB" and setup_capacity.human(5 * setup_capacity.MIB) == "5 MiB"
    assert setup_capacity.human(5 * setup_capacity.MIB + 1) == "6 MiB", "figures round up, never down"


def test_require_setup_asks_for_the_lock_s_gigabytes_not_a_reserve(tmp_path, monkeypatch):
    doc = copy.deepcopy(GOOD)
    doc["artifacts"] = [{"name": "octave", "kind": "archive", "url": "https://example.invalid/octave.7z",
                         "sha256": "a" * 64, "size": 481 * setup_capacity.MIB}]
    big = lock(**doc)
    monkeypatch.setattr(setup_capacity, "_volume", lambda path: (1, "D:\\", 1 * setup_capacity.GIB))
    monkeypatch.setattr(setup_capacity, "_allocation", lambda root: 0)
    monkeypatch.setattr(setup_capacity, "_temporary_root", lambda: tmp_path)
    # Without a lock the old 64 MiB reserve is enough.
    volumes = setup_capacity.require_setup(tmp_path / "work", workroot=tmp_path, source_root=None)
    assert volumes and volumes[0]["required_bytes"] == setup_capacity.RESERVE_BYTES
    with pytest.raises(setup_capacity.CapacityError) as caught:
        setup_capacity.require_setup(tmp_path / "work", workroot=tmp_path, source_root=None, lock=big)
    message = str(caught.value)
    assert "GiB needed" in message and "lock Demo" in message and "download cache" in message
    response = caught.value.response()
    assert response["code"] == "setup_storage_capacity" and response["capacity"][0]["required_bytes"] > setup_capacity.GIB
    assert any("lock Demo" in purpose for purpose in response["capacity"][0]["purposes"])


def test_setup_start_passes_the_lock_to_the_headroom_check(ready, monkeypatch):
    c = ready
    seen = {}
    monkeypatch.setattr(gui.Handler, "_lock_for", lambda self, ki: lock())

    def require_setup(root, *, workroot, source_root=None, lock=None):
        seen["lock"] = lock
        raise setup_capacity.CapacityError([{"path": "D:\\", "free_bytes": 1, "required_bytes": 2, "purposes": ["lock Demo"]}])

    monkeypatch.setattr(setup_capacity, "require_setup", require_setup)
    c.handler._stream_agent_setup({"model": "Demo"})
    assert seen["lock"].identity == lock().identity
    assert c.responses[-1][0] == 507 and c.responses[-1][1]["code"] == "setup_storage_capacity"
    c.handler._stream_agent_setup({"model": "Demo", "provider": "api:deepseek", "agent_after_lock": True})
    assert seen["lock"] is None, "the agent-after-lock request is not sized by the lock"


# ------------------------------------------------------------ job consistency

def test_a_finished_job_s_phase_is_its_state(tmp_path):
    workroot, root = tmp_path / "work", tmp_path / "work" / "demo"
    job = setup_jobs.start(workroot, "Demo", root, "fixture")
    job.update(phase="installing", detail="half way")
    assert setup_jobs.status(workroot, "Demo")["phase"] == "installing"
    finished = job.finish("failed", "fixture failure")
    assert finished["state"] == "failed" and finished["phase"] == "failed"
    saved = setup_jobs.status(workroot, "Demo")
    assert saved["state"] == saved["phase"] == "failed" and not saved["active"]
    assert job.update(phase="verifying")["phase"] == "failed", "a terminal job cannot move back to a phase"


def test_old_records_with_an_in_flight_phase_read_consistently():
    public = setup_jobs._public({"id": "x", "state": "completed", "phase": "installing"})
    assert public["phase"] == "completed" and not public["active"]
    live = setup_jobs._public({"id": "x", "state": "running", "phase": "installing"})
    assert live["phase"] == "installing" and live["active"]


# ---------------------------------------------------------- one lock verdict

def test_lock_route_ends_on_the_engine_s_verdict_without_a_second_final_check(ready, monkeypatch):
    c = ready
    monkeypatch.setattr(gui.Handler, "_lock_for", lambda self, ki: lock())
    monkeypatch.setattr(gui.api, "run", lambda *a, **k: pytest.fail("no provider on the lock route"))
    writes = []

    def run_install(ki, man, root, emit, repo_root, **kwargs):
        writes.append("engine")
        (Path(root) / "status.json").write_text(json.dumps({"model": "Demo", "ok": True, "verified_at": 1.0,
            "primary_error": None, "verdict": {"software": "verified-native", "contract": "passed", "science": "untested"}}),
            encoding="utf-8")
        emit("fixture deterministic install\n")

    monkeypatch.setattr(gui, "run_install", run_install)
    monkeypatch.setattr(gui.Handler, "_record_agent_preflight",
                        lambda self, *a, **k: pytest.fail("the final check must not rerun on the lock route"))
    monkeypatch.setattr(gui.Handler, "_status_for", lambda self, ki, **kw: {"state": "verified", "can_run": True})
    c.handler._stream_agent_setup({"model": "Demo"})
    job = setup_jobs.status(c.workroot, "Demo")
    assert job["state"] == "completed" and job["phase"] == "completed", job
    assert writes == ["engine"] and "is verified and ready to use" in "".join(c.output)
    status = json.loads((c.root / "status.json").read_text(encoding="utf-8"))
    assert status["ok"] and status["verdict"]["software"] == "verified-native", "the engine's verdict is the only one written"


def test_lock_route_failure_reports_the_engine_s_primary_error(ready, monkeypatch):
    c = ready
    monkeypatch.setattr(gui.Handler, "_lock_for", lambda self, ki: lock())

    def run_install(ki, man, root, emit, repo_root, **kwargs):
        (Path(root) / "status.json").write_text(json.dumps({"model": "Demo", "ok": False,
            "primary_error": {"name": "acquire[lock]", "detail": "product bytes differ from the lock"}}), encoding="utf-8")

    monkeypatch.setattr(gui, "run_install", run_install)
    monkeypatch.setattr(gui.Handler, "_record_agent_preflight",
                        lambda self, *a, **k: pytest.fail("the final check must not rerun on the lock route"))
    c.handler._stream_agent_setup({"model": "Demo"})
    job = setup_jobs.status(c.workroot, "Demo")
    assert job["state"] == "failed" and "acquire[lock]: product bytes differ" in job["detail"]


# ------------------------------------------------- per-package acceptance

def test_rejected_packages_ride_along_but_at_least_one_must_be_accepted(monkeypatch):
    origin = {"packages": {"A": {"digest": "a" * 64, "path": "models/A"}, "B": {"digest": "b" * 64, "path": "models/B"}}}
    checked = []
    monkeypatch.setattr(published_acceptance, "require_current", lambda root, report, *, name, origin: checked.append(name))
    rows = [{"name": "A", "state": "PublishedPackageAccepted", "candidate_digest": "a" * 64, "report": {"ok": True}},
            {"name": "B", "state": "PublicationRejected", "detail": "preflight_check.py has invalid syntax", "report": None}]
    published_acceptance._require_package_reports(Path("/snapshot"), origin, rows)
    assert checked == ["A"], "only the accepted package is bound"
    with pytest.raises(ValueError, match="carry its reason"):
        published_acceptance._require_package_reports(Path("/snapshot"), origin, [rows[0], {**rows[1], "detail": ""}])
    with pytest.raises(ValueError, match="accepted no package"):
        published_acceptance._require_package_reports(Path("/snapshot"), origin, [
            {**rows[1], "name": "A"}, rows[1]])
    with pytest.raises(ValueError, match="does not cover every package"):
        published_acceptance._require_package_reports(Path("/snapshot"), origin, [rows[0]])
    assert "all-packages-current-published-kdt-v1" in published_acceptance.SNAPSHOT_CONTRACTS
    assert published_acceptance.SNAPSHOT_CONTRACT in published_acceptance.SNAPSHOT_CONTRACTS


def test_validate_keeps_accepted_packages_when_one_is_rejected(tmp_path, monkeypatch):
    from kiss_cli import doctor, ki_updates, ki_verification
    from kiss_cli.catalog import Catalog
    root = tmp_path / "incoming"
    for name in ("Alpha", "Beta", "Gamma"):
        ki = root / "models" / name
        ki.mkdir(parents=True)
        (ki / "SKILL.md").write_text(f"# {name}\n", encoding="utf-8")
    (root / "ki_tools_common" / "ki_tools_common").mkdir(parents=True)
    (root / "ki_tools_common" / "ki_tools_common" / "__init__.py").write_text("# helpers\n", encoding="utf-8")
    (root / "ki_tools_common" / "pyproject.toml").write_text("[project]\nname = 'ki_tools_common'\n", encoding="utf-8")
    current = tmp_path / "current"
    (current / "models").mkdir(parents=True)
    manager = object.__new__(ki_updates.UpdateManager)
    manager.current_library_root = current
    manager._published_origin = {"packages": {}}
    manager._ki_verification = []
    manager._progress = lambda *a, **k: None
    monkeypatch.setattr(ki_updates, "data_ki_root", lambda r: None)
    monkeypatch.setattr(doctor, "check_ki", lambda ki: [])
    monkeypatch.setattr(doctor, "check_cross_model", lambda catalog: [])
    monkeypatch.setattr(ki_updates, "_reference_case_summary", lambda catalog, findings: None)
    monkeypatch.setattr(ki_updates, "_snapshot_content_hash", lambda r: "same")
    monkeypatch.setattr(ki_verification, "detect_kind", lambda r: "process_model")

    def verify_candidate(ki_root, *, name, kind, origin):
        if name == "Beta":
            raise ValueError("preflight_check.py does not contain the PREFLIGHT_REPORT= contract")
        return {"ok": True, "candidate_digest": "d" * 64}

    monkeypatch.setattr(published_acceptance, "verify_candidate", verify_candidate)
    monkeypatch.setattr(published_acceptance, "require_current", lambda *a, **k: None)
    monkeypatch.setattr(ki_updates, "_portability_files", lambda catalog, root: [])
    count, warnings, preview = manager._validate(root)
    assert count == 3 and warnings == 0
    states = {row["name"]: row["state"] for row in manager._ki_verification}
    assert states == {"Alpha": "PublishedPackageAccepted", "Beta": "PublicationRejected", "Gamma": "PublishedPackageAccepted"}
    assert manager._rejected_packages == [{"ki": "Beta", "severity": doctor.BLOCK, "check": "kdt-verification",
                                           "detail": "preflight_check.py does not contain the PREFLIGHT_REPORT= contract", "count": 1}]
    # Every package rejected is still a refused snapshot.
    manager._ki_verification = []
    monkeypatch.setattr(published_acceptance, "verify_candidate",
                        lambda ki_root, *, name, kind, origin: (_ for _ in ()).throw(ValueError("all bad")))
    with pytest.raises(ki_updates.SnapshotValidationError, match="3 KI package\\(s\\) rejected"):
        manager._validate(root)
