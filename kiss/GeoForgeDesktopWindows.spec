# -*- mode: python ; coding: utf-8 -*-
"""Reproducible Windows GeoForge Desktop executable."""

from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
import tomllib

from PyInstaller.utils.hooks import (
    collect_all,
    collect_data_files,
    collect_dynamic_libs,
    collect_delvewheel_libs_directory,
    copy_metadata,
)
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable,
    VarFileInfo, VarStruct, VSVersionInfo,
)


SOURCE = Path(SPECPATH).resolve()
REPO = SOURCE.parent
if sys.version_info[:2] not in {(3, 11), (3, 12)}:
    raise RuntimeError(
        "Windows releases must be built with Python 3.11 or 3.12; "
        "pythonnet/WinForms deadlocks under Python 3.13."
    )
with (SOURCE / "pyproject.toml").open("rb") as version_file:
    VERSION = tomllib.load(version_file)["project"]["version"]
ICON = REPO / "assets" / "logo.ico"
KI_TOOLS_SOURCE = REPO / "ki_tools_common"


def portable_linux_datas(repo):
    """Ship Linux-readable source; PyInstaller's Windows PYZ is not portable.

    Use repository source roots only. Exclude local authority, settings and
    development caches, keeping case/document assets within shipped KIs.
    """
    excluded_dirs = {".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
                     ".geoforge", ".venv", "venv", "node_modules", "flow-keys", "flow-registry"}
    excluded_files = {"kiss.toml", "status.json", "installation-test.json", ".geoforge-install.json",
                      "settings.json", ".DS_Store", ".env"}
    roots = (("kiss/kiss_cli", True), ("kiss/manifests", True),
             ("ki_tools_common", True), ("kiss/system_kis", False),
             ("kiss/data_kis", False), ("kiss/vendor", False))
    rows = []
    for relative, code in roots:
        folder = repo / relative
        if not folder.is_dir():
            raise RuntimeError("Required portable Linux source is missing: " + str(folder))
        for path in sorted(folder.rglob("*")):
            parts = path.relative_to(folder).parts
            if (any(p in excluded_dirs or p.endswith(".egg-info") for p in parts)
                    or (code and any(p in {"tests", "test"} for p in parts))
                    or path.name in excluded_files or path.name.startswith(".env.")
                    or path.suffix.lower() in {".pyc", ".pyo", ".key", ".pem"}):
                continue
            if path.is_symlink() or getattr(path.lstat(), "st_file_attributes", 0) & 0x400:
                raise RuntimeError("Portable Linux source cannot contain linked paths: " + str(path))
            if path.is_file():
                target = Path("linux-runtime") / path.relative_to(repo).parent
                rows.append((str(path), target.as_posix()))
    rows.append((str(repo / "kiss" / "pyproject.toml"), "linux-runtime/kiss"))
    return rows


# Development/stress-test scratch directories are not KI packages.
ki_packages = sorted(p for p in (REPO / "models").iterdir()
                     if p.is_dir() and (p / "SKILL.md").is_file()
                     and not p.name.startswith("_"))
if len(ki_packages) != 127:
    raise RuntimeError(f"Expected 127 canonical KI packages, found {len(ki_packages)}")


