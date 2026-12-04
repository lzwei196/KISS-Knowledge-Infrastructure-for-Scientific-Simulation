"""The host decides software, contract and science itself; a preflight PASS is never "installed"."""
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from kiss_cli import install, install_verdict as iv, ki_verification

ELF = b"\x7fELF" + b"\x02\x01\x01" + b"\x00" * 60
PE = b"MZ" + b"\x90" * 70


def write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def status_with(detail: str, *, ok=True, evidence=None, **extra) -> dict:
    return {"ok": ok, "ki_content_digest": "d" * 64, **extra,
            "steps": [{"name": "preflight", "ok": ok, "detail": detail, "evidence": evidence or {}}]}


# ------------------------------------------------------------------ file kinds

def test_file_kind_reads_magic_bytes_before_names(tmp_path):
    assert iv.file_kind(write(tmp_path / "a.exe", ELF)) == "elf"
    assert iv.file_kind(write(tmp_path / "b", PE)) == "pe"
    assert iv.file_kind(write(tmp_path / "c.exe", b"%PDF-1.4 ...")) == "pdf"
    assert iv.file_kind(write(tmp_path / "d.exe", b"echo fake version 1.0\n")) == "text"
    assert iv.file_kind(write(tmp_path / "e.exe", b"")) == "empty"
    assert iv.file_kind(write(tmp_path / "f.exe", b"version https://git-lfs.github.com/spec/v1\noid sha256:ab\nsize 9\n")) == "lfs-pointer"
    assert iv.file_kind(write(tmp_path / "g.py", b"print(1)\n")) == "script"
    assert iv.file_kind(write(tmp_path / "h", b"#!/bin/sh\necho 1\n")) == "script"
    assert iv.file_kind(write(tmp_path / "python3.exe", PE)) == "python-interpreter"
    assert iv.file_kind(write(tmp_path / "python", ELF)) == "python-interpreter"
    assert iv.file_kind(write(tmp_path / "i.zip", b"PK\x03\x04rest")) == "archive"
    assert iv.file_kind(tmp_path / "missing.exe") == "missing"
    assert iv.file_kind(tmp_path) == "directory"
    assert "Linux ELF" in iv.describe_kind("elf", "windows") and "PDF" in iv.describe_kind("pdf", "windows")


# ------------------------------------------------------------- preflight output

def test_structured_report_wins_over_ok_lines():
    text = ("  OK    Something binary: C:\\x\\fake.exe\n"
            'PREFLIGHT_REPORT={"checks": [{"critical": true, "fix": "", "kind": "binary", "status": "pass", '
            '"subject": "C:\\\\x\\\\real.exe"}, {"kind": "import", "status": "pass", "subject": "numpy"}, '
            '{"kind": "data", "status": "fail", "subject": "C:\\\\x\\\\missing.dat"}]}\n')
    subjects = iv.preflight_subjects(text)
    assert [s["subject"] for s in subjects] == ["C:\\x\\real.exe", "numpy", "C:\\x\\missing.dat"]
    assert all(s["source"] == "report" for s in subjects)


def test_ok_lines_are_read_only_when_no_report_exists():
    text = ("[OK] APEX1501 binary found at C:\\w\\apex\\binaries\\APEX\\source\\repo\\Apex 1501 - Linux\\apex1501\n"
            "[OK] APEX1501 binary is executable\n"
            "[OK] Example dataset found in C:\\w\\apex\\ki\\examples\n"
            "[OK] All required control files present (28 files)\n"
            "  OK    CE-QUAL-W2 binary: C:/w/ce_qual_w2\\ki\\docs\\reference\\W2_Manual_v45_Part1.pdf\n"
            "  OK    import: C:\\w\\venv\\Scripts\\python.exe:numpy\n"
            "  OK    Tool inventory: C:\\w\\aquacrop\\ki/tools (20 manifest tools)\n"
            "  OK    diagnostics/triplets.yaml present\n"
            "  FAIL  binary: C:\\w\\other.exe\n")
    subjects = iv.preflight_subjects(text)
    kinds = {s["subject"]: s["kind"] for s in subjects}
    assert kinds["C:\\w\\apex\\binaries\\APEX\\source\\repo\\Apex 1501 - Linux\\apex1501"] == "binary"
    assert kinds["C:\\w\\apex\\ki\\examples"] == "data"
    assert kinds["C:/w/ce_qual_w2\\ki\\docs\\reference\\W2_Manual_v45_Part1.pdf"] == "binary"
    assert kinds["C:\\w\\venv\\Scripts\\python.exe:numpy"] == "import"
    assert kinds["C:\\w\\aquacrop\\ki/tools"] == "data"
    assert "C:\\w\\other.exe" not in kinds and all(s["status"] == "pass" for s in subjects)


