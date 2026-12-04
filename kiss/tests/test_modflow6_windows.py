"""Windows MODFLOW installation and preflight use the same real executable."""
import copy
import hashlib
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

import pytest

from kiss_cli import catalog, install, ki_verification, ki_adaptations
from kiss_cli.manifest import Manifest
from .test_modflow_desktop_projection import full_source_case, load as load_projected


REPO = Path(__file__).resolve().parents[2]
SOURCE = REPO / "models/MODFLOW6"
RECIPE = SOURCE / "kiss.windows.x86_64.yaml"
CASE = Path("test_cases/GWSTN_360681210141")


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("platform, machine, expected", [
    ("windows", "AMD64", "kiss.windows.x86_64.yaml"),
    ("macos", "arm64", "kiss.macos.arm64.yaml"),
    ("macos", "x86_64", "kiss.macos.x86_64.yaml"),
    ("linux", "x86_64", None),
])
def test_native_recipe_selection_does_not_replace_other_platforms(monkeypatch, platform, machine, expected):
    monkeypatch.setattr(catalog, "installation_platform", lambda: platform)
    monkeypatch.setattr(catalog.host_platform, "machine", lambda: machine)
    selected = catalog.KI("MODFLOW6", SOURCE).manifest
    assert (selected.name if selected else None) == expected
    if platform == "windows":
        recipe = Manifest.load(selected)
        assert recipe.binary_type == "PE32"
        assert recipe.acquire.sha256 == "5cd334ca71b495354319f779a9a0400091e8d8926e5a59b81756b369ca946b03"
        assert recipe.acquire.produces == "mf6.6.3_win64/bin/mf6.exe"
    elif platform == "linux":
        assert Manifest.load(REPO / "kiss/manifests/MODFLOW6.yaml").binary_type == "ELF"


@pytest.mark.parametrize("corrupt", [False, True])
def test_download_recipe_checks_archive_before_preserving_distribution(tmp_path, corrupt):
    recipe = copy.deepcopy(Manifest.load(RECIPE))
    archive = tmp_path / Path(recipe.acquire.url).name
    with zipfile.ZipFile(archive, "w") as stream:
        stream.writestr(recipe.acquire.produces, b"MZ fixture; never executed")
        stream.writestr("mf6.6.3_win64/bin/libmf6.dll", b"adjacent library fixture")
        stream.writestr("mf6.6.3_win64/doc/readme.txt", b"distribution document")
    recipe.acquire.sha256 = "0" * 64 if corrupt else hashlib.sha256(archive.read_bytes()).hexdigest()
    result, binary = install.acquire(recipe, tmp_path, sys.executable)
    assert result.ok is not corrupt
    if corrupt:
        assert "checksum mismatch" in result.detail
        assert binary is None
        assert not (tmp_path / "mf6.6.3_win64").exists()
    else:
        assert binary == tmp_path / recipe.acquire.produces
        assert binary.read_bytes().startswith(b"MZ")
        assert (binary.parent / "libmf6.dll").read_bytes() == b"adjacent library fixture"
        assert (binary.parent.parent / "doc/readme.txt").is_file()


@pytest.fixture
def projected(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    monkeypatch.delenv("MF6_EXECUTABLE", raising=False)
    monkeypatch.syspath_prepend(str(REPO / "ki_tools_common"))
    source, cfg, target = full_source_case(tmp_path)
    result, _ = ki_adaptations.project_runtime(source, target, cfg, target_root=target, model="MODFLOW6")
    assert not result.corrupted
    preflight = load_projected(target / "preflight_check.py", "modflow_preflight_windows", monkeypatch)
    runner = load_projected(target / "tools/calib_run.py", "modflow_calibration_windows", monkeypatch)
    return preflight, runner, cfg, target


def test_projected_preflight_and_calibrator_share_installed_binary_and_python(projected, monkeypatch, tmp_path):
    preflight, runner, cfg, target = projected
    name = "mf6.exe" if os.name == "nt" else "mf6"
    binary = Path(cfg.roles["binaries"]) / "modflow6/mf6.6.3_win64/bin" / name
    binary.parent.mkdir(parents=True)
    binary.write_bytes(b"lookup fixture; never executed")
    before = ki_verification.content_digest(target)
    assert preflight.HYDROCRAFT_PYTHON == Path(cfg.python)
    install_root = Path(cfg.roles["binaries"]) / "modflow6"
    assert Path(preflight._desktop_paths.binary(install_root, preflight.MF6_EXE)) == binary
    assert Path(runner._desktop_paths.binary(install_root, runner.MF6)) == binary
    chosen = tmp_path / "explicit mf6.exe"
    chosen.write_bytes(b"explicit lookup fixture")
    monkeypatch.setenv("MF6_EXECUTABLE", str(chosen))
    assert Path(preflight._desktop_paths.binary(install_root, preflight.MF6_EXE)) == chosen
    assert Path(runner._desktop_paths.binary(install_root, runner.MF6)) == chosen
    assert ki_verification.content_digest(target) == before


def test_import_probe_uses_configured_interpreter(projected, monkeypatch):
    preflight, _runner, _cfg, _target = projected
    commands = []

    def run(command, **kwargs):
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, "3.11.0\n", "")

    monkeypatch.setattr(preflight.subprocess, "run", run)
    assert preflight.check_import("flopy", "FloPy")
    assert commands == [[str(preflight.HYDROCRAFT_PYTHON), "-c",
                         "import flopy; print(getattr(flopy, '__version__', 'ok'))"]]


