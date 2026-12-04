"""Locks reach the product: bundled into the app, carried by library updates, found with a fallback.

Stage 2 made the lock the unit of installation and stage 8 made "no lock" mean
"unsupported". Until now the frozen bundle and the library updater carried only
``kiss/manifests``, so a Desktop built from this source had nothing to install
from. These checks pin the plumbing: the three PyInstaller specs ship
``kiss/locks`` and ``kiss/platform_support.yaml``; a library snapshot extracts
them; a pulled lock is reviewed (unreadable locks dropped, KI paths that no
longer name the lock's product reported); the host looks in the active library
snapshot and then in the bundled library; scoped selections copy locks too.
"""
import ast
import shutil
import stat
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from kiss_cli import gui, ki_guard, ki_lock, ki_updates, scoped_ki_updates

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "kiss"
LOCKS = SOURCE / "locks"
HYPE_LOCK = LOCKS / "HYPE" / "windows-x86_64.yaml"
DNDC_LOCK = LOCKS / "DNDC" / "windows-x86_64.yaml"


def spec_datas(spec_name):
    spec = SOURCE / spec_name
    tree = ast.parse(spec.read_text(encoding="utf-8"))
    assignments = {target.id: n.value for n in tree.body if isinstance(n, ast.Assign)
                   for target in n.targets if isinstance(target, ast.Name)}
    datas = next(k.value for k in assignments["a"].keywords if k.arg == "datas")
    if isinstance(datas, ast.Name):
        datas = assignments[datas.id]
    rows = []
    for node in datas.elts:
        if not isinstance(node, ast.Tuple) or not any(isinstance(v, ast.Name) and v.id == "SOURCE" for v in ast.walk(node)):
            continue
        rows.append(eval(compile(ast.Expression(node), str(spec), "eval"),
                         {"__builtins__": {}, "str": str, "SOURCE": SOURCE, "KI_STAGE": SOURCE, "REPO": ROOT}))
    return rows


# ------------------------------------------------------------------ bundle

@pytest.mark.parametrize("spec_name", ["GeoForgeDesktopWindows.spec", "GeoForgeDesktop.spec", "KISS.spec"])
def test_every_frozen_bundle_ships_the_locks_and_the_platform_declaration(spec_name):
    rows = spec_datas(spec_name)
    assert (str(SOURCE / "manifests"), "kiss/manifests") in rows
    assert (str(SOURCE / "locks"), "kiss/locks") in rows, "the app has nothing to install from without its locks"
    assert (str(SOURCE / "platform_support.yaml"), "kiss") in rows
    assert LOCKS.is_dir() and (SOURCE / "platform_support.yaml").is_file()
    assert len(list(LOCKS.glob("*/*.yaml"))) >= 60


def test_a_bundle_laid_out_like_the_spec_resolves_locks_and_declarations(tmp_path):
    bundle = tmp_path / "bundle"
    (bundle / "models" / "HYPE").mkdir(parents=True)
    (bundle / "models" / "HYPE" / "SKILL.md").write_text("# HYPE\n", encoding="utf-8")
    (bundle / "kiss" / "locks" / "HYPE").mkdir(parents=True)
    (bundle / "kiss" / "locks" / "HYPE" / "windows-x86_64.yaml").write_bytes(HYPE_LOCK.read_bytes())
    (bundle / "kiss" / "platform_support.yaml").write_bytes((SOURCE / "platform_support.yaml").read_bytes())
    lock = ki_lock.find(bundle, "HYPE", platform="windows", architecture="x86_64")
    assert lock is not None and lock.proven and lock.host_installable
    assert ki_lock.find(bundle, "HYPE", platform="linux", architecture="x86_64") is None
    from kiss_cli import ki_platform_lint as lint
    assert lint.support_file(bundle / "models" / "HYPE") == bundle / "kiss" / "platform_support.yaml"
    assert lint.declared_unsupported(bundle / "models" / "HYPE", "windows") is None


# ---------------------------------------------------------- library update

def archive(path, entries):
    ki_guard._io(path.parent).mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(ki_guard._io(path), "w") as bundle:
        for name, body in entries:
            item = zipfile.ZipInfo("official-commit/" + name)
            item.create_system = 3
            item.external_attr = (stat.S_IFREG | 0o644) << 16
            bundle.writestr(item, body)
    return path


