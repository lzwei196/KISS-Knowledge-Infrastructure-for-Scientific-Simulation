"""Stage 8 batch 4: KI contracts read honestly on Windows.

Repaired preflights resolve the Windows product the lock places (or run the
Windows program natively instead of through Wine); models with no Windows build
upstream are declared unsupported by the library rather than inferred from
Linux-isms in their scripts.
"""
import os
import py_compile
import re
from pathlib import Path

import pytest
import yaml

from kiss_cli import ki_platform_lint as lint

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "models"

REPAIRED_FOR_LOCKS = ["GLM", "SNOWPACK", "TRIGRS", "TOPMODEL", "EF5", "MONICA", "PHREEQC", "OpenGeoSys", "Ribasim", "PRMS", "GSFLOW", "PorePy", "pyBadlands", "LISFLOOD", "PCR_GLOBWB_2", "PyAEZ", "CWatM", "VIC", "HexWatershed", "CaMa_Flood", "DNDC", "DayCent", "KINEROS2", "VELMA", "HEC_HMS", "WASP"]
REPAIRED_NATIVE_WINDOWS = ["RZWQM2", "APEX", "EPIC", "DLBreach", "LDNDC", "OpenHydroQual"]
DECLARED = ["CLM5___CTSM", "COAWST", "Elmer_Ice", "ISSM", "MOM6", "Noah_MP", "PFLOTRAN", "WRF_Hydro", "icepack", "mizuRoute"]


def _verdict(model):
    root = MODELS / model
    meta = yaml.safe_load((root / "knowledge_infrastructure.yaml").read_text(encoding="utf-8")) or {}
    return lint.verdict(root, "windows", name=model, meta=meta.get("package") or meta,
                        legacy_manifest=ROOT / "kiss" / "manifests" / f"{model}.yaml")


@pytest.mark.parametrize("model", REPAIRED_FOR_LOCKS + REPAIRED_NATIVE_WINDOWS)
def test_repaired_preflight_is_platform_aware_and_not_blocked_on_windows(model):
    preflight = MODELS / model / "preflight_check.py"
    text = preflight.read_bytes().decode("utf-8")
    assert text.count("\n") == text.count("\r\n"), "KI preflights are CRLF files; the repair kept that"
    py_compile.compile(str(preflight), doraise=True)
    assert re.search(r"^import os\b", text, re.M), "the Windows branch needs os.name"
    assert 'os.name == "nt"' in text or 'os.name != "nt"' in text
    v = _verdict(model)
    assert v.status != "unsupported", [f"L{f.line}:{f.code} {f.detail[:80]}" for f in v.blocking]


@pytest.mark.parametrize("model, product", [
    ("GLM", "KISSPATH_BINARIES/glm/bin/glm.exe"),
    ("SNOWPACK", "KISSPATH_BINARIES/SNOWPACK/bin/snowpack.exe"),
    ("TRIGRS", "KISSPATH_BINARIES/TRIGRS/src/TRIGRS/trg.exe"),
    ("EF5", "KISSPATH_BINARIES/EF5/bin/ef5.exe"),
    ("MONICA", "KISSPATH_BINARIES/MONICA/bin/monica-run.exe"),
    ("PHREEQC", "KISSPATH_BINARIES/PHREEQC/phreeqc/phreeqc.exe"),
    ("OpenGeoSys", "KISSPATH_PYTHON_ENV/Scripts/ogs.exe"),
    ("Ribasim", "KISSPATH_BINARIES/Ribasim/bin/ribasim.exe"),
    ("PRMS", "KISSPATH_BINARIES/PRMS/bin/prms.exe"),
    ("GSFLOW", "KISSPATH_BINARIES/GSFLOW/bin/gsflow.exe"),
    ("PorePy", "KISSPATH_PYTHON_ENV/Scripts/python.exe"),
    ("pyBadlands", "KISSPATH_PYTHON_ENV/Scripts/python.exe"),
    ("LISFLOOD", "KISSPATH_BINARIES/LISFLOOD/env/Scripts/lisflood.exe"),
    ("PCR_GLOBWB_2", "KISSPATH_BINARIES/PCR_GLOBWB_2/source/repo/model"),
    ("PyAEZ", "KISSPATH_BINARIES/PyAEZ/source/pyaez-src"),
    ("CWatM", "KISSPATH_BINARIES/CWatM/source/repo"),
    ("VIC", "KISSPATH_BINARIES/VIC-5.1.0/vic/drivers/classic/vic_classic.exe"),
    ("HexWatershed", "KISSPATH_BINARIES/HexWatershed/build/hexwatershed.exe"),
    ("CaMa_Flood", "MAIN_cmf.exe"),
    ("DNDC", "KISSPATH_BINARIES/DNDC/DNDC95.exe"),
    ("RZWQM2", "KISSPATH_BINARIES/rzwqm2/RZWQMrelease.exe"),
    ("DayCent", "DDcentEVI_rev491.exe"),
    ("VELMA", "KISSPATH_BINARIES/VELMA/jre/bin/java.exe"),
    ("HEC_HMS", "jre/bin/java.exe"),  # engine root KISSPATH_BINARIES/HEC_HMS; the preflight checks the package files under it
    ("WASP", "wasp/bin/waspccli.exe"),  # engine root KISSPATH_BINARIES/WASP/WASP8 (native, no Wine)
    # CAMA_ROOT = KISSPATH_BINARIES/cmf_v420_pkg; the executable name is chosen per platform
])
def test_repaired_preflight_names_the_locked_windows_product(model, product):
    """The path the preflight checks on Windows is the one the lock installs (prefix = binaries/<model>)."""
    text = (MODELS / model / "preflight_check.py").read_text(encoding="utf-8")
    assert product in text
    lock = yaml.safe_load((ROOT / "kiss" / "locks" / model / "windows-x86_64.yaml").read_text(encoding="utf-8"))
    if lock["product"].get("kind") != "package":
        assert product.endswith(lock["product"]["path"].split("/")[-1])


