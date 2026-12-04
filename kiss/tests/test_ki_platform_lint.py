"""A KI contract written for Linux is reported as unsupported, not repaired by an agent."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from kiss_cli import ki_platform_lint as lint


def ki(tmp_path, name="Demo", preflight="", manifests=None, meta=None):
    root = tmp_path / name
    root.mkdir(parents=True, exist_ok=True)
    (root / "SKILL.md").write_text("# fixture\n", encoding="utf-8")
    if preflight is not None:
        (root / "preflight_check.py").write_text(preflight, encoding="utf-8")
    for rel, doc in (manifests or {}).items():
        (root / rel).write_text(yaml.safe_dump(doc), encoding="utf-8")
    return SimpleNamespace(root=root, name=name, meta=meta or {})


CLEAN = '''
from pathlib import Path
PYTHON = Path("KISSPATH_PYTHON_ENV/bin/python")
BINARY = Path("KISSPATH_BINARIES/demo/bin/demo.exe")
print("PREFLIGHT_REPORT={}")
'''

LINUX = '''
import subprocess
from pathlib import Path
PYTHON = Path("KISSPATH_PYTHON_ENV/bin/python")
BINARY = Path("KISSPATH_BINARIES/demo/bin/demo")
LIB = Path("KISSPATH_BINARIES/demo/lib/libdemo.so")
result = subprocess.run(["ldd", str(BINARY)], capture_output=True, text=True)
'''

GUARDED = '''
import subprocess, sys
from pathlib import Path
BINARY = Path("KISSPATH_BINARIES/demo/bin/demo.exe")
if sys.platform != "win32":
    result = subprocess.run(["ldd", str(BINARY)], capture_output=True, text=True)
'''


def test_clean_contract_with_windows_recipe_is_declared(tmp_path):
    k = ki(tmp_path, preflight=CLEAN, manifests={"kiss.windows.yaml": {
        "model": "Demo", "verified": "observed", "binary_type": "PE32",
        "acquire": {"strategy": "download", "url": "https://example.invalid/demo.zip"}}})
    v = lint.verdict(k.root, "windows", meta=k.meta)
    assert v.status == "declared" and v.route == "recipe" and v.manifest == "kiss.windows.yaml"
    assert v.blocking == [] and v.supported


def test_linux_contract_is_unsupported_on_windows_and_macos_but_fine_on_linux(tmp_path):
    k = ki(tmp_path, preflight=LINUX, meta={"repo_url": "https://example.invalid/demo.git"})
    windows = lint.verdict(k.root, "windows", meta=k.meta)
    assert windows.status == "unsupported" and windows.route == "stub"
    codes = {f.code for f in windows.blocking}
    assert codes == {"linux-linker-probe", "posix-shared-library"}
    assert all(f.line for f in windows.blocking)
    # The extensionless binary is only a warning: compatibility links may supply it.
    assert "extensionless-executable" in {f.code for f in windows.findings if f.severity == lint.WARN}
    macos = lint.verdict(k.root, "macos", meta=k.meta)
    assert {f.code for f in macos.blocking} == {"linux-linker-probe"}
    linux = lint.verdict(k.root, "linux", meta=k.meta)
    assert linux.status == "undeclared" and linux.blocking == []


def test_platform_guard_downgrades_to_warning(tmp_path):
    k = ki(tmp_path, preflight=GUARDED)
    v = lint.verdict(k.root, "windows")
    assert v.blocking == []
    warned = [f for f in v.findings if f.code == "linux-linker-probe"]
    assert warned and warned[0].severity == lint.WARN and "guarded" in warned[0].detail
    assert v.status == "undeclared" and v.route == "none"


def test_mapped_interpreter_token_is_fine_but_hand_assembled_posix_path_blocks(tmp_path):
    k = ki(tmp_path, preflight='PY = "KISSPATH_PYTHON_ENV/bin/python"\nOTHER = ROOT / "python_env/bin/python"\n')
    v = lint.verdict(k.root, "windows")
    assert [f.code for f in v.blocking] == ["posix-interpreter-path"]
    assert v.blocking[0].line == 2


@pytest.mark.parametrize("text,code", [
    ('LD = "/lib/x86_64-linux-gnu/libstdc++.so.6"', "posix-shared-library"),
    ('SITE = "KISSPATH_PYTHON_ENV/lib/python3.12/site-packages"', "posix-site-packages"),
    ('head = f.read(4) == b"\\x7fELF"', "elf-expectation"),
    ('launcher = shutil.which("wine")', "wine-required"),
    ('cpu = open("/proc/cpuinfo").read()', "proc-filesystem"),
])
def test_each_windows_blocking_rule(tmp_path, text, code):
    k = ki(tmp_path, preflight=text + "\n")
    assert [f.code for f in lint.verdict(k.root, "windows").blocking] == [code]


def test_not_shipped_and_author_home_only_warn_on_every_platform(tmp_path):
    """Portability is doctor's gate; the host remaps known _work layouts."""
    k = ki(tmp_path, preflight='T = Path("KISSPATH_HOME/x")\nN = Path("KISSPATH_INTERNAL_NOT_SHIPPED/y")\n')
    for platform in lint.PLATFORMS:
        v = lint.verdict(k.root, platform)
        assert v.blocking == [] and v.supported
        assert {f.code for f in v.findings if f.severity == lint.WARN} >= {"author-home-path", "not-shipped-path"}