@pytest.fixture
def manager(tmp_path, monkeypatch):
    monkeypatch.setenv("GEOFORGE_KI_UPDATE_HOME", str(tmp_path / "control"))
    base = tmp_path / "base"
    base.mkdir()
    return ki_updates.UpdateManager(base, lambda _root: pytest.fail("Extraction cannot activate a library"))


def test_snapshot_extraction_keeps_locks_and_the_platform_declaration(tmp_path, manager):
    source = archive(tmp_path / "complete.zip", [
        ("models/HYPE/SKILL.md", b"# HYPE\n"),
        ("ki_tools_common/ki_tools_common/__init__.py", b"# helpers\n"),
        ("kiss/manifests/HYPE.yaml", b"model: HYPE\n"),
        ("kiss/locks/HYPE/windows-x86_64.yaml", HYPE_LOCK.read_bytes()),
        ("kiss/platform_support.yaml", b"unsupported: {}\n"),
        ("kiss/kiss_cli/gui.py", b"# app code never enters a library snapshot\n"),
        ("kiss/locks.txt", b"not a lock directory\n"),
    ])
    destination = tmp_path / "snapshot"
    manager._extract(source, destination)
    assert (destination / "kiss/locks/HYPE/windows-x86_64.yaml").read_bytes() == HYPE_LOCK.read_bytes()
    assert (destination / "kiss/platform_support.yaml").read_bytes() == b"unsupported: {}\n"
    assert (destination / "kiss/manifests/HYPE.yaml").is_file()
    assert not (destination / "kiss/kiss_cli").exists() and not (destination / "kiss/locks.txt").exists()
    assert ki_lock.find(destination, "HYPE", platform="windows", architecture="x86_64") is not None
    assert ki_updates.component_sources(destination)["locks"]["state"] == "bundled_fallback"


def test_lock_review_drops_unreadable_locks_and_reports_kis_whose_paths_moved(tmp_path):
    root = tmp_path / "snapshot"
    (root / "kiss" / "locks" / "DNDC").mkdir(parents=True)
    (root / "kiss" / "locks" / "DNDC" / "windows-x86_64.yaml").write_bytes(DNDC_LOCK.read_bytes())
    (root / "kiss" / "locks" / "HYPE").mkdir()
    (root / "kiss" / "locks" / "HYPE" / "windows-x86_64.yaml").write_bytes(HYPE_LOCK.read_bytes())
    (root / "kiss" / "locks" / "Broken").mkdir()
    (root / "kiss" / "locks" / "Broken" / "windows-x86_64.yaml").write_text("not: [a, lock\n", encoding="utf-8")
    (root / "kiss" / "locks" / "Misfiled").mkdir()
    (root / "kiss" / "locks" / "Misfiled" / "windows-x86_64.yaml").write_bytes(DNDC_LOCK.read_bytes())
    (root / "models" / "DNDC").mkdir(parents=True)
    (root / "models" / "DNDC" / "preflight_check.py").write_text(
        'BINARY = Path("KISSPATH_BINARIES/DNDC/DNDC95.exe")\n', encoding="utf-8")
    (root / "models" / "HYPE").mkdir()
    (root / "models" / "HYPE" / "preflight_check.py").write_text(
        'BINARY = Path("KISSPATH_BINARIES/hydro/engine")  # renamed since the lock was written\n', encoding="utf-8")
    review = ki_updates.review_locks(root)
    assert review["present"] and review["kept"] == 2
    assert sorted(r["path"] for r in review["rejected"]) == [
        "kiss/locks/Broken/windows-x86_64.yaml", "kiss/locks/Misfiled/windows-x86_64.yaml"]
    assert not (root / "kiss" / "locks" / "Broken" / "windows-x86_64.yaml").exists()
    assert not (root / "kiss" / "locks" / "Misfiled" / "windows-x86_64.yaml").exists()
    assert (root / "kiss" / "locks" / "DNDC" / "windows-x86_64.yaml").is_file()
    assert [m["model"] for m in review["mismatched"]] == ["HYPE"]
    assert "never names the lock's product" in review["mismatched"][0]["detail"]
    assert review["uncovered_imports"] == [], "both kept locks pin what their preflights import"
    assert ki_updates.review_locks(tmp_path / "empty") == {
        "kept": 0, "rejected": [], "mismatched": [], "uncovered_imports": [], "present": False}