def test_preflight_text_prefers_the_retained_full_output(tmp_path):
    output = tmp_path / "output.txt"
    output.write_text("full output\nPREFLIGHT_REPORT={\"checks\": []}\n", encoding="utf-8")
    step = {"detail": "truncated", "evidence": {"output_path": str(output)}}
    assert iv.preflight_text(step).startswith("full output")
    assert iv.preflight_text({"detail": "truncated", "evidence": {"output_path": str(tmp_path / "gone")}}) == "truncated"


# ----------------------------------------------------------------- the verdict

def test_an_elf_accepted_on_windows_is_a_false_pass(tmp_path):
    binary = write(tmp_path / "binaries" / "Apex 1501 - Linux" / "apex1501", ELF)
    status = status_with(f"[OK] APEX1501 binary found at {binary}\n[OK] APEX1501 binary is executable\n")
    verdict = iv.evaluate(status, workspace=tmp_path, platform="windows")
    assert verdict.software == "stub" and verdict.contract == "passed" and verdict.science == "untested"
    assert verdict.blocking == "software-stub" and "Linux ELF" in verdict.blocking_detail
    assert verdict.label == "Not installed · false preflight pass" and not verdict.installed
    assert verdict.as_dict()["rows"][0]["file_kind"] == "elf"


def test_a_pdf_text_stub_or_empty_file_is_never_a_program(tmp_path):
    for name, data in (("manual.pdf", b"%PDF-1.5"), ("model.exe", b"echo 1.0"), ("model.exe", b"")):
        path = write(tmp_path / "x" / name, data)
        verdict = iv.evaluate(status_with(f"  OK    Model binary: {path}\n"), workspace=tmp_path, platform="windows")
        assert verdict.software == "stub", (name, verdict.software_detail)
        assert verdict.blocking == "software-stub"


def test_a_native_program_without_a_lock_is_probe_only(tmp_path):
    binary = write(tmp_path / "bin" / "model.exe", PE)
    verdict = iv.evaluate(status_with(f"  OK    Model binary: {binary}\n"), workspace=tmp_path, platform="windows")
    assert verdict.software == "probe-only" and verdict.blocking is None
    assert verdict.label == "Preflight passed · software unverified" and not verdict.installed
    linux = iv.evaluate(status_with(f"  OK    Model binary: {binary}\n"), workspace=tmp_path, platform="linux")
    assert linux.software == "stub" and "Windows PE" in linux.blocking_detail


def test_python_interpreter_and_scripts_alone_are_interpreter_only(tmp_path):
    python = write(tmp_path / "venv" / "python3.exe", PE)
    script = write(tmp_path / "models" / "run_and_score.py", b"print('x')\n")
    detail = ('PREFLIGHT_REPORT={"checks": [' + json.dumps(
        {"kind": "binary", "status": "pass", "subject": str(python)}) + "," + json.dumps(
        {"kind": "binary", "status": "pass", "subject": str(script)}) + "," + json.dumps(
        {"kind": "import", "status": "pass", "subject": "aquacrop"}) + "]}\n")
    verdict = iv.evaluate(status_with(detail), workspace=tmp_path, platform="windows")
    assert verdict.software == "interpreter-only" and verdict.blocking is None
    assert verdict.label == "Preflight passed · Python imports only"


