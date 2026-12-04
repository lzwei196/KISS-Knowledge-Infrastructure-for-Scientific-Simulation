"""RZWQM2 has a declared Windows contract instead of a generic inference.

Acquisition: ``kiss.windows.yaml`` declares a manual (needs-user) download from the
official USDA-ARS page with the expected product, and ``Manifest.stub_for`` no
longer turns a download page plus a descriptive version into a Git build/ref.
Runtime: preflight and execution name one declared runtime per platform (the
Windows executable, the Linux engine) and never rename one into the other.
Template: the Bengbu wheat scenario is user-supplied, not part of the release.
Harness: the Corn-Akron case prepares on a case-insensitive filesystem.

Fixtures only: no provider, download, RZWQM2 run or user workspace is touched.
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from kiss_cli import catalog, ki_platform_lint as lint
from kiss_cli.manifest import Manifest, git_ref, git_repository

ROOT = Path(__file__).resolve().parents[2]
KI = ROOT / "models" / "RZWQM2"
OFFICIAL_PAGE = "https://www.ars.usda.gov/research/software/download/?softwareid=412&modecode=30-12-30-25"
WINDOWS_RUNTIME = "KISSPATH_BINARIES/rzwqm2/RZWQMrelease.exe"
LINUX_RUNTIME = "KISSPATH_BINARIES/rzwqm2/main_ryzen_patched"
TEMPLATE = "KISSPATH_HOME/RZWQM2/RZWQM2/template_bengbu/bengbu_wheat"
TEMPLATE_FILES = ["IPNAMES.DAT", "rzwqm.dat", "rzinit.dat", "plgen.dat", "cntrl.dat", "WHDSSAT.RZX",
                  "WHCER040.CUL", "WHCER040.ECO", "WHCER040.SPE",
                  "DSSAT/WHCER040.CUL", "DSSAT/WHCER040.ECO", "DSSAT/WHCER040.SPE"]
REAL_PE = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "where.exe"


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def pretend_os(monkeypatch, module, name: str):
    """Make ``module`` see ``os.name == name`` without touching the real ``os`` (pathlib reads it)."""
    proxy = SimpleNamespace(name=name, access=os.access, path=os.path, X_OK=os.X_OK, environ=os.environ)
    monkeypatch.setattr(module, "os", proxy)


def rzwqm2():
    return catalog.Catalog(ROOT / "models").get("RZWQM2")


# ------------------------------------------------------------ 1. acquisition

def test_rzwqm2_dag_names_a_download_page_and_a_descriptive_version():
    meta = rzwqm2().meta
    assert meta["repo_url"] == OFFICIAL_PAGE
    assert not git_repository(meta["repo_url"])
    assert git_ref(meta["version"]) is None, meta["version"]


def test_inference_declares_manual_acquisition_for_a_download_page():
    stub = Manifest.stub_for(rzwqm2())
    assert stub.verified == "unverified" and not stub.trustworthy
    assert stub.acquire.strategy == "manual"
    assert stub.acquire.url == OFFICIAL_PAGE
    assert stub.acquire.repo is None and stub.acquire.ref is None, "no Git build/ref is fabricated"
    assert "web page, not a Git repository" in stub.notes


@pytest.mark.parametrize("meta, strategy, repo, ref", [
    ({"language": "c", "repo_url": "https://github.com/UW-Hydro/VIC", "version": "5.1.0"},
     "build", "https://github.com/UW-Hydro/VIC", "5.1.0"),
    ({"language": "fortran", "repo_url": "https://gitlab.com/group/model.git", "version": "v2.3"},
     "build", "https://gitlab.com/group/model.git", "v2.3"),
    ({"language": "fortran", "repo_url": "https://github.com/owner/model",
      "version": "Model (vendor release 4.2 lineage; Linux x86-64 binary)"},
     "build", "https://github.com/owner/model", None),
    ({"language": "python", "repo_url": OFFICIAL_PAGE, "version": "RZWQM2 (release 4.2 lineage)"},
     "pip", OFFICIAL_PAGE, None),
    ({"language": "fortran", "repo_url": None, "version": "1.0"}, "manual", None, None),
    ({"language": "fortran", "repo_url": "https://www.dndc.sr.unh.edu/", "version": "9.5"}, "manual", None, None),
])
def test_inference_only_pins_refs_for_git_repositories(meta, strategy, repo, ref):
    stub = Manifest.stub_for(SimpleNamespace(name="Demo", meta=meta))
    assert stub.acquire.strategy == strategy
    assert stub.acquire.repo == repo and stub.acquire.ref == ref
    if strategy == "manual":
        assert stub.acquire.url == meta["repo_url"]


@pytest.mark.parametrize("url, is_repo", [
    ("https://github.com/UW-Hydro/VIC", True),
    ("https://github.com/UW-Hydro/VIC.git", True),
    ("https://code.example.org/lab/model.git", True),
    ("https://git.example.org/lab/model", True),
    ("https://github.com/UW-Hydro", False),
    ("https://github.com/UW-Hydro/VIC/releases?tag=1", False),
    (OFFICIAL_PAGE, False),
    ("https://www.dndc.sr.unh.edu/", False),
    ("", False),
    (None, False),
])
def test_git_repository_tells_remotes_from_pages(url, is_repo):
    assert git_repository(url) is is_repo


@pytest.mark.parametrize("version, ref", [
    ("5.1.0", "5.1.0"), ("v2.3-rc1", "v2.3-rc1"), ("release/2024.1", "release/2024.1"),
    ("abc1234", "abc1234"), ("RZWQM2 (USDA-ARS release 4.2 lineage; Linux x86-64 binary main_ryzen)", None),
    ("1.0..2.0", None), ("main.lock", None), ("", None), (None, None),
])
def test_git_ref_rejects_prose(version, ref):
    assert git_ref(version) == ref


def test_declared_windows_manifest_is_a_manual_download_with_page_and_product(monkeypatch):
    path = KI / "kiss.windows.yaml"
    raw = path.read_bytes()
    assert raw.count(b"\n") == raw.count(b"\r\n"), "KI files are CRLF"
    man = Manifest.load(path)
    assert (man.model, man.verified, man.binary_type, man.install_dir) == ("RZWQM2", "manual", "PE32", "rzwqm2")
    assert man.acquire.strategy == "manual" and man.acquire.url == OFFICIAL_PAGE
    assert man.acquire.exe == "RZWQMrelease.exe" == man.acquire.archive_member == man.acquire.produces
    assert man.acquire.repo is None and man.acquire.ref is None
    assert not man.trustworthy
    assert "unverified" in man.notes and "not claimed" in man.notes, "archive name/size/hash are not claimed"
    assert "never rename" in man.agent_hint.lower() or "Never rename" in man.agent_hint
    assert "user-supplied" in man.agent_hint
    # On Windows the catalogue hands Setup this manifest, not the inferred stub.
    monkeypatch.setattr(catalog, "installation_platform", lambda: "windows")
    ki = rzwqm2()
    assert ki.manifest == path
    for other in ("linux", "macos"):
        monkeypatch.setattr(catalog, "installation_platform", lambda other=other: other)
        assert catalog.Catalog(ROOT / "models").get("RZWQM2").manifest is None, \
            "a Windows recipe never becomes the Linux/macOS recipe"


def test_windows_record_declares_without_claiming_a_pass():
    note = KI / "docs" / "install.windows.md"
    raw = note.read_bytes()
    assert raw.count(b"\n") == raw.count(b"\r\n")
    text = raw.decode("utf-8")
    assert "Latest recorded attempt: **needs-user**" in text
    assert "## Declared Windows contract" in text and OFFICIAL_PAGE in text and WINDOWS_RUNTIME in text
    assert lint.recorded_pass(KI, "windows") is None
    meta = rzwqm2().meta
    verdict = lint.verdict(KI, "windows", name="RZWQM2", meta=meta)
    assert verdict.route == "manual" and verdict.manifest.endswith("kiss.windows.yaml")
    assert verdict.status != "unsupported", [f.detail for f in verdict.blocking]
    assert verdict.recorded_pass is None


# ---------------------------------------------------------------- 2. runtime

def test_preflight_and_execution_declare_one_runtime_per_platform(monkeypatch):
    preflight = load(KI / "preflight_check.py", "rzwqm2_preflight")
    runner = load(KI / "tools" / "s8_execution" / "run_rzwqm2.py", "rzwqm2_run")
    reference = load(KI / "test_cases" / "corn_akron_irr1_1985" / "run_reference.py", "rzwqm2_reference")
    assert runner.DECLARED_RUNTIMES == {"nt": WINDOWS_RUNTIME, "posix": LINUX_RUNTIME}
    for name, expected in (("nt", WINDOWS_RUNTIME), ("posix", LINUX_RUNTIME)):
        pretend_os(monkeypatch, preflight, name)
        assert str(preflight.read_manifest_binary()).replace("\\", "/") == expected
    assert runner.BINARY_PATH == runner.DECLARED_RUNTIMES["nt" if os.name == "nt" else "posix"]
    assert reference._DEF == runner.BINARY_PATH
    assert "KISSPATH_HOME/RZWQM2/RZWQM2/linux" not in (KI / "tools" / "s8_execution" / "run_rzwqm2.py").read_text(encoding="utf-8")


def test_preflight_loader_check_is_pe_on_windows_and_ldd_on_linux(tmp_path, monkeypatch):
    preflight = load(KI / "preflight_check.py", "rzwqm2_preflight_loader")
    binary = tmp_path / "engine"
    binary.write_bytes(b"MZ" + b"\x00" * 64)
    elf = tmp_path / "main_ryzen_patched"
    elf.write_bytes(b"\x7fELF" + b"\x00" * 64)
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="libc.so.6 => /lib/x86_64-linux-gnu/libc.so.6\n", stderr="")

    monkeypatch.setattr(preflight.subprocess, "run", fake_run)
    preflight.CHECKS.clear()
    pretend_os(monkeypatch, preflight, "nt")
    assert preflight.check_elf_dependencies(binary) is True
    assert calls == [], "no ldd on Windows"
    assert preflight.CHECKS[-1]["subject"].startswith("pe:") and preflight.CHECKS[-1]["status"] == "pass"
    pretend_os(monkeypatch, preflight, "posix")
    assert preflight.check_elf_dependencies(elf) is True
    assert calls and calls[0][0] == "ldd"
    assert preflight.CHECKS[-1]["subject"].startswith("ldd:")
    # The declared runtime is bound to its platform: a renamed engine is refused by its header, before ldd.
    calls.clear()
    assert preflight.check_elf_dependencies(binary) is False, "a PE renamed to the Linux path is not a Linux engine"
    assert calls == [] and preflight.CHECKS[-1]["subject"].startswith("elf:") and preflight.CHECKS[-1]["status"] == "fail"
    assert "RZWQMrelease.exe" in preflight.CHECKS[-1]["fix"]
    pretend_os(monkeypatch, preflight, "nt")
    assert preflight.check_elf_dependencies(elf) is False, "an ELF renamed to the Windows path is not a Windows engine"
    assert preflight.CHECKS[-1]["subject"].startswith("pe:") and preflight.CHECKS[-1]["status"] == "fail"
    assert "main_ryzen_patched" in preflight.CHECKS[-1]["fix"]
    assert calls == []


def preflight_fixture(tmp_path, with_engine=True):
    """A workspace laid out the way the KI's role tokens resolve (relative to the cwd)."""
    work = tmp_path / "work"
    (work / "KISSPATH_BINARIES" / "rzwqm2").mkdir(parents=True)
    if with_engine:
        shutil.copyfile(REAL_PE, work / "KISSPATH_BINARIES" / "rzwqm2" / "RZWQMrelease.exe")
    template = work / Path(TEMPLATE)
    (template / "DSSAT").mkdir(parents=True)
    for rel in TEMPLATE_FILES:
        (template / rel).write_text("fixture\n", encoding="ascii")
    return work


