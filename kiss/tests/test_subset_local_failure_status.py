"""Local download failures and retries retain truthful, approved acquisition state.

Transport, approvals, input files and storage failures are isolated fixtures.
"""
import hashlib
import json
from types import SimpleNamespace

import pytest

from kiss_cli import acquire, obs_subset
from .test_flowgate import _ki, _plan, _session
from .test_obs_subset import BODY, EST, Response, client, json_response, ready


@pytest.fixture(autouse=True)
def isolated_authority(tmp_path, monkeypatch):
    # Projects are tmp_path/project; signing/guard authority must remain outside them.
    for key, name in {
        "GEOFORGE_FLOW_KEYS": "keys", "GEOFORGE_FLOW_REGISTRY": "registry",
        "GEOFORGE_KI_GUARD_HOME": "guard", "GEOFORGE_KI_VERIFICATION_HOME": "verification",
    }.items():
        monkeypatch.setenv(key, str(tmp_path / "authority" / name))


def _manifest(data):
    digest = hashlib.sha256(data).hexdigest()
    return {"job_id": "job1", "dataset_id": BODY["dataset_id"], "ready": True,
            "n_parts": 1, "total_bytes": len(data),
            "parts": [{"n": 0, "name": "rain.dat", "bytes": len(data), "sha256": digest}]}


def _append_attempt(transport, manifest, *, aggregate=False, data=None):
    responses = [json_response({"status": "ready"})]
    if aggregate:
        responses.append(json_response({"status": "ready"}))
    responses.append(json_response(manifest))
    if data is not None:
        responses.append(Response(data, {"X-Content-SHA256": hashlib.sha256(data).hexdigest()}))
    transport._provided_opener.responses.extend(responses)


def _input_hashes(project):
    root = project / "inputs"
    files = [root] if root.is_file() else root.rglob("*") if root.exists() else []
    return {path.relative_to(project).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in files if path.is_file()}


@pytest.mark.parametrize("route", ["direct", "aggregate"])
@pytest.mark.parametrize("fault", ["insufficient_disk", "occupied_destination", "blocked_parent"])
def test_local_rejection_is_saved_and_authorized_retry_preserves_inputs(tmp_path, monkeypatch, route, fault):
    aggregate = route == "aggregate"
    if aggregate:
        ki = _ki(tmp_path)
        project, fs = _session(tmp_path, ki, [
            ("task_received", None), ("kis_resolved", {"selected_kis": ["M"]})])
    else:
        project = tmp_path / "project"
        project.mkdir()
        fs = None
    data = b"synthetic transport; scientific validation remains pending"
    manifest = _manifest(data)
    transport = client(json_response(EST), json_response({"job_id": "job1"}))
    ident = ready(project, transport)
    authorization = obs_subset.read(project, ident)["authorization"]
    if aggregate:
        plan, inventory = _plan(ki)
        plan["steps"][0].update(command=["outputs/q.csv"], cwd=".")
        inventory["items"][0].update(dataset_id=BODY["dataset_id"], chosen_source=BODY["dataset_id"],
            acceptable_sources=[BODY["dataset_id"]], delivery="subset", acquisition_id=ident)
        assert fs.write_plan(plan, inventory) == []
        fs.flow.approval.approve(project, by="user")
        fs.reload_artifacts()
        fs.move("plan_written", {"plan_valid": True})
        fs.move("approved", {"approval": "OK"})
        fs.move("acquire", {"approval": "OK"})
    approved_files = {name: (project / "runs" / name).read_bytes()
                      for name in ("plan.json", "data-inventory.json", "approval.json")} if aggregate else {}
    target = project / "inputs/geoforge_subsets" / ident
    marker = None
    original = b"existing input must survive the rejected attempt and explicit repair"
    if fault == "occupied_destination":
        target.mkdir(parents=True)
        marker = target / "original.txt"
        marker.write_bytes(original)
    elif fault == "blocked_parent":
        marker = project / "inputs"
        marker.write_bytes(original)
    inputs_before = _input_hashes(project)
    _append_attempt(transport, manifest, aggregate=aggregate)
    with monkeypatch.context() as failure:
        if fault == "insufficient_disk":
            failure.setattr(obs_subset.shutil, "disk_usage", lambda _path: SimpleNamespace(free=0))
        if aggregate:
            failed = acquire.run(project, client=transport)
            assert failed["status"] == failed["items"]["forcing"]["status"] == "failed"
            assert failed["items"]["forcing"].get("error")
            assert acquire.status(project) == failed
        else:
            with pytest.raises((ValueError, OSError)):
                obs_subset.download(project, ident, client=transport)

    saved = obs_subset.read(project, ident)
    assert _input_hashes(project) == inputs_before
    assert saved["authorization"] == authorization and saved["job_id"] == "job1"
    assert not saved.get("acquisition_receipt") and not saved.get("bound_receipts")
    requests = [request for request, _ in transport._provided_opener.requests]
    assert not any("/parts/" in request.full_url for request in requests)
    assert not list(project.rglob(".subset-*"))
    if aggregate:
        assert not failed["items"]["forcing"].get("receipt")
        assert fs.flow.receipts.inspect_downloads(project, fs.inventory, approval_sha256=fs.approval_id) == []
        assert approved_files == {name: (project / "runs" / name).read_bytes() for name in approved_files}
    assert saved["status"] == "download_failed"
    assert saved.get("error") and str(project) not in saved["error"]
    assert "Retry" in saved["error"] or "retry" in saved["error"]
    public = json.dumps(obs_subset.presentation(project))
    assert "download_failed" in public

    # Explicit fixture repair models the user freeing space or relocating a conflicting input.
    # No existing data is removed, overwritten or implicitly accepted as this acquisition.
    preserved = tmp_path / "preserved-original-input.txt"
    if marker is not None:
        assert marker.resolve().is_relative_to(tmp_path.resolve())
        assert preserved.resolve().is_relative_to(tmp_path.resolve())
        marker.rename(preserved)
        if fault == "occupied_destination":
            target.rmdir()  # The fixture directory is now empty; no recursive removal.
    _append_attempt(transport, manifest, aggregate=aggregate, data=data)
    retried = acquire.run(project, client=transport) if aggregate else obs_subset.download(project, ident, client=transport)
    current = obs_subset.read(project, ident)
    assert current["status"] == "downloaded" and not current.get("error")
    assert current["authorization"] == authorization and current["job_id"] == "job1"
    assert obs_subset.verified_acquisition(project, current)
    assert current["scientific_validation"] == "pending"
    assert (target / "rain.dat").read_bytes() == data
    if marker is not None:
        assert preserved.read_bytes() == original
    if aggregate:
        assert retried["status"] == retried["items"]["forcing"]["status"] == "done"
        assert not retried["items"]["forcing"].get("error")
        receipts = fs.flow.receipts.inspect_downloads(project, fs.inventory, approval_sha256=fs.approval_id)
        assert len(receipts) == 1 and receipts[0].reusable and receipts[0].bound
        assert approved_files == {name: (project / "runs" / name).read_bytes() for name in approved_files}
    requests = [request for request, _ in transport._provided_opener.requests]
    assert sum(request.method == "POST" and request.full_url.endswith("/subsets/jobs") for request in requests) == 1
    assert sum("/parts/" in request.full_url for request in requests) == 1