@pytest.mark.parametrize("banner, returncode, accepted", [
    (" \nmf6.exe: 6.6.3 09/29/2025\n", 0, True),
    ("mf6: 6.6.1 02/10/2025", 0, True),
    ("mf6.exe: 6.6.3 09/29/2025", 1, False),
    ("not mf6: 6.6.3", 0, False),
    ("mf6.exe: unknown", 0, False),
])
def test_version_probe_accepts_real_native_banner_and_rejects_failed_or_unrelated_output(
        tmp_path, monkeypatch, projected, banner, returncode, accepted):
    preflight = projected[0]
    binary = tmp_path / "mf6.exe"
    binary.touch()
    binary.chmod(binary.stat().st_mode | 0o111)
    monkeypatch.setattr(preflight.subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess(a, returncode, banner, ""))
    assert preflight.check_binary_starts(binary) is accepted
    assert preflight.CHECKS[-1]["critical"]


def test_missing_explicit_binary_still_reports_failure_and_required_generic_data(projected, monkeypatch, capsys):
    preflight, _runner, _cfg, _target = projected
    monkeypatch.setenv("MF6_EXECUTABLE", str(preflight.KI_DIR / "absent.exe"))
    monkeypatch.setattr(preflight, "check_import", lambda *a, **kw: True)
    monkeypatch.setattr(preflight.subprocess, "run", lambda *a, **kw: pytest.fail("missing explicit binary was run"))
    with pytest.raises(SystemExit) as result:
        preflight.main()
    assert result.value.code == 1
    assert "PREFLIGHT_REPORT=" in capsys.readouterr().out
    failures = [item for item in preflight.CHECKS if item["status"] == "fail" and item["critical"]]
    assert any("MF6_EXECUTABLE" in item["fix"] for item in failures)
    for name in ("GLHYMPS.shp", "MeanWaterTableDepth_meter.tif", "glim_wgs84_0point5deg.txt.asc",
                 "china_dem_90m.tif", "HWSD_China_Geo.img"):
        assert any(item["subject"].endswith(name) for item in failures)


def test_supplied_case_checksums_match_source_and_projected_bytes(projected):
    _preflight, _runner, _cfg, target = projected
    for root in (SOURCE, target):
        entries = (root / CASE / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
        assert len(entries) == 3
        for line in entries:
            expected, relative = line.split(maxsplit=1)
            payload = (root / CASE / relative).resolve()
            assert payload.is_relative_to(root.resolve())
            assert hashlib.sha256(payload.read_bytes()).hexdigest() == expected, relative


def test_windows_checkout_filter_preserves_manifest_hashed_driver(tmp_path):
    git = shutil.which("git")
    if not git:
        pytest.skip("Git is required to exercise checkout filters")
    relative = Path("models/MODFLOW6") / CASE / "inputs/run_and_score.py"
    canonical = (REPO / relative).read_bytes()
    assert b"\r\n" not in canonical
    repository = tmp_path / "git"
    repository.mkdir()
    subprocess.run([git, "init", "-q", str(repository)], check=True, capture_output=True)
    (repository / ".gitattributes").write_bytes((REPO / ".gitattributes").read_bytes())
    staged = repository / relative
    staged.parent.mkdir(parents=True)
    staged.write_bytes(canonical)
    command = [git, "-c", "core.autocrlf=true", "-C", str(repository)]
    subprocess.run([*command, "add", ".gitattributes", relative.as_posix()], check=True, capture_output=True)
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    subprocess.run([*command, "checkout-index", "--prefix=" + checkout.as_posix() + "/",
                    relative.as_posix()], check=True, capture_output=True)
    assert (checkout / relative).read_bytes() == canonical