def test_comments_and_sort_calls_do_not_trigger(tmp_path):
    k = ki(tmp_path, preflight='# ldd is not used here\nnames.sort()\nx = obj.solve()\n')
    assert lint.verdict(k.root, "windows").blocking == []


def test_manifest_binary_type_and_linux_archive_block_windows(tmp_path):
    k = ki(tmp_path, preflight=CLEAN, manifests={"kiss.yaml": {
        "model": "Demo", "verified": "unverified", "binary_type": "ELF",
        "acquire": {"strategy": "download", "url": "https://example.invalid/mf6_linux.zip"},
        "notes": "OBSERVED on Linux"}})
    v = lint.verdict(k.root, "windows")
    assert {f.code for f in v.blocking} == {"manifest-binary-type", "manifest-linux-archive"}
    assert "verified-notes-disagree" in {f.code for f in v.findings if f.severity == lint.INFO}
    assert lint.verdict(k.root, "linux").blocking == []


def test_platform_manifest_precedence_and_legacy_fallback(tmp_path):
    k = ki(tmp_path, preflight=CLEAN, manifests={
        "kiss.windows.x86_64.yaml": {"model": "Demo", "binary_type": "PE32", "acquire": {"strategy": "download"}},
        "kiss.windows.yaml": {"model": "Demo", "binary_type": "ELF"},
        "kiss.macos.arm64.yaml": {"model": "Demo", "binary_type": "Mach-O"}})
    assert lint.verdict(k.root, "windows").manifest == "kiss.windows.x86_64.yaml"
    assert lint.verdict(k.root, "macos").manifest == "kiss.macos.arm64.yaml"
    legacy = tmp_path / "manifests" / "Other.yaml"
    legacy.parent.mkdir()
    legacy.write_text(yaml.safe_dump({"model": "Other", "acquire": {"strategy": "manual"}}), encoding="utf-8")
    other = ki(tmp_path, name="Other", preflight=CLEAN)
    v = lint.verdict(other.root, "windows", legacy_manifest=legacy)
    assert v.route == "manual" and v.status == "declared" and v.manifest == "Other.yaml"


def test_verdict_cache_invalidates_when_the_contract_changes(tmp_path):
    k = ki(tmp_path, preflight=CLEAN)
    assert lint.verdict(k.root, "windows").blocking == []
    (k.root / "preflight_check.py").write_text(LINUX, encoding="utf-8")
    import os
    os.utime(k.root / "preflight_check.py", None)
    assert lint.verdict(k.root, "windows").status == "unsupported"