def test_a_preflight_that_creates_and_then_accepts_a_path_fails_the_contract(tmp_path):
    live = tmp_path / "ki"
    write(live / "SKILL.md", b"# ki\n")
    scratch = tmp_path / ".geoforge" / "preflight" / "abc" / "ki"
    write(scratch / "bin" / "model.exe", PE)
    evidence = {"execution_root": str(scratch), "created_paths": ["bin/model.exe"]}
    verdict = iv.evaluate(status_with(f"  OK    Model binary: {scratch / 'bin' / 'model.exe'}\n", evidence=evidence),
                          workspace=tmp_path, platform="windows")
    assert verdict.contract == "failed" and verdict.blocking == "contract-created-path"
    assert "bin/model.exe" in verdict.blocking_detail
    assert verdict.label == "Not installed · preflight created its own evidence"


def test_a_ki_path_the_ki_does_not_ship_fails_the_contract(tmp_path):
    live = tmp_path / "ki"
    write(live / "SKILL.md", b"# ki\n")
    scratch = tmp_path / ".geoforge" / "preflight" / "abc" / "ki"
    write(scratch / "SKILL.md", b"# ki\n")
    evidence = {"execution_root": str(scratch), "created_paths": []}
    shipped = iv.evaluate(status_with(f"  OK    Required KI file: {scratch / 'SKILL.md'}\n", evidence=evidence),
                          workspace=tmp_path, platform="windows")
    assert shipped.contract == "passed" and shipped.rows[0]["shipped"]
    ghost = iv.evaluate(status_with(f"  OK    Required KI file: {scratch / 'tools' / 'ghost.py'}\n", evidence=evidence),
                        workspace=tmp_path, platform="windows")
    assert ghost.contract == "failed" and ghost.blocking == "contract-unshipped-path"


def test_failed_or_missing_verification_is_not_installed(tmp_path):
    failed = iv.evaluate(status_with("FAIL binary missing", ok=False), workspace=tmp_path, platform="windows")
    assert (failed.software, failed.contract, failed.science) == ("failed", "failed", "untested")
    assert failed.label == "Verification failed" and failed.blocking is None
    empty = iv.evaluate({"ok": False, "steps": []}, workspace=tmp_path, platform="windows")
    assert (empty.software, empty.contract) == ("not-installed", "untested") and empty.label == "Setup needed"
    unsupported = iv.evaluate({"ok": False, "steps": []}, workspace=tmp_path, platform="windows",
                              platform_support=SimpleNamespace(supported=False, platform="windows", ki="Demo",
                                                               status="unsupported", route="stub", manifest=None,
                                                               findings=[], blocking=[], recorded_pass=None))
    assert unsupported.contract == "unsupported"


# --------------------------------------------------------------- lock products

def lock_like(identity="Demo windows-x86_64 lock (proven, 2026-11-17)", sha256=None, proven=True):
    return SimpleNamespace(identity=identity, proven=proven,
                           product=SimpleNamespace(sha256=sha256, runtime_closure=[], verify="bytes"))