def test_lock_review_reports_preflight_imports_the_lock_does_not_pin(tmp_path):
    root = tmp_path / "snapshot"
    (root / "kiss" / "locks" / "GLM").mkdir(parents=True)
    doc = (LOCKS / "GLM" / "windows-x86_64.yaml").read_text(encoding="utf-8")
    stripped = doc.split("\npython:")[0] + "\n"          # the lock as it was before 2026-11-28: no Python pins
    (root / "kiss" / "locks" / "GLM" / "windows-x86_64.yaml").write_text(stripped, encoding="utf-8")
    (root / "models" / "GLM").mkdir(parents=True)
    (root / "models" / "GLM" / "preflight_check.py").write_bytes((ROOT / "models" / "GLM" / "preflight_check.py").read_bytes())
    review = ki_updates.review_locks(root)
    assert review["kept"] == 1 and review["mismatched"] == []
    [gap] = review["uncovered_imports"]
    assert gap["model"] == "GLM"
    assert gap["modules"] == ["geopandas", "matplotlib", "netCDF4", "numpy", "pandas", "shapely", "xarray"]
    assert "the lock pins 0 Python package(s)" in gap["detail"]
    assert ki_updates.preflight_third_party_imports('check_import(checks, "netCDF4"); x = "numpy.linalg"; y = "not_a_module"') == {"netCDF4", "numpy"}
    assert ki_updates.preflight_import_alternatives('check_import_any(["rasterio", "osgeo.gdal"], "raster reader", critical=True)') == [{"rasterio", "osgeo"}]
    # a check the KI makes non-critical on Windows only (GEOtop's GDAL binding) is not a pin the lock owes
    assert ki_updates.preflight_third_party_imports('check_import("numpy", critical=True); check_import("osgeo.gdal", critical=os.name != "nt")') == {"numpy"}


def test_review_locks_accepts_a_pinned_alternative_import(tmp_path):
    """ForeFire reads rasters with rasterio or GDAL (check_import_any); rasterio pinned covers osgeo (2026-12-01)."""
    root = tmp_path / "library"
    lock_dir = root / "kiss" / "locks" / "ForeFire"
    lock_dir.mkdir(parents=True)
    shutil.copyfile(ROOT / "kiss" / "locks" / "ForeFire" / "windows-x86_64.yaml", lock_dir / "windows-x86_64.yaml")
    (root / "models" / "ForeFire").mkdir(parents=True)
    (root / "models" / "ForeFire" / "preflight_check.py").write_bytes((ROOT / "models" / "ForeFire" / "preflight_check.py").read_bytes())
    review = ki_updates.review_locks(root)
    assert review["kept"] == 1 and review["uncovered_imports"] == [] and review["mismatched"] == []


# Locks whose KI preflight imports Python packages the lock does not pin. Found on 2026-11-28 when the first
# real Desktop install (GLM) failed its preflight on `import matplotlib`; 36 locks had the gap, 34 were closed
# the same day (GLM by hand, 30 by tools/lock_pin_python.py, 5 self-contained conda environments). The list may
# only shrink: pin the closure in the lock, then remove the entry.
# Empty since 2026-11-28: HexWatershed and TOPMODEL, whose preflights import GDAL's osgeo (no Windows wheel
# on PyPI), now carry a conda-forge environment with gdal inside their locks, like CWatM, LISFLOOD,
# PCR_GLOBWB_2, PyAEZ and ESMF. Everything else was pinned by tools/lock_pin_python.py.
# Empty since 2026-12-01: the reviewer treats a check_import_any alternative as covered once one member is
# pinned (ForeFire: rasterio pinned, osgeo has no PyPI wheel for Windows).
KNOWN_PYTHON_PIN_GAPS: set = set()


