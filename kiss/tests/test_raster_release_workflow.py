"""Release commands must reach the Rasterio hook, including the standalone CLI."""

from pathlib import Path
import runpy
import shlex
import sys
from types import ModuleType

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/release.yml"
HOOK = ROOT / "kiss/pyinstaller_hooks/hook-rasterio.py"


def _commands(script):
    """Read shell commands continued with backslashes without executing them."""
    pending = ""
    for line in script.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        continued = line.endswith("\\")
        pending += line[:-1] + " " if continued else line
        if not continued:
            yield pending
            pending = ""
    assert not pending, "Unfinished shell continuation"


@pytest.mark.parametrize("job_name", ["build", "build-intel", "build-linux", "build-windows"])
def test_raw_builds_install_and_collect_rasterio(job_name):
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    step = next(step for step in workflow["jobs"][job_name]["steps"] if step.get("name") == "Build")
    commands = list(_commands(step["run"]))
    installs = [(i, shlex.split(command)) for i, command in enumerate(commands)
                if command.startswith("python -m pip install ")]
    builds = [(i, shlex.split(command)) for i, command in enumerate(commands)
              if command.startswith("pyinstaller ")]
    assert len(builds) == 2, "Both standalone CLI and Desktop routes need coverage"
    assert len(installs) == 1 and "rasterio>=1.4.3,<2" in installs[0][1]
    for position, argv in builds:
        assert installs[0][0] < position
        hook_path = ROOT / argv[argv.index("--additional-hooks-dir") + 1]
        assert (hook_path / "hook-rasterio.py").resolve() == HOOK.resolve()
        assert HOOK.is_file()
        hidden = [argv[i + 1] for i, arg in enumerate(argv) if arg == "--hidden-import"]
        excluded = [argv[i + 1] for i, arg in enumerate(argv) if arg == "--exclude-module"]
        assert "rasterio" in hidden
        assert "rasterio" not in excluded


def test_checks_install_rasterio_for_reader_tests():
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    step = next(step for step in workflow["jobs"]["checks"]["steps"] if step.get("name") == "Test")
    commands = list(_commands(step["run"]))
    install = next(i for i, command in enumerate(commands) if command.startswith("python -m pip install "))
    tests = next(i for i, command in enumerate(commands) if command.startswith("python -m pytest "))
    assert "rasterio>=1.4.3,<2" in shlex.split(commands[install])
    assert install < tests


@pytest.mark.parametrize("windows", [False, True])
def test_hook_preserves_reader_data_and_windows_sibling_dlls(monkeypatch, windows):
    # Execute the hook with collectors that model package data and wheel-sibling
    # DLLs. This requires no PyInstaller installation in the ordinary test job.
    hooks = ModuleType("PyInstaller.utils.hooks")
    compat = ModuleType("PyInstaller.compat")
    compat.is_win = windows
    calls = []

    def collect_all(package, *, include_py_files, filter_submodules):
        assert package == "rasterio" and include_py_files is False
        selected = [name for name in ("rasterio", "rasterio._io", "rasterio.warp",
                    "rasterio.rio", "rasterio.rio.main", "rasterio.plot") if filter_submodules(name)]
        return ([("gdalvrt.xsd", "rasterio/gdal_data"), ("proj.db", "rasterio/proj_data")],
                [("_io.pyd", "rasterio")], selected)

    def collect_delvewheel(package, *, datas, binaries):
        calls.append(package)
        return datas + [(".load-order", "rasterio.libs")], binaries + [("gdal.dll", "rasterio.libs")]

    hooks.collect_all = collect_all
    hooks.collect_delvewheel_libs_directory = collect_delvewheel
    for name, module in (("PyInstaller", ModuleType("PyInstaller")),
                         ("PyInstaller.utils", ModuleType("PyInstaller.utils")),
                         ("PyInstaller.utils.hooks", hooks), ("PyInstaller.compat", compat)):
        monkeypatch.setitem(sys.modules, name, module)
    result = runpy.run_path(str(HOOK))
    assert result["hiddenimports"] == ["rasterio", "rasterio._io", "rasterio.warp"]
    assert ("gdalvrt.xsd", "rasterio/gdal_data") in result["datas"]
    assert ("proj.db", "rasterio/proj_data") in result["datas"]
    assert ("_io.pyd", "rasterio") in result["binaries"]
    assert calls == (["rasterio"] if windows else [])
    assert (("gdal.dll", "rasterio.libs") in result["binaries"]) == windows
    assert ((".load-order", "rasterio.libs") in result["datas"]) == windows