def git_links(repo):
    """KI paths Git records as symbolic links.

    A core.symlinks=false checkout turns them into small text files; a linked
    checkout makes real links. Neither form is shipped, so every checkout
    bundles the same bytes.
    """
    try:
        listing = subprocess.run(["git", "-C", str(repo), "ls-files", "-s", "--", "models", "kiss/data_kis"],
                                 capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return set()
    return {os.path.normcase(os.path.abspath(repo / line.split("\t", 1)[1]))
            for line in listing.splitlines() if line.startswith("120000 ")}


def stage_ki_library():
    """Bundle clean KI copies and record each one's content digest.

    Development caches and links never ship. The digests go into a generated
    module in the executable's archive, where the KI guard reads them: a
    bundled KI whose bytes match is accepted in any folder, even on a computer
    whose one-time trust migration happened long ago; any edited byte still
    needs KDT.
    """
    stage = Path(workpath) / "ki-library"
    if stage.exists():
        shutil.rmtree(stage)
    links = git_links(REPO)

    def skipped(directory, names):
        out = set()
        for name in names:
            path = os.path.join(directory, name)
            if (name == "__pycache__" or name.endswith((".pyc", ".pyo")) or os.path.islink(path)
                    or getattr(os.lstat(path), "st_file_attributes", 0) & 0x400
                    or os.path.normcase(os.path.abspath(path)) in links):
                out.add(name)
        return out

    for package in ki_packages:
        shutil.copytree(package, stage / "models" / package.name, ignore=skipped)
    shutil.copytree(SOURCE / "data_kis", stage / "data_kis", ignore=skipped)
    sys.path.insert(0, str(SOURCE))
    from kiss_cli import ki_verification
    fingerprints = {}
    for root in sorted([*(stage / "models").iterdir(), *(stage / "data_kis").iterdir()]):
        if not (root / "SKILL.md").is_file():
            continue
        if root.name in fingerprints:
            raise RuntimeError("Duplicate bundled KI name: " + root.name)
        digest = ki_verification.content_digest(root)
        if not digest:
            raise RuntimeError("Cannot fingerprint bundled KI: " + str(root))
        fingerprints[root.name] = digest
    generated = Path(workpath) / "generated"
    generated.mkdir(parents=True, exist_ok=True)
    (generated / "geoforge_bundled_library.py").write_text(
        '"""Generated by GeoForgeDesktopWindows.spec: content digests of the bundled KIs."""\n'
        f"FINGERPRINTS = {json.dumps(fingerprints, indent=1, sort_keys=True)}\n",
        encoding="utf-8")
    return stage, generated


KI_STAGE, GENERATED = stage_ki_library()


def api_runtime_datas():
    """geoforge_api_runtime (memory for API Agent chats: StateMem, KIMem) ships as source. Its
    modules import each other by bare name from their own folder, which normal path imports
    from the bundle root serve; the model catalog and KIMem profiles are data files beside them."""
    root = SOURCE / "geoforge_api_runtime"
    rows = []
    for path in sorted(root.rglob("*")):
        parts = path.relative_to(root).parts
        if (path.is_file() and "__pycache__" not in parts
                and path.suffix.lower() in {".py", ".json", ".yaml"}):
            rows.append((str(path), Path("geoforge_api_runtime", *parts[:-1]).as_posix()))
    if not any(p.endswith("desktop_runtime.py") for p, _ in rows):
        raise RuntimeError("geoforge_api_runtime is missing from " + str(root))
    return rows


def stage_ripgrep():
    """rg.exe for the API agent's search_files tool, from the pinned official release zip
    (installer/ripgrep-windows.json): fetched at build time, or GEOFORGE_RIPGREP_ZIP for an
    offline build. Any other bytes stop the build."""
    import hashlib
    import urllib.request
    import zipfile

    pin = json.loads((SOURCE / "installer" / "ripgrep-windows.json").read_text(encoding="utf-8"))
    archive = os.environ.get("GEOFORGE_RIPGREP_ZIP")
    if archive:
        data = Path(archive).read_bytes()
    else:
        with urllib.request.urlopen(pin["url"], timeout=120) as reply:
            data = reply.read()
    if hashlib.sha256(data).hexdigest() != pin["sha256"]:
        raise RuntimeError("ripgrep archive does not match installer/ripgrep-windows.json")
    stage = Path(workpath) / "ripgrep"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    (stage / "ripgrep.zip").write_bytes(data)
    binaries, datas = [], []
    with zipfile.ZipFile(stage / "ripgrep.zip") as zipped:
        for member, digest in pin["files"].items():
            body = zipped.read(member)
            if hashlib.sha256(body).hexdigest() != digest:
                raise RuntimeError("ripgrep file does not match its pin: " + member)
            target = stage / Path(member).name
            target.write_bytes(body)
            (binaries if target.suffix == ".exe" else datas).append((str(target), "tools/ripgrep"))
    return binaries, datas


RIPGREP_BINARIES, RIPGREP_DATAS = stage_ripgrep()
version_tuple = tuple(int(part) for part in VERSION.split(".")) + (0,)
version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=version_tuple, prodvers=version_tuple,
                     mask=0x3f, flags=0, OS=0x40004, fileType=1,
                     subtype=0, date=(0, 0)),
    kids=[StringFileInfo([StringTable("040904B0", [
        StringStruct("FileDescription", "GeoForge Desktop"),
        StringStruct("FileVersion", VERSION),
        StringStruct("ProductName", "GeoForge Desktop"),
        StringStruct("ProductVersion", VERSION),
        StringStruct("OriginalFilename", "GeoForge Desktop.exe"),
    ])]), VarFileInfo([VarStruct("Translation", [1033, 1200])])],
)