def test_explanation_names_the_platform_and_lines_without_host_paths(tmp_path):
    k = ki(tmp_path / "C_drive" / "secret", preflight=LINUX)
    v = lint.verdict(k.root, "windows")
    text = lint.explain(v)
    assert "not available on Windows" in text and "line 7" in text
    assert "secret" not in text and "C_drive" not in text
    assert json.loads(json.dumps(v.to_dict()))["blocking"] == len(v.blocking)
    assert lint.unavailable_label("windows") == "Not available on Windows"


def test_recorded_platform_pass_outranks_the_static_reading(tmp_path):
    k = ki(tmp_path, preflight=LINUX)
    assert lint.verdict(k.root, "windows").status == "unsupported"
    (k.root / "docs").mkdir()
    (k.root / "docs" / "install.windows.md").write_text(
        "Latest recorded attempt: **installed** (2026-09-06T13:24:49+08:00; 275.7 seconds).\n", encoding="utf-8")
    v = lint.verdict(k.root, "windows")
    assert v.blocking == [] and v.status == "undeclared"
    assert v.recorded_pass and "install.windows.md" in v.recorded_pass
    assert all("static reading" in f.detail for f in v.findings if f.code == "linux-linker-probe")
    # A needs-user note is not a pass.
    (k.root / "docs" / "install.windows.md").write_text(
        "Latest recorded attempt: **needs-user** (2026-09-05T02:53:12+08:00; 57.3 seconds).\n", encoding="utf-8")
    assert lint.verdict(k.root, "windows").status == "unsupported"


def test_platform_manifest_marked_observed_or_partial_is_a_recorded_pass(tmp_path):
    k = ki(tmp_path, preflight=LINUX, manifests={"kiss.windows.yaml": {
        "model": "Demo", "verified": "partial", "binary_type": "PE32", "acquire": {"strategy": "build"}}})
    v = lint.verdict(k.root, "windows")
    assert v.status == "declared" and v.recorded_pass == "kiss.windows.yaml is marked verified: partial"
    # The generic manifest is not platform evidence.
    other = ki(tmp_path, name="Other", preflight=LINUX, manifests={"kiss.yaml": {
        "model": "Other", "verified": "observed", "acquire": {"strategy": "build"}}})
    assert lint.verdict(other.root, "windows").status == "unsupported"


def test_windows_alternative_in_the_same_file_downgrades(tmp_path):
    k = ki(tmp_path, preflight=(
        'CANDIDATES = [ROOT / "venv/bin/python", ROOT / "venv/Scripts/python.exe"]\n'
        'LIBS = ["libdemo.so", "demo.dll"]\n'
        'SITE = [ENV / "lib/python3.12/site-packages", ENV / "Lib/site-packages"]\n'))
    v = lint.verdict(k.root, "windows")
    assert v.blocking == []
    assert {f.code for f in v.findings if f.severity == lint.WARN} >= {
        "posix-interpreter-path", "posix-shared-library", "posix-site-packages"}
    assert all("Windows alternative" in f.detail for f in v.findings if f.severity == lint.WARN)


def test_hand_written_install_note_is_a_record_but_a_generated_failure_is_not(tmp_path):
    k = ki(tmp_path, preflight=LINUX)
    (k.root / "docs").mkdir()
    note = k.root / "docs" / "install.windows.md"
    note.write_text("# Demo: Windows installation experience\n\nBuilt from tag 1.0 with WinLibs; native run passed.\n",
                    encoding="utf-8")
    v = lint.verdict(k.root, "windows")
    assert v.supported and v.recorded_pass == "docs/install.windows.md documents an installation by hand"
    note.write_text("Latest recorded attempt: **failed** (2026-09-05T02:53:12+08:00; 57.3 seconds).\n", encoding="utf-8")
    assert lint.verdict(k.root, "windows").status == "unsupported"
    note.write_text("   \n", encoding="utf-8")
    assert lint.verdict(k.root, "windows").status == "unsupported"