def test_a_lock_product_is_rehashed_now_and_counts_as_verified_native(tmp_path):
    prefix = tmp_path / "binaries" / "Demo"
    product = write(prefix / "bin" / "demo.exe", PE)
    digest, size = iv.sha256_of(product)
    status = status_with(f"  OK    Demo binary: {product}\n", lock="Demo windows-x86_64 lock (proven, 2026-11-17)",
                         lock_product={"lock": "Demo windows-x86_64 lock (proven, 2026-11-17)", "prefix": str(prefix),
                                       "path": "bin/demo.exe", "sha256": digest, "size": size,
                                       "closure": ["bin/libdemo.dll"], "verify": "bytes"})
    missing = iv.evaluate(status, workspace=tmp_path, platform="windows", lock=lock_like(sha256=digest))
    assert missing.software == "failed" and "closure missing" in missing.blocking_detail
    write(prefix / "bin" / "libdemo.dll", PE)
    verdict = iv.evaluate(status, workspace=tmp_path, platform="windows", lock=lock_like(sha256=digest))
    assert verdict.software == "verified-native" and verdict.contract == "passed"
    assert verdict.label == "Installed" and verdict.blocking is None
    assert not verdict.installed, "science is still untested"
    product.write_bytes(PE + b"patched")
    changed = iv.evaluate(status, workspace=tmp_path, platform="windows", lock=lock_like(sha256=digest))
    assert changed.software == "failed" and changed.blocking == "software-product"
    assert changed.label == "Not installed · product changed"
    product.write_bytes(PE)
    other = iv.evaluate(status, workspace=tmp_path, platform="windows", lock=lock_like(sha256="f" * 64))
    assert other.software == "failed" and "different product bytes" in other.blocking_detail
    unproven = iv.evaluate(status, workspace=tmp_path, platform="windows", lock=lock_like(sha256=digest, proven=False))
    assert unproven.software == "failed" and "no longer proven" in unproven.blocking_detail


def test_a_probe_verified_build_lock_is_lock_built_not_verified_native(tmp_path):
    prefix = tmp_path / "binaries" / "Demo"
    product = write(prefix / "bin" / "demo.exe", PE)
    status = status_with(f"  OK    Demo binary: {product}\n", lock="Demo lock",
                         lock_product={"lock": "Demo lock", "prefix": str(prefix), "path": "bin/demo.exe",
                                       "sha256": iv.sha256_of(product)[0], "size": iv.sha256_of(product)[1],
                                       "closure": [], "verify": "probe"})
    verdict = iv.evaluate(status, workspace=tmp_path, platform="windows")
    assert verdict.software == "lock-built" and verdict.label == "Installed"
    assert "not pinned" in verdict.software_detail
    product.write_bytes(b"%PDF")
    stub = iv.evaluate(status, workspace=tmp_path, platform="windows")
    assert stub.software == "failed" and stub.blocking == "software-product"


def test_lock_product_evidence_falls_back_to_the_acquire_step(tmp_path):
    prefix = tmp_path / "p"
    product = write(prefix / "demo.exe", PE)
    digest, size = iv.sha256_of(product)
    status = {"ok": True, "lock": "L", "steps": [
        {"name": "acquire[lock]", "ok": True, "detail": "", "evidence": {"lock": "L", "prefix": str(prefix),
                                                                       "product": {"path": "demo.exe", "sha256": digest, "size": size},
                                                                       "closure": []}},
        {"name": "preflight", "ok": True, "detail": "ok", "evidence": {}}]}
    assert iv.lock_product_evidence(status)["sha256"] == digest
    assert iv.evaluate(status, workspace=tmp_path, platform="windows").software == "verified-native"


# -------------------------------------------------------------------- science

def test_science_needs_a_host_signed_record_for_the_current_ki_and_product(tmp_path):
    workspace = tmp_path / "work"
    ki = workspace / "ki"
    write(ki / "SKILL.md", b"# demo\n")
    digest = ki_verification.content_digest(ki)
    assert iv.science(workspace, ki_digest=digest, product_sha256=None) == ("untested", "no acceptance run recorded")
    record = iv.record_acceptance(workspace, model="Demo", ki_root=ki, reference_case="bengbu-wheat",
                                  metrics={"nse": 0.91}, ok=True, product_sha256="a" * 64, summary="NSE 0.91 within 0.02")
    assert record["signature"] and (workspace / iv.ACCEPTANCE_FILE).is_file()
    assert iv.science(workspace, ki_digest=digest, product_sha256="a" * 64) == ("reproduced", "NSE 0.91 within 0.02")
    assert iv.science(workspace, ki_digest=digest, product_sha256="b" * 64)[0] == "untested"
    assert iv.science(workspace, ki_digest="e" * 64, product_sha256="a" * 64)[0] == "untested"
    failed = iv.record_acceptance(workspace, model="Demo", ki_root=ki, reference_case="bengbu-wheat",
                                  metrics={"nse": 0.2}, ok=False, product_sha256="a" * 64)
    assert iv.science(workspace, ki_digest=digest, product_sha256="a" * 64)[0] == "not-reproduced"
    forged = dict(failed)
    forged["ok"] = True
    (workspace / iv.ACCEPTANCE_FILE).write_text(json.dumps(forged), encoding="utf-8")
    state, detail = iv.science(workspace, ki_digest=digest, product_sha256="a" * 64)
    assert state == "untested" and "not authenticated" in detail


