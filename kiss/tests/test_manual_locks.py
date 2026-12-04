"""Gated software: the user supplies the file, the host verifies it, the lock installs it; no agent."""
import copy
import hashlib
import json
import sys
from pathlib import Path

import pytest
import yaml

from kiss_cli import gui, install, install_verdict as iv, ki_lock, lock_author, lock_install, setup as setup_flow, setup_jobs
from .test_lock_install import PROBE_SCRIPT, PRODUCT_NAME, artifact, build_lock, lock_doc, make_zip, offline  # noqa: F401
from .test_setup_projection_binding import case as install_case  # noqa: F401 - fixture for the built-in route
from .test_gui_setup_jobs import ready  # noqa: F401 - fixture
from .test_setup_final_runtime import case  # noqa: F401 - fixture

PE = b"MZ" + b"\x90" * 400 + b"APEX0806 release" + b"\x00" * 100
PLATFORM = ki_lock.host_platform() or "linux"


def manual_doc(**product_extra):
    doc = lock_doc(status="manual", artifacts=[{
        "name": "installer", "kind": "manual", "filename": "Demo0806.exe",
        "url": "https://example.invalid/licensed/demo", "accept": {"pe": True, "min_size": 400, "contains": ["APEX0806"]}}])
    doc["product"] = {"path": "Demo0806.exe", "verify": "probe", **product_extra}
    return doc


# ---------------------------------------------------------------------- schema

def test_manual_artifact_and_manual_status_validate():
    lock = build_lock(manual_doc())
    assert lock.status == "manual" and lock.usable and not lock.proven and lock.host_installable
    assert lock.manual_artifacts[0].filename == "Demo0806.exe" and not lock.manual_artifacts[0].extract
    assert lock.manual_artifacts[0].accept == {"pe": True, "min_size": 400, "contains": ["APEX0806"]}
    archive = manual_doc()
    archive["artifacts"][0].update(filename="Demo-*.zip", accept={"min_size": 10})
    assert build_lock(archive).manual_artifacts[0].extract, "archives are extracted by default"


@pytest.mark.parametrize("mutate, message", [
    (lambda d: d["artifacts"][0].pop("filename"), "needs filename"),
    (lambda d: d["artifacts"][0].update(filename="sub/dir.exe"), "needs filename"),
    (lambda d: d["artifacts"][0].pop("accept"), "needs sha256 or accept"),
    (lambda d: d["artifacts"][0].update(accept={"magic": True}), "accept may only contain"),
    (lambda d: d["artifacts"][0].update(accept={"min_size": -1}), "accept.min_size"),
    (lambda d: d["artifacts"][0].update(accept={"contains": []}), "accept.contains"),
    (lambda d: d["artifacts"][0].update(url="http://example.invalid/x"), "https"),
    (lambda d: d.update(status="proven"), "status: manual"),
    (lambda d: d["product"].update(verify="bytes"), "product.verify: probe"),
])
def test_manual_artifact_rules(mutate, message):
    doc = manual_doc()
    mutate(doc)
    lock, errors = ki_lock.validate(doc)
    assert lock is None and any(message in e for e in errors), errors


def test_status_manual_needs_a_manual_artifact():
    doc = lock_doc(status="manual", artifacts=[artifact("release", "https://example.invalid/demo.zip", b"x")])
    lock, errors = ki_lock.validate(doc)
    assert lock is None and any("needs at least one manual artifact" in e for e in errors)