def run_preflight(work):
    proc = subprocess.run([sys.executable, "-I", str(KI / "preflight_check.py")], cwd=work,
                          capture_output=True, text=True, timeout=180)
    line = [l for l in proc.stdout.splitlines() if l.startswith("PREFLIGHT_REPORT=")][-1]
    return proc, json.loads(line[len("PREFLIGHT_REPORT="):])["checks"]


@pytest.mark.skipif(os.name != "nt" or not REAL_PE.is_file(), reason="Windows host with a real PE to stand in for the engine")
def test_preflight_on_windows_verifies_the_windows_executable_not_a_linux_engine(tmp_path):
    proc, checks = run_preflight(preflight_fixture(tmp_path))
    binaries = [c for c in checks if c["kind"] in {"binary", "run"} and "RZWQMrelease.exe" in c["subject"]]
    assert binaries and all(c["status"] == "pass" for c in binaries), checks
    assert any(c["subject"].startswith("pe:") for c in checks)
    assert not any("ldd:" in c["subject"] or "main_ryzen" in c["subject"] for c in checks), checks
    template = [c for c in checks if "template_bengbu" in c["subject"]]
    assert template and all(c["status"] == "pass" for c in template)
    assert not any("main_ryzen_patched" in c["subject"] for c in template), "the Linux binary is not a template file on Windows"
    assert "user-supplied scenario template (not part of the official RZWQM2 release)" in proc.stdout
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]