def test_python_pin_gaps_only_shrink(tmp_path):
    import shutil
    root = tmp_path / "library"
    shutil.copytree(LOCKS, root / "kiss" / "locks")
    for model in Path(ROOT / "models").iterdir():
        preflight = model / "preflight_check.py"
        if preflight.is_file():
            (root / "models" / model.name).mkdir(parents=True)
            shutil.copyfile(preflight, root / "models" / model.name / "preflight_check.py")
    gaps = {u["model"] for u in ki_updates.review_locks(root)["uncovered_imports"]}
    assert "GLM" not in gaps, "GLM's lock pins the closure its preflight imports since 2026-11-28"
    new = gaps - KNOWN_PYTHON_PIN_GAPS
    assert not new, f"a lock lost Python pins its KI preflight needs: {sorted(new)}"
    closed = KNOWN_PYTHON_PIN_GAPS - gaps
    assert not closed, f"these gaps are closed; remove them from KNOWN_PYTHON_PIN_GAPS: {sorted(closed)}"


def test_lock_review_of_the_shipped_library_keeps_every_lock(tmp_path):
    """The library's own locks and KI preflights agree, except where the KI resolves its program at run time."""
    import shutil
    root = tmp_path / "library"
    shutil.copytree(LOCKS, root / "kiss" / "locks")
    for model in Path(ROOT / "models").iterdir():
        preflight = model / "preflight_check.py"
        if preflight.is_file():
            (root / "models" / model.name).mkdir(parents=True)
            shutil.copyfile(preflight, root / "models" / model.name / "preflight_check.py")
    review = ki_updates.review_locks(root)
    assert review["rejected"] == []
    assert review["kept"] == len(list(LOCKS.glob("*/*.yaml")))
    assert {m["model"] for m in review["mismatched"]} <= {"MARRMoT"}, review["mismatched"]


def test_scoped_selection_copies_locks_and_the_platform_declaration(tmp_path):
    source = tmp_path / "source"
    (source / "models" / "HYPE").mkdir(parents=True)
    (source / "models" / "HYPE" / "SKILL.md").write_text("# HYPE\n", encoding="utf-8")
    (source / "ki_tools_common").mkdir()
    (source / "ki_tools_common" / "README.md").write_text("helpers\n", encoding="utf-8")
    (source / "kiss" / "manifests").mkdir(parents=True)
    (source / "kiss" / "manifests" / "HYPE.yaml").write_text("model: HYPE\n", encoding="utf-8")
    (source / "kiss" / "locks" / "HYPE").mkdir(parents=True)
    (source / "kiss" / "locks" / "HYPE" / "windows-x86_64.yaml").write_bytes(HYPE_LOCK.read_bytes())
    (source / "kiss" / "platform_support.yaml").write_text("unsupported: {}\n", encoding="utf-8")
    target = tmp_path / "target"
    packages = scoped_ki_updates._copy_selection(source, target, ["HYPE"])
    assert set(packages) == {"HYPE"}
    assert (target / "kiss" / "locks" / "HYPE" / "windows-x86_64.yaml").read_bytes() == HYPE_LOCK.read_bytes()
    assert (target / "kiss" / "platform_support.yaml").is_file()


# ------------------------------------------------------------------ host

@pytest.mark.skipif(ki_lock.host_platform() != "windows", reason="the shipped locks are Windows locks")
def test_host_falls_back_to_the_bundled_locks_when_the_active_snapshot_has_none(tmp_path, monkeypatch):
    snapshot = tmp_path / "snapshot"          # activated by an older updater: no kiss/locks
    (snapshot / "models").mkdir(parents=True)
    bundle = tmp_path / "bundle"
    (bundle / "kiss" / "locks" / "HYPE").mkdir(parents=True)
    (bundle / "kiss" / "locks" / "HYPE" / "windows-x86_64.yaml").write_bytes(HYPE_LOCK.read_bytes())
    monkeypatch.setattr(gui.Handler, "_workdir", lambda self, ki: tmp_path / "work" / ki.name)
    handler = gui.Handler.__new__(gui.Handler)
    handler.library_root = snapshot
    handler.repo_root = bundle
    ki = SimpleNamespace(name="HYPE", root=bundle / "models" / "HYPE")
    assert handler._lock_roots() == [snapshot, bundle]
    lock = handler._lock_for(ki)
    assert lock is not None and lock.model == "HYPE" and lock.proven
    state = handler._lock_state(ki)
    assert state["present"] and state["usable"] and state["source"] == "library"
    coverage = handler._lock_coverage(ki)
    assert coverage["covered"] and coverage["identity"] == lock.identity
    # A snapshot that carries its own lock wins over the bundle.
    (snapshot / "kiss" / "locks" / "HYPE").mkdir(parents=True)
    (snapshot / "kiss" / "locks" / "HYPE" / "windows-x86_64.yaml").write_bytes(HYPE_LOCK.read_bytes())
    assert handler._lock_for(ki).path == snapshot / "kiss" / "locks" / "HYPE" / "windows-x86_64.yaml"
    # Neither root: no lock, no exception.
    handler.library_root = tmp_path / "nowhere"
    handler.repo_root = tmp_path / "nowhere-either"
    assert handler._lock_for(ki) is None
    assert handler._lock_coverage(ki)["covered"] is False