def test_low_disk_during_published_file_recovery_retains_signed_evidence(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    data = b"previously published and signed fixture"
    manifest = _manifest(data)
    transport = client(json_response(EST), json_response({"job_id": "job1"}))
    ident = ready(project, transport)
    _append_attempt(transport, manifest, data=data)
    original_save = obs_subset._save
    interrupted = False

    def fail_recording_once(project, state):
        nonlocal interrupted
        if state["status"] == "downloaded" and not interrupted:
            interrupted = True
            raise OSError("synthetic interruption after publication")
        return original_save(project, state)

    with monkeypatch.context() as recording:
        recording.setattr(obs_subset, "_save", fail_recording_once)
        with pytest.raises(OSError, match="synthetic interruption"):
            obs_subset.download(project, ident, client=transport)
    published = obs_subset.read(project, ident)
    assert published["status"] == "download_failed"
    receipt = published["acquisition_receipt"]
    authorization = published["authorization"]
    before = _input_hashes(project)
    _append_attempt(transport, manifest)
    with monkeypatch.context() as storage:
        storage.setattr(obs_subset.shutil, "disk_usage", lambda _path: SimpleNamespace(free=0))
        with pytest.raises(ValueError, match="Insufficient local disk space"):
            obs_subset.download(project, ident, client=transport)
    failed = obs_subset.read(project, ident)
    assert failed["status"] == "download_failed" and failed.get("error")
    assert failed["acquisition_receipt"] == receipt and failed["authorization"] == authorization
    assert _input_hashes(project) == before

    _append_attempt(transport, manifest)
    recovered = obs_subset.download(project, ident, client=transport)
    assert recovered["status"] == "downloaded" and not recovered.get("error")
    assert recovered["acquisition_receipt"] == receipt and recovered["authorization"] == authorization
    assert obs_subset.verified_acquisition(project, recovered) == receipt
    assert _input_hashes(project) == before
    requests = [request for request, _ in transport._provided_opener.requests]
    assert sum("/parts/" in request.full_url for request in requests) == 1
    assert sum(request.method == "POST" and request.full_url.endswith("/subsets/jobs") for request in requests) == 1


def test_failure_record_write_does_not_mask_original_local_error(tmp_path, monkeypatch, caplog):
    project = tmp_path / "project"
    project.mkdir()
    transport = client(json_response(EST), json_response({"job_id": "job1"}))
    ident = ready(project, transport)
    _append_attempt(transport, _manifest(b"fixture"))
    original_save = obs_subset._save
    write_attempts = []

    def fail_failure_record(project, state):
        if state["status"] == "download_failed":
            write_attempts.append(state["status"])
            raise OSError("fixture failure ledger is unavailable")
        return original_save(project, state)

    monkeypatch.setattr(obs_subset, "_save", fail_failure_record)
    monkeypatch.setattr(obs_subset.shutil, "disk_usage", lambda _path: SimpleNamespace(free=0))
    with pytest.raises(ValueError, match="Insufficient local disk space"):
        obs_subset.download(project, ident, client=transport)
    assert write_attempts == ["download_failed"]
    assert "Could not persist subset download failure status" in caplog.text
    # Persistence is impossible in this fixture: report that limit, never fabricate a saved failure.
    assert obs_subset.read(project, ident)["status"] == "ready"
    assert not _input_hashes(project)
    assert not any("/parts/" in request.full_url for request, _ in transport._provided_opener.requests)