@pytest.mark.skipif(os.name != "nt", reason="Windows branch of the preflight")
def test_preflight_on_windows_asks_for_the_windows_executable_when_missing(tmp_path):
    proc, checks = run_preflight(preflight_fixture(tmp_path, with_engine=False))
    failed = [c for c in checks if c["status"] == "fail" and c["critical"]]
    assert proc.returncode == 1 and failed
    assert any("RZWQMrelease.exe" in c["subject"] and c["kind"] == "binary" for c in failed), failed
    assert not any("main_ryzen" in c["subject"] or "main_ryzen" in c["fix"] for c in failed), \
        "a missing Windows engine is never reported as a missing Linux engine"


@pytest.mark.skipif(os.name != "nt", reason="Windows branch of the preflight")
def test_preflight_names_the_user_supplied_template_when_it_is_missing(tmp_path):
    work = preflight_fixture(tmp_path)
    shutil.rmtree(work / "KISSPATH_HOME")
    proc, checks = run_preflight(work)
    template = [c for c in checks if "template_bengbu" in c["subject"] and c["status"] == "fail"]
    assert proc.returncode == 1 and template
    assert all("does not ship this template" in c["fix"] and "fabricated" in c["fix"] for c in template), template
    assert "user-supplied scenario template (not part of the official RZWQM2 release)" in proc.stdout