def test_a_hash_pinned_manual_artifact_may_pin_the_product_bytes():
    data = PE
    doc = manual_doc()
    doc["artifacts"][0] = {"name": "installer", "kind": "manual", "filename": "Demo0806.exe",
                           "url": "https://example.invalid/licensed/demo", "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
    doc["product"] = {"path": "Demo0806.exe", "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
    lock = build_lock(doc)
    assert lock.usable and lock.byte_pinned


# ---------------------------------------------------------------------- runner

def test_missing_file_asks_the_user_with_the_official_page_and_rules(tmp_path):
    lock = build_lock(manual_doc())
    with pytest.raises(lock_install.ManualInputNeeded) as caught:
        lock_install.acquire(lock, tmp_path / "prefix", sys.executable, {}, supplied=tmp_path / "user-files")
    need = caught.value
    assert need.artifact.filename == "Demo0806.exe" and need.reason is None
    request = lock_install.manual_request(need, tmp_path / "work", lock)
    assert request["kind"] == "download" and request["url"] == "https://example.invalid/licensed/demo"
    assert request["title"] == "Provide Demo0806.exe for Demo"
    assert "cannot download" in request["message"] and "no agent is involved" in request["message"]
    assert "pe=True" in request["message"] and request["expected_path"].endswith("user-files")
    assert not (tmp_path / "prefix" / "Demo0806.exe").exists()


def test_a_wrong_or_renamed_file_is_refused_with_the_reason(tmp_path):
    lock = build_lock(manual_doc())
    inbox = tmp_path / "user-files"
    inbox.mkdir()
    (inbox / "Demo0806.exe").write_bytes(b"%PDF-1.4 not a program" + b"\x00" * 500)
    with pytest.raises(lock_install.ManualInputNeeded, match="not a Windows PE executable"):
        lock_install.acquire(lock, tmp_path / "p1", sys.executable, {}, supplied=inbox)
    (inbox / "Demo0806.exe").write_bytes(b"MZ" + b"\x00" * 500)
    with pytest.raises(lock_install.ManualInputNeeded, match="does not contain the expected text"):
        lock_install.acquire(lock, tmp_path / "p2", sys.executable, {}, supplied=inbox)
    (inbox / "Demo0806.exe").write_bytes(b"MZ" + b"APEX0806" + b"\x00" * 10)
    with pytest.raises(lock_install.ManualInputNeeded, match="smaller than the expected minimum"):
        lock_install.acquire(lock, tmp_path / "p3", sys.executable, {}, supplied=inbox)
    (inbox / "Demo0806.exe").write_bytes(PE)
    (inbox / "demo0806.EXE").write_bytes(PE) if sys.platform != "win32" else None
    pinned = manual_doc()
    pinned["artifacts"][0] = {"name": "installer", "kind": "manual", "filename": "Demo0806.exe",
                              "url": "https://example.invalid/licensed/demo", "sha256": "f" * 64, "size": len(PE)}
    with pytest.raises(lock_install.ManualInputNeeded, match="is not the expected file"):
        lock_install.acquire(build_lock(pinned), tmp_path / "p4", sys.executable, {}, supplied=inbox)
    message = lock_install.manual_request(
        lock_install.ManualInputNeeded(lock.manual_artifacts[0], inbox, "bad bytes"), tmp_path, lock)["message"]
    assert message.startswith("The supplied file was refused: bad bytes")


def test_an_accepted_file_is_staged_verified_and_recorded(tmp_path):
    lock = build_lock(manual_doc())
    inbox = tmp_path / "user-files"
    inbox.mkdir()
    (inbox / "Demo0806.exe").write_bytes(PE)
    lines = []
    step, binary = lock_install.acquire(lock, tmp_path / "prefix", sys.executable, {}, supplied=inbox, emit=lines.append)
    assert step.ok, step.detail
    assert binary == tmp_path / "prefix" / "Demo0806.exe" and binary.read_bytes() == PE
    assert step.evidence["supplied"] == [{"name": "installer", "filename": "Demo0806.exe",
                                          "sha256": hashlib.sha256(PE).hexdigest(), "size": len(PE),
                                          "accepted_by": "structure (PE header, size, embedded text 'APEX0806')"}]
    assert "supplied by the user, accepted by structure" in "".join(lines)
    assert step.evidence["product"]["sha256"] == hashlib.sha256(PE).hexdigest()


def test_a_supplied_archive_is_extracted_like_any_other(tmp_path):
    data = make_zip({f"bin/{PRODUCT_NAME}": PROBE_SCRIPT.encode(), "bin/libdemo.dll": b"MZdll"})
    doc = lock_doc(status="manual", artifacts=[{
        "name": "release", "kind": "manual", "filename": "Demo-*.zip", "url": "https://example.invalid/licensed",
        "accept": {"min_size": 10}}])
    doc["product"].update(verify="probe")
    lock = build_lock(doc)
    inbox = tmp_path / "user-files"
    inbox.mkdir()
    (inbox / "Demo-1.0-win64.zip").write_bytes(data)
    step, binary = lock_install.acquire(lock, tmp_path / "prefix", sys.executable, {}, supplied=inbox)
    assert step.ok, step.detail
    assert binary == tmp_path / "prefix" / "bin" / PRODUCT_NAME and "supplied release: extracted 2 files" in step.detail
    (inbox / "Demo-2.0-win64.zip").write_bytes(data)
    with pytest.raises(lock_install.ManualInputNeeded, match="several files match"):
        lock_install.acquire(lock, tmp_path / "prefix2", sys.executable, {}, supplied=inbox)


def test_prove_can_take_the_supplied_directory(tmp_path):
    lock = build_lock(manual_doc())
    inbox = tmp_path / "user-files"
    inbox.mkdir()
    (inbox / "Demo0806.exe").write_bytes(PE)
    report = lock_install.prove(lock, tmp_path / "empty", sys.executable, {}, supplied=inbox)
    assert report["ok"] and report["observed"]["sha256"] == hashlib.sha256(PE).hexdigest()


# --------------------------------------------------------------------- verdict

def test_a_supplied_product_reads_as_user_supplied_and_installed(tmp_path):
    lock = build_lock(manual_doc())
    inbox = tmp_path / "user-files"
    inbox.mkdir()
    (inbox / "Demo0806.exe").write_bytes(PE)
    prefix = tmp_path / "binaries" / "Demo"
    step, binary = lock_install.acquire(lock, prefix, sys.executable, {}, supplied=inbox)
    lock_product = {"lock": lock.identity, "prefix": str(prefix), **step.evidence["product"],
                    "closure": [], "verify": "probe", "supplied": step.evidence["supplied"]}
    status = {"ok": True, "lock": lock.identity, "ki_content_digest": "d" * 64, "lock_product": lock_product,
              "steps": [{"name": "preflight", "ok": True, "detail": f"  OK    Demo binary: {binary}\n"}]}
    verdict = iv.evaluate(status, workspace=tmp_path, platform="windows", lock=lock)
    assert verdict.software == "user-supplied" and verdict.label == "Installed" and verdict.blocking is None
    assert "accepted by structure" in verdict.software_detail
    binary.write_bytes(PE + b"patched")
    changed = iv.evaluate(status, workspace=tmp_path, platform="windows", lock=lock)
    assert changed.software == "failed" and changed.blocking == "software-product"


# ------------------------------------------------------------- built-in route

def test_the_installer_pauses_for_the_user_and_continues_after_the_file_arrives(install_case, monkeypatch):
    c = install_case
    monkeypatch.setattr(iv, "host_platform", lambda: "windows")
    monkeypatch.setattr(install, "run_preflight",
                        lambda ki, python, cfg, **kw: install.Step("preflight", True, f"  OK    Demo binary: {c.root / 'binaries' / 'Demo' / 'Demo0806.exe'}\n"))
    doc = manual_doc()
    doc["python"] = {"requirements": []}
    lock = build_lock(doc)
    log = []
    gui.run_install(c.ki, c.man, c.root, log.append, c.library, lock=lock)
    status = json.loads((c.root / "status.json").read_text(encoding="utf-8"))
    assert not status["ok"] and status["primary_error"]["name"] == "manual-file"
    assert "Provide Demo0806.exe" in "".join(log) and "Waiting for the user" in "".join(log)
    request = setup_flow.request(c.root)
    assert request["status"] == "waiting" and request["kind"] == "download" and request["title"] == "Provide Demo0806.exe for Demo"
    assert request["url"] == "https://example.invalid/licensed/demo"
    assert not (c.root / "binaries" / "Demo" / "Demo0806.exe").exists()
    # The user uploads the file through the Setup page and says done.
    saved = setup_flow.save_upload(c.root, "Demo0806.exe", PE)
    setup_flow.resume(c.root, "placed the licensed executable")
    log.clear()
    gui.run_install(c.ki, c.man, c.root, log.append, c.library, lock=lock)
    status = json.loads((c.root / "status.json").read_text(encoding="utf-8"))
    assert status["ok"], status["primary_error"]
    assert status["lock_product"]["supplied"][0]["filename"] == "Demo0806.exe"
    assert status["verdict"]["software"] == "user-supplied" and status["verdict"]["label"] == "Installed"
    assert (c.root / "binaries" / "Demo" / "Demo0806.exe").read_bytes() == PE
    assert "is verified on this machine" in "".join(log)


def test_a_refused_upload_asks_again_with_the_reason(install_case, monkeypatch):
    c = install_case
    doc = manual_doc()
    doc["python"] = {"requirements": []}
    lock = build_lock(doc)
    setup_flow.save_upload(c.root, "Demo0806.exe", b"%PDF-1.4 manual" + b"\x00" * 600)
    log = []
    gui.run_install(c.ki, c.man, c.root, log.append, c.library, lock=lock)
    request = setup_flow.request(c.root)
    assert request["status"] == "waiting" and request["message"].startswith("The supplied file was refused")
    assert "not a Windows PE executable" in request["message"]
    assert not json.loads((c.root / "status.json").read_text(encoding="utf-8"))["ok"]


# ------------------------------------------------------------------ setup job

def test_the_lock_route_job_waits_for_the_user_without_any_agent(ready, monkeypatch):
    c = ready
    doc = manual_doc()
    lock = build_lock(doc)
    monkeypatch.setattr(gui.Handler, "_lock_for", lambda self, ki: lock)
    calls = []
    monkeypatch.setattr(gui.api, "run", lambda *a, **k: calls.append("api") or iter(["x"]))
    monkeypatch.setattr(gui.providers, "run", lambda *a, **k: calls.append("cli") or iter(["x"]))

    def run_install(ki, man, root, emit, repo_root, **kwargs):
        need = lock_install.ManualInputNeeded(kwargs["lock"].manual_artifacts[0], Path(root) / "user-files")
        setup_flow.request_user(root, lock_install.manual_request(need, root, kwargs["lock"]))
        emit("Waiting for the user: Provide Demo0806.exe for Demo.\n")

    monkeypatch.setattr(gui, "run_install", run_install)
    c.handler._stream_agent_setup({"model": "Demo"})
    assert calls == []
    job = setup_jobs.status(c.workroot, "Demo")
    assert job["state"] == "waiting_for_user", job
    request = setup_flow.request(c.root)
    assert request["kind"] == "download" and "Demo0806.exe" in request["title"]
    assert "Paused for the user" in "".join(c.output)


# ------------------------------------------------------------- agent authoring

def test_an_agent_may_author_a_manual_lock_for_gated_software(tmp_path):
    doc = manual_doc()
    doc["provenance"] = {"method": "the vendor page requires registration; the exact executable name is documented",
                         "source": "https://example.invalid/licensed/demo"}
    assert lock_author.lint(doc, model="Demo", platform=PLATFORM, architecture="x86_64") == []
    workspace = tmp_path / "work"
    workspace.mkdir()
    report = lock_author.prove(doc, workspace=workspace, model="Demo", platform=PLATFORM, architecture="x86_64",
                               python=sys.executable, env={}, provider="api:fixture")
    assert report["ok"] and report["manual"]
    found = lock_author.find(workspace, "Demo", PLATFORM, "x86_64")
    assert found is not None and found.status == "manual" and found.usable
    assert found.provenance["proved"]["method"].startswith("schema and lint only")
    bad = manual_doc()
    bad["status"] = "proven"
    assert any("status: manual" in p for p in lock_author.lint(bad, model="Demo", platform=PLATFORM, architecture="x86_64"))