def test_topmodel_product_has_the_windows_suffix():
    text = (MODELS / "TOPMODEL" / "preflight_check.py").read_text(encoding="utf-8")
    assert '"run_bmi.exe" if os.name == "nt" else "run_bmi"' in text


@pytest.mark.parametrize("model", DECLARED)
def test_declared_models_are_unsupported_on_windows_by_declaration(model):
    v = _verdict(model)
    assert v.status == "unsupported"
    codes = {f.code for f in v.blocking}
    assert "declared-unsupported" in codes
    text = lint.explain(v)
    assert "declared unsupported on Windows by the library" in text and "\\" not in text


def test_declaration_file_lists_only_models_without_a_windows_lock():
    doc = yaml.safe_load((ROOT / "kiss" / "platform_support.yaml").read_text(encoding="utf-8"))
    assert doc["version"] == 1
    for model, entry in doc["unsupported"]["windows"].items():
        assert (MODELS / model).is_dir(), model
        assert entry["reason"]
        assert not (ROOT / "kiss" / "locks" / model / "windows-x86_64.yaml").exists(), f"{model} has a lock"


def test_declaration_outranks_a_recorded_pass_and_is_scoped_to_the_platform(tmp_path):
    library = tmp_path / "lib"
    root = library / "models" / "Demo"
    root.mkdir(parents=True)
    (root / "preflight_check.py").write_text('import sys\nprint("ok")\n', encoding="utf-8")
    (root / "docs").mkdir()
    (root / "docs" / "install.windows.md").write_text("Latest recorded attempt: **installed** (2026-09-05).\n", encoding="utf-8")
    (library / "kiss").mkdir()
    (library / "kiss" / "platform_support.yaml").write_text(yaml.safe_dump({
        "version": 1, "unsupported": {"windows": {"Demo": {"reason": "MPI-only upstream"}}}}), encoding="utf-8")
    windows = lint.verdict(root, "windows", name="Demo")
    assert windows.status == "unsupported" and windows.blocking[0].code == "declared-unsupported"
    assert "MPI-only upstream" in windows.blocking[0].detail
    assert lint.verdict(root, "linux", name="Demo").status != "unsupported"
    assert lint.declared_unsupported(root, "windows") == "MPI-only upstream"
    # A KI outside a <library>/models layout has no declaration file to read.
    other = tmp_path / "elsewhere" / "Demo"
    other.mkdir(parents=True)
    assert lint.support_file(other) is None and lint.declared_unsupported(other, "windows") is None
    # Removing the declaration restores the ordinary reading (the cache key stamps the file).
    (library / "kiss" / "platform_support.yaml").unlink()
    assert lint.verdict(root, "windows", name="Demo").status != "unsupported"