# ------------------------------------------------------------ pin tool

def test_pin_tool_rewrites_only_the_python_block():
    import importlib.util
    spec = importlib.util.spec_from_file_location("lock_pin_python", ROOT / "tools" / "lock_pin_python.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    head = "kiss_lock_version: 1\nmodel: Demo\nproduct:\n  path: bin/demo.exe\n  sha256: 'a'\n"
    pins = ["numpy==2.4.6", "pandas==3.1.1"]
    appended = tool.rewrite_python_block(head, pins, "how")
    assert appended == head + "python:\n  requirements:\n  - numpy==2.4.6\n  - pandas==3.1.1\n  resolved_with: \"how\"\n"
    old = head + "python:\n  requirements:\n  - old==1\n  resolved_with: stale\n\nacceptance:\n  note: kept\n"
    replaced = tool.rewrite_python_block(old, pins, "how")
    assert "old==1" not in replaced and "stale" not in replaced
    assert replaced.startswith(head) and replaced.endswith("\nacceptance:\n  note: kept\n")
    assert "  - pandas==3.1.1\n" in replaced
    doc = __import__("yaml").safe_load(replaced)
    assert doc["python"]["requirements"] == pins and doc["acceptance"] == {"note": "kept"}
    assert tool.pin_table(ROOT)["numpy"].startswith("2.")
    assert "gdal" in tool.UNPINNABLE


# ------------------------------------------------------- library labels

from .test_gui_setup_jobs import ready  # noqa: E402,F401 - fixture: a handler with a Demo KI and workspace
from .test_setup_final_runtime import case  # noqa: E402,F401 - fixture the ready fixture builds on


def test_a_setup_job_paused_for_the_user_is_not_a_failed_verification(ready, monkeypatch):
    c = ready
    monkeypatch.setattr(gui.setup_jobs, "status", lambda *a, **k: {"state": "waiting_for_user", "model": c.ki.name})
    status = c.handler._software_status(c.ki)
    assert status["state"] == "setup" and status["label"] == "Needs you" and status["can_run"] is False
    assert status["primary_error"]["name"] == "setup-waiting"


def test_a_manual_lock_is_an_install_route_in_the_library(ready, monkeypatch):
    c = ready
    monkeypatch.setattr(gui.Handler, "_manifest_setup_kind", lambda self, ki: "manual")
    monkeypatch.setattr(gui.setup_jobs, "status", lambda *a, **k: None)
    monkeypatch.setattr(gui.Handler, "_lock_for", lambda self, ki: None)
    assert c.handler._status_for(c.ki)["label"] == "No installation lock for Windows" if ki_lock.host_platform() == "windows" else True
    manual = ki_lock.load(DNDC_LOCK)
    monkeypatch.setattr(gui.Handler, "_lock_for", lambda self, ki: manual)
    status = c.handler._status_for(c.ki)
    assert status["label"] == "Setup needed" and status["state"] == "manual"


# -------------------------------------------------------- base Python

def test_frozen_host_builds_workspaces_from_the_library_python_version(monkeypatch):
    """The first Desktop acceptance run (2026-11-28) built venvs from C:\Python313 and pip refused ANUGA's cp311 wheel."""
    from kiss_cli import install
    monkeypatch.delenv("KISS_PYTHON", raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(install.os, "name", "nt")
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if cmd[0] == "C:/launcher/py.exe" and cmd[1] == "-3.11":
            return 0, "ok C:/Pythons/Python311/python.exe\n"
        return 1, "No suitable Python"

    monkeypatch.setattr(install, "_run", fake_run)
    monkeypatch.setattr(install.shutil, "which", lambda name: "C:/launcher/py.exe" if name == "py" else ("C:/Python313/python3.exe" if name == "python3" else None))
    assert install.find_base_python() == "C:/Pythons/Python311/python.exe"
    assert calls[0][:2] == ["C:/launcher/py.exe", "-3.11"], "the library's version is asked for first"
    assert install.LOCK_PYTHON_VERSIONS[0] == "3.11"

    # Without a launcher the name search stays, 3.11 first, and the stray python3 is the last resort.
    monkeypatch.setattr(install.shutil, "which", lambda name: {"python3": "C:/Python313/python3.exe"}.get(name))
    monkeypatch.setattr(install, "_run", lambda cmd, **k: (0, "ok"))
    assert install.find_base_python() == "C:/Python313/python3.exe"
    monkeypatch.setenv("KISS_PYTHON", "D:/explicit/python.exe")
    assert install.find_base_python() == "D:/explicit/python.exe"


def test_frozen_host_resolves_the_bare_default_name_to_the_library_python(monkeypatch):
    """kiss.toml's default python is the bare 'python3'; on this machine PATH owns that alias with 3.13."""
    from kiss_cli import install
    monkeypatch.delenv("KISS_PYTHON", raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(install, "find_base_python", lambda: "C:/Pythons/Python311/python.exe")
    monkeypatch.setattr(install.shutil, "which", lambda name: "C:/Python313/python3.exe" if name == "python3" else None)
    assert install.runtime_python("python3") == "C:/Pythons/Python311/python.exe"
    # An explicit path or an explicit KISS_PYTHON is the user's choice and stays.
    monkeypatch.setattr(install.shutil, "which", lambda name: None)
    monkeypatch.setattr(install.Path, "is_file", lambda self: True)
    assert install.runtime_python("D:/chosen/python.exe") == "D:/chosen/python.exe"
    monkeypatch.setenv("KISS_PYTHON", "E:/env/python.exe")
    monkeypatch.setattr(install.shutil, "which", lambda name: "C:/Python313/python3.exe" if name == "python3" else None)
    assert install.runtime_python("python3") == "C:/Python313/python3.exe", "with KISS_PYTHON set the bare name keeps its old meaning; find_base_python honours KISS_PYTHON itself"


# ------------------------------------------------ host classes from the acceptance run

def test_verdict_classifies_an_annotated_preflight_path_by_its_path(tmp_path):
    """AquaCrop's preflight reports '<ki>/tools (20 manifest tools)'; the annotation is not a path."""
    from kiss_cli import install_verdict as iv
    live = tmp_path / "ki"
    (live / "tools").mkdir(parents=True)
    scratch = tmp_path / ".geoforge" / "preflight" / "abc" / "ki"
    (scratch / "tools").mkdir(parents=True)
    subjects = [{"kind": "data", "status": "pass", "subject": f"{scratch}/tools (20 manifest tools)", "critical": True},
                {"kind": "data", "status": "pass", "subject": f"{scratch}/missing (really absent)", "critical": True}]
    rows = iv.inspect_subjects(subjects, platform="windows", workspace=tmp_path, live_root=live,
                               evidence={"execution_root": str(scratch)})
    assert rows[0]["origin"] == "ki" and rows[0]["relative"] == "tools" and rows[0]["shipped"] is True
    assert rows[1]["origin"] == "ki" and rows[1]["shipped"] is False, "a genuinely absent path still reads unshipped"


def test_requirement_probe_accepts_an_import_name_for_a_differently_named_distribution():
    """COSIPY's manifest says `cosipy`; the wheel is `cosipymodel`. Here: `yaml` is provided by PyYAML."""
    import subprocess
    from kiss_cli.software_verification import _REQUIREMENT_PROBE
    ok = subprocess.run([sys.executable, "-I", "-c", _REQUIREMENT_PROBE, '["yaml", "pytest"]'], capture_output=True, text=True)
    assert ok.returncode == 0, ok.stdout + ok.stderr
    missing = subprocess.run([sys.executable, "-I", "-c", _REQUIREMENT_PROBE, '["no_such_distribution_xyz"]'], capture_output=True, text=True)
    assert missing.returncode == 1 and "no_such_distribution_xyz" in missing.stdout


def test_lock_route_does_not_demand_the_manifests_prose_system_dependencies():
    """CRHM's lock-route install stopped at 'c++ compiler, boost' the lock's toolchain already provides."""
    text = (ROOT / "kiss" / "kiss_cli" / "installer.py").read_text(encoding="utf-8")
    assert 'install.Step("system-deps", True, "provided by the lock\'s pinned toolchain") if lock is not None' in text
    assert "bootstrap_helpers" in text and "shared helpers re-projected for the lock's interpreter" in text


def test_software_lands_where_the_ki_preflight_looks(tmp_path):
    """CaMa-Flood's lock installed into binaries/CaMa_Flood while its preflight looks in binaries/cmf_v420_pkg."""
    from kiss_cli import install
    ki_root = tmp_path / "CaMa_Flood"
    ki_root.mkdir()
    (ki_root / "preflight_check.py").write_text(
        'CAMA_ROOT = "KISSPATH_BINARIES/cmf_v420_pkg"\nMAP = "KISSPATH_BINARIES/cmf_v420_pkg/map/glb_15min"\n', encoding="utf-8")
    ki = SimpleNamespace(name="CaMa_Flood", root=ki_root)
    assert install.install_dir_for(ki, SimpleNamespace(install_dir="")) == "cmf_v420_pkg"
    assert install.install_dir_for(ki, SimpleNamespace(install_dir="declared")) == "declared", "the manifest wins"
    coupled = tmp_path / "SUMMA"
    coupled.mkdir()
    (coupled / "preflight_check.py").write_text('A = "KISSPATH_BINARIES/mizuRoute/bin"\nB = "KISSPATH_BINARIES/summa/bin/summa.exe"\n', encoding="utf-8")
    assert install.install_dir_for(SimpleNamespace(name="SUMMA", root=coupled), SimpleNamespace(install_dir="")) == "summa"
    bare = tmp_path / "Plain"
    bare.mkdir()
    (bare / "preflight_check.py").write_text("print('no binaries path')\n", encoding="utf-8")
    assert install.install_dir_for(SimpleNamespace(name="Plain", root=bare), SimpleNamespace(install_dir="")) == "Plain"
    # The real library: every locked KI whose preflight names one binaries directory gets that directory.
    assert install.install_dir_for(SimpleNamespace(name="CaMa_Flood", root=ROOT / "models" / "CaMa_Flood"), SimpleNamespace(install_dir="")) == "cmf_v420_pkg"
    assert install.install_dir_for(SimpleNamespace(name="GLM", root=ROOT / "models" / "GLM"), SimpleNamespace(install_dir="glm")) == "glm"


def test_untouched_bootstrap_ki_copy_is_released_and_an_edited_one_kept(tmp_path, monkeypatch):
    # An environment lock rebinds the runtime after the workspace bootstrap projected the KI copy
    # for the provisional interpreter: an untouched copy may be projected again, an edited one never.
    monkeypatch.setenv("GEOFORGE_KI_GUARD_HOME", str(tmp_path / "guard"))
    for name in ("GEOFORGE_FLOW_KEYS", "GEOFORGE_FLOW_REGISTRY"):
        monkeypatch.setenv(name, str(tmp_path / name.lower()))
    live = tmp_path / "work" / "ki"
    live.mkdir(parents=True)
    (live / "SKILL.md").write_text("# demo" + chr(10), encoding="utf-8")
    ki_guard.enroll(live)
    assert ki_guard.is_managed(live)
    aside = ki_guard.release_untouched_projection(live)
    assert aside is not None and aside.is_dir() and not live.exists()
    assert not ki_guard.is_managed(live)
    assert (aside / "SKILL.md").read_text(encoding="utf-8") == "# demo" + chr(10)
    edited = tmp_path / "work2" / "ki"
    edited.mkdir(parents=True)
    (edited / "SKILL.md").write_text("# demo" + chr(10), encoding="utf-8")
    ki_guard.enroll(edited)
    (edited / "SKILL.md").write_text("# edited by the user" + chr(10), encoding="utf-8")
    assert ki_guard.release_untouched_projection(edited) is None
    assert edited.is_dir() and ki_guard.is_managed(edited)