def test_evaluate_reports_reproduced_science_only_with_verified_software(tmp_path):
    workspace = tmp_path / "work"
    ki = workspace / "ki"
    write(ki / "SKILL.md", b"# demo\n")
    prefix = workspace / "binaries" / "Demo"
    product = write(prefix / "demo.exe", PE)
    digest, size = iv.sha256_of(product)
    iv.record_acceptance(workspace, model="Demo", ki_root=ki, reference_case="ref", metrics={}, ok=True,
                         product_sha256=digest)
    status = status_with(f"  OK    Demo binary: {product}\n", lock="L",
                         lock_product={"lock": "L", "prefix": str(prefix), "path": "demo.exe", "sha256": digest,
                                       "size": size, "closure": [], "verify": "bytes"})
    status["ki_content_digest"] = ki_verification.content_digest(ki)
    verdict = iv.evaluate(status, workspace=workspace, platform="windows")
    assert (verdict.software, verdict.contract, verdict.science) == ("verified-native", "passed", "reproduced")
    assert verdict.installed and verdict.summary() == "software verified-native · contract passed · science reproduced"


# --------------------------------------------------------- project gate helper

def test_false_pass_helper_names_the_stub_for_the_project_gate(tmp_path):
    stub = write(tmp_path / "bin" / "model.exe", b"not a program")
    step = install.Step("preflight", True, f"  OK    Model binary: {stub}\n")
    assert "text file" in iv.false_pass(step, workspace=tmp_path, live_root=tmp_path / "ki", platform="windows")
    real = write(tmp_path / "bin" / "real.exe", PE)
    assert iv.false_pass(install.Step("preflight", True, f"  OK    Model binary: {real}\n"),
                         workspace=tmp_path, live_root=tmp_path / "ki", platform="windows") is None
    assert iv.false_pass(install.Step("preflight", False, "failed"), workspace=tmp_path, live_root=None) is None


# -------------------------------------------------------------------- the CLI

def test_report_reads_every_workspace_without_writing(tmp_path, capsys):
    workroot = tmp_path / "kiss"
    elf = write(workroot / "apex" / "binaries" / "apex1501", ELF)
    (workroot / "apex" / "status.json").write_text(json.dumps(
        {"model": "APEX", "ok": True, "steps": [{"name": "preflight", "ok": True,
                                                 "detail": f"[OK] APEX1501 binary found at {elf}\n"}]}), encoding="utf-8")
    (workroot / "broken").mkdir()
    (workroot / "broken" / "status.json").write_text("{", encoding="utf-8")
    before = {p: p.stat().st_mtime_ns for p in workroot.rglob("*") if p.is_file()}
    rows = iv.report(workroot, platform="windows")
    assert [r.get("model", r["workspace"]) for r in rows] == ["APEX", "broken"]
    assert rows[0]["software"] == "stub" and rows[0]["saved_ok"] and "error" in rows[1]
    assert iv.main(["--workroot", str(workroot), "--platform", "windows"]) == 0
    out = capsys.readouterr().out
    assert "APEX" in out and "software-stub" in out and "unreadable status" in out
    assert {p: p.stat().st_mtime_ns for p in workroot.rglob("*") if p.is_file()} == before