trust_datas, trust_binaries, trust_hidden = collect_all("truststore")
netcdf_datas, netcdf_binaries, netcdf_hidden = collect_all("netCDF4")
# Acquired GeoTIFF inspection needs the reader, GDAL/PROJ data and the
# wheel's sibling DLL directory. The optional CLI/plot modules are unused.
raster_datas, raster_binaries, raster_hidden = collect_all(
    "rasterio", include_py_files=False,
    filter_submodules=lambda name: name != "rasterio.plot" and not name.startswith("rasterio.rio"),
)
raster_datas, raster_binaries = collect_delvewheel_libs_directory(
    "rasterio", datas=raster_datas, binaries=raster_binaries,
)
certifi_datas = collect_data_files("certifi")
# pywebview's registered PyInstaller hook collects its JS bridge and WebView2
# SDK/loader DLLs. The clr/clr_loader hooks collect Python.Runtime and ClrLoader.
# Keep the host explicit even when its import sits behind platform dispatch.
webview_hidden = [
    "webview", "webview.platforms.winforms", "webview.platforms.edgechromium",
    "clr", "pythonnet", "clr_loader",
]
calibration_datas = []
for distribution in ("numpy", "PyYAML", "spotpy", "pymoo", "moocore"):
    calibration_datas.extend(copy_metadata(distribution))
calibration_binaries = collect_dynamic_libs("pymoo")
calibration_hidden = [
    "numpy", "scipy", "yaml", "spotpy",
    "spotpy.database.ram",
    "pymoo.core.problem", "pymoo.optimize",
    "pymoo.algorithms.moo.nsga2", "pymoo.algorithms.moo.nsga3",
    "pymoo.algorithms.moo.moead", "pymoo.util.ref_dirs",
    "pymoo.functions.compiled.calc_perpendicular_distance",
    "pymoo.functions.compiled.decomposition",
    "pymoo.functions.compiled.mnn",
    "pymoo.functions.compiled.non_dominated_sorting",
    "pymoo.functions.compiled.pruning_cd",
    "pymoo.functions.compiled.stochastic_ranking",
]
harness_hidden = [
    "PIL.Image", "PIL.PngImagePlugin",
    "kiss_cli.artifact_archive",
    "kiss_cli.execution_continuation",
    # API Agent chats: memory sessions, file tools, and what geoforge_api_runtime (shipped as
    # source, so not analysed) imports that Desktop itself may not
    "kiss_cli.agent_memory", "kiss_cli.filetools",
    "argparse", "decimal", "unicodedata", "uuid", "yaml",
    "ki_tools_common",
    "ki_tools_common.harness",
    "ki_tools_common.harness.ki_harness",
    "ki_tools_common.harness.ki_path",
    "ki_tools_common.harness.ki_attention",
    "ki_tools_common.harness.agent_spawn",
    "ki_tools_common.flow",
    "ki_tools_common.flow.states",
    "ki_tools_common.flow.resolve",
    "ki_tools_common.flow.plan",
    "ki_tools_common.flow.approval",
    "ki_tools_common.flow.contracts",
    "ki_tools_common.flow.receipts",
    "ki_tools_common.flow.policy",
    "ki_tools_common.flow.tools",
    "ki_tools_common.flow.project_tools",
    "ki_tools_common.flow.project_data_formats",
    "ki_tools_common.flow.stdout_artifacts",
    "ki_tools_common.flow.declared_outputs",
    "ki_tools_common.flow.build_data",
    "ki_tools_common.flow.decisions",
    "ki_tools_common.flow.declared",
    "ki_tools_common.flow.ki_inputs",
]