def test_platform_lint_keeps_rzwqm2_supported_on_every_platform():
    meta = rzwqm2().meta
    for platform in ("windows", "linux", "macos"):
        verdict = lint.verdict(KI, platform, name="RZWQM2", meta=meta)
        assert verdict.status != "unsupported", (platform, [f.detail for f in verdict.blocking])


# --------------------------------------------------------------- 3. template

@pytest.mark.parametrize("relative", ["SKILL.md", "workflow/workflow.md", "kiss.windows.yaml", "docs/install.windows.md",
                                      "preflight_check.py", "tools/s7_scenario_assembly/initialize_scenario.py",
                                      "tools/s10_mass_generation/mass_project_generator.py"])
def test_guidance_says_the_bengbu_template_is_user_supplied(relative):
    text = (KI / relative).read_text(encoding="utf-8")
    assert "template_bengbu" in text
    assert "user-supplied" in text.lower(), relative
    assert re.search(r"not (part of|in) the official", text, re.IGNORECASE), relative
    assert not re.search(r"release (ships|supplies|provides|contains) (the|a) (canonical |Bengbu )?(wheat )?template", text, re.IGNORECASE)


def test_no_guidance_binds_the_engine_to_the_template_or_renames_it():
    for relative in ("SKILL.md", "workflow/workflow.md"):
        text = (KI / relative).read_text(encoding="utf-8")
        assert "must be in the scenario directory" not in text
        assert "Never rename one engine into the other" in text, relative
    assert "Pre-patched Linux binary (`main_ryzen_patched`) with correct ELF interpreter" not in (KI / "SKILL.md").read_text(encoding="utf-8")