a = Analysis(
    [str(SOURCE / "kiss_entry.py")],
    pathex=[str(SOURCE), str(KI_TOOLS_SOURCE), str(GENERATED)],
    binaries=[*trust_binaries, *netcdf_binaries, *raster_binaries, *calibration_binaries,
              *RIPGREP_BINARIES],
    datas=[
        *portable_linux_datas(REPO),
        *api_runtime_datas(),
        *RIPGREP_DATAS,
        (str(SOURCE / "kiss_cli" / "web"), "kiss_cli/web"),
        # Launched by the configured Python beside execution.__file__, outside PYZ.
        (str(SOURCE / "kiss_cli" / "_project_data_worker.py"), "kiss_cli"),
        # Runtime-data receipts hash these exact source bytes, including in PYZ builds.
        (str(SOURCE / "kiss_cli" / "runtime_data.py"), "kiss_cli"),
        (str(SOURCE / "system_kis"), "system_kis"),
        (str(KI_STAGE / "data_kis"), "data_kis"),
        *((str(KI_STAGE / "models" / p.name), f"models/{p.name}") for p in ki_packages),
        (str(REPO / "ki_tools_common"), "ki_tools_common"),
        (str(SOURCE / "vendor" / "agent-calibration-framework"),
         "agent-calibration-framework"),
        (str(SOURCE / "manifests"), "kiss/manifests"),
        # Stage 2 locks are the unit of installation; without them the app has nothing to install from.
        (str(SOURCE / "locks"), "kiss/locks"),
        (str(SOURCE / "platform_support.yaml"), "kiss"),
        (str(REPO / "release-manifest.json"), "."),
        (str(REPO / "DESKTOP_CHANGELOG.md"), "."),
        *trust_datas,
        *netcdf_datas,
        *raster_datas,
        *certifi_datas,
        *calibration_datas,
    ],
    hiddenimports=[
        *trust_hidden, *netcdf_hidden, *raster_hidden, *webview_hidden, *calibration_hidden, *harness_hidden,
        "geoforge_bundled_library",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "torch", "torchvision", "torchaudio", "pandas", "matplotlib",
        "pyarrow", "IPython", "jedi", "botocore", "boto3",
        "fsspec", "lxml", "dask", "numba", "mpi4py", "pathos",
        "tensorflow", "keras", "cv2", "sklearn", "xarray", "h5py",
        "pyproj", "rioxarray",
        "webview.platforms.qt", "webview.platforms.gtk", "webview.platforms.cocoa",
        "webview.platforms.cef", "webview.platforms.mshtml", "webview.platforms.android",
        "PySide2", "PySide6", "PyQt5", "PyQt6", "qtpy", "gi", "cefpython3",
    ],
    noarchive=False,
    optimize=0,
)
# A console companion forwards approved IPC commands without requiring Python
# on PATH. Its runtime/DLLs live beside the same self-contained desktop bundle.
bridge = Analysis(
    [str(SOURCE / "agent_bridge_entry.py")],
    pathex=[str(SOURCE), str(KI_TOOLS_SOURCE)],
    binaries=[], datas=[], hiddenimports=[], hookspath=[], hooksconfig={},
    runtime_hooks=[], excludes=a.excludes, noarchive=False, optimize=0,
)
pyz = PYZ(a.pure)
bridge_pyz = PYZ(bridge.pure)
bridge_exe = EXE(
    bridge_pyz, bridge.scripts, [], exclude_binaries=True,
    name="geoforge-agent-bridge", debug=False, strip=False, upx=False,
    console=True, icon=str(ICON), version=version_info,
)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="GeoForge Desktop",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICON),
    version=version_info,
)
coll = COLLECT(
    exe,
    bridge_exe,
    a.binaries,
    a.datas,
    bridge.binaries,
    bridge.datas,
    strip=False,
    upx=False,
    name=f"GeoForge Desktop {VERSION} Windows",
)