# ---------------------------------------------------------------- 4. harness

def test_corn_akron_preparation_survives_a_case_insensitive_filesystem(tmp_path):
    reference = load(KI / "test_cases" / "corn_akron_irr1_1985" / "run_reference.py", "rzwqm2_reference_prepare")
    run = tmp_path / "run"
    run.mkdir()
    reference.prepare(run)  # raised SameFileError on Windows before the fix
    scenario = run / reference.SCEN
    assert (scenario / "IPNAMES.DAT").is_file()
    if os.name != "nt":
        assert not (scenario / "ipnames.dat").exists(), "the lower-case copy is replaced, not duplicated"
    ipnames = (scenario / "IPNAMES.DAT").read_text(encoding="latin-1")
    assert "C:\\RZWQM2" not in ipnames and "./" in ipnames
    for name in ("MZCER040.CUL", "EXPDATA.DAT", "EXPDSSAT.MZA", "MZDSSAT.RZX"):
        assert (scenario / name).is_file(), name
    assert (run / "Analysis").is_dir() and (run / "Meteorology" / "akron.met").is_file()
    # The original lower-case files are untouched: same bytes as the checked-in inputs.
    inputs = KI / "test_cases" / "corn_akron_irr1_1985" / "inputs" / reference.SCEN
    for name in ("mzcer040.cul", "expdata.dat", "expdssat.MZA"):
        assert (scenario / name).read_bytes() == (inputs / name).read_bytes()


def test_alias_copies_only_when_the_names_are_different_files(tmp_path):
    reference = load(KI / "test_cases" / "corn_akron_irr1_1985" / "run_reference.py", "rzwqm2_reference_alias")
    src = tmp_path / "expdata.dat"
    src.write_bytes(b"data")
    assert reference._alias(src, src) is False, "the same file is never copied onto itself"
    assert reference._alias(src, tmp_path / "OTHER.DAT") is True
    assert (tmp_path / "OTHER.DAT").read_bytes() == b"data"
    if os.name == "nt":
        assert reference._alias(src, tmp_path / "EXPDATA.DAT") is False
    else:
        assert reference._alias(src, tmp_path / "EXPDATA.DAT") is True
        assert (tmp_path / "EXPDATA.DAT").read_bytes() == b"data"


def test_edited_ki_files_keep_their_crlf_line_endings():
    for relative in ("preflight_check.py", "tools/s8_execution/run_rzwqm2.py", "test_cases/corn_akron_irr1_1985/run_reference.py",
                     "test_cases/corn_akron_irr1_1985/README.md", "SKILL.md", "workflow/workflow.md", "kiss.windows.yaml",
                     "docs/install.windows.md", "docs/s8_execution_skill.md", "tools/s7_scenario_assembly/initialize_scenario.py",
                     "tools/s10_mass_generation/mass_project_generator.py"):
        raw = (KI / relative).read_bytes()
        assert raw.count(b"\n") == raw.count(b"\r\n") > 0, relative
    raw = (ROOT / "kiss" / "kiss_cli" / "manifest.py").read_bytes()
    assert raw.count(b"\n") == raw.count(b"\r\n") > 0
