#!/usr/bin/env python3
"""Preflight check for the SimFire knowledge infrastructure."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener, getproxies, proxy_bypass


MODEL_ID = "SimFire"
KI_DIR = Path(__file__).resolve().parent
# The interpreter that carries simfire and the KI's imports: the configured
# KI Python environment (the Windows lock pins the whole closure into it).
MODEL_PYTHON = Path("KISSPATH_PYTHON_ENV/bin/python")
MTBS_SHAPEFILE = Path(
    "KISSPATH_OBS/fire_perimeters/mtbs/"
    "mtbs_perims/mtbs_perims_DD.shp"
)
TRIPLETS = KI_DIR / "diagnostics" / "triplets.yaml"
LFPS_URL = "https://lfps.usgs.gov/api/products"
LFPS_TIMEOUT = 30
# Extra proxy routes tried after "environment" and "direct". Override with a
# comma list in SIMFIRE_LFPS_PROXIES (an empty value disables extra proxies).
DEFAULT_LFPS_PROXIES = "http://127.0.0.1:7877,http://127.0.0.1:7897"
TOOLS = [
    KI_DIR / "tools" / "convert_landfire_to_simfire.py",
    KI_DIR / "tools" / "convert_wind_to_simfire.py",
    KI_DIR / "tools" / "derive_fire_environment.py",
    KI_DIR / "tools" / "mtbs_perimeter_to_grid.py",
    KI_DIR / "tools" / "run_simfire.py",
    KI_DIR / "tools" / "parse_simfire_output.py",
]

# simfire's layers._make_data() reads the LandFire raster with
# geotiff.GeoTiff(path, crs_code=4326).read(), which goes through
# tifffile.aszarr into zarr. The three packages must be a matching pair
# (tifffile<2025 with zarr 2.x, or tifffile 2025.x with zarr>=3,<3.2); any
# other pairing fails with the same misleading "zarr X < 3 is not supported"
# (diagnostics dt_024). The check below performs that exact read on a small
# two-band GeoTIFF written with rasterio, so it holds for whichever pair is
# installed instead of asserting one zarr version.
GEOTIFF_READ_CODE = """
import os, shutil, tempfile
import numpy as np
import rasterio
from rasterio.transform import from_origin
from geotiff import GeoTiff
work = tempfile.mkdtemp(prefix="simfire-preflight-")
try:
    path = os.path.join(work, "probe.tif")
    data = np.stack([np.arange(48, dtype=np.int16).reshape(6, 8), np.full((6, 8), 7, dtype=np.int16)])
    with rasterio.open(path, "w", driver="GTiff", height=6, width=8, count=2, dtype="int16",
                       crs="EPSG:4326", transform=from_origin(-120.0, 40.0, 0.01, 0.01)) as dst:
        dst.write(data)
    arr = np.array(GeoTiff(path, crs_code=4326).read())
    if arr.shape != (6, 8, 2) or not (arr[:, :, 0] == data[0]).all() or not (arr[:, :, 1] == data[1]).all():
        raise SystemExit("geotiff read returned shape %r with wrong values" % (arr.shape,))
    import tifffile, zarr
    print("tifffile", tifffile.__version__, "zarr", zarr.__version__)
finally:
    shutil.rmtree(work, ignore_errors=True)
"""
GEOTIFF_PAIR_FIX = (
    "install a tifffile/zarr pair geotiff 0.2.10 can read with: tifffile<2025 with zarr>=2.12,<3 "
    "and numcodecs<0.16 (upstream's own closure; the Windows lock pins tifffile 2023.8.12, zarr 2.12.0, "
    "numcodecs 0.15.2), or tifffile>=2025.1,<2026 with zarr>=3,<3.2"
)


checks: list[dict[str, object]] = []


def record(kind: str, subject: str, critical: bool, ok: bool, fix: str = "") -> bool:
    """Record and print one check in the KDT preflight report format."""
    if not ok and fix and "diagnostics/triplets.yaml" not in fix:
        fix = f"{fix}; check diagnostics/triplets.yaml for recovery"
    check = {
        "kind": kind,
        "subject": subject,
        "critical": critical,
        "status": "pass" if ok else "fail",
        "fix": "" if ok else fix,
    }
    checks.append(check)
    label = "OK" if ok else ("FAIL" if critical else "WARN")
    print(f"  {label:<5} {kind}: {subject}")
    if not ok and fix:
        print(f"        Fix: {fix}")
    return ok


def run_model_python(code: str, timeout: int = 20) -> subprocess.CompletedProcess[str]:
    """Run a short check inside the SimFire interpreter."""
    env = os.environ.copy()
    env.setdefault("SDL_VIDEODRIVER", "dummy")
    env.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    env["PYTHONNOUSERSITE"] = "1"
    return subprocess.run(
        [str(MODEL_PYTHON), "-c", code],
        cwd=str(KI_DIR),
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        check=False,
    )


def last_line(proc: subprocess.CompletedProcess[str], default: str) -> str:
    return (proc.stderr or proc.stdout).strip().splitlines()[-1:][0] if (proc.stderr or proc.stdout).strip() else default


def check_file(path: Path, label: str, *, critical: bool = True, executable: bool = False, fix: str = "") -> bool:
    subject = str(path)
    if executable:
        subject = os.path.realpath(path)
    if not path.is_file():
        return record("binary" if executable else "data", subject, critical, False, fix or f"restore missing file: {path}")
    if executable and not os.access(path, os.X_OK):
        return record("binary", subject, critical, False, f"make {path} executable")
    return record("binary" if executable else "data", subject, critical, True)


def check_python_starts() -> bool:
    realpath = os.path.realpath(MODEL_PYTHON)
    if not check_file(MODEL_PYTHON, "SimFire Python interpreter", critical=True, executable=True):
        return False
    try:
        proc = run_model_python(
            "import os, sys; "
            "print(sys.version.split()[0]); "
            "print(os.path.realpath(sys.executable))",
            timeout=10,
        )
    except Exception as exc:
        return record("run", realpath, True, False, f"make {MODEL_PYTHON} start cleanly: {exc}")
    if proc.returncode != 0:
        return record("run", realpath, True, False, f"make {MODEL_PYTHON} start cleanly: {last_line(proc, 'no output')}")
    return record("run", realpath, True, True)


def check_site_packages() -> bool:
    """The interpreter's own site-packages (asked, not assumed: layouts differ per platform)."""
    try:
        proc = run_model_python("import sysconfig; print(sysconfig.get_paths()['purelib'])", timeout=10)
    except Exception as exc:
        return record("data", "site-packages of the SimFire interpreter", True, False, f"make {MODEL_PYTHON} report sysconfig: {exc}")
    site = Path(proc.stdout.strip().splitlines()[-1]) if proc.returncode == 0 and proc.stdout.strip() else None
    if site is None or not site.is_dir():
        return record("data", "site-packages of the SimFire interpreter", True, False,
                      f"reinstall the SimFire Python environment for {MODEL_PYTHON}: {last_line(proc, 'no site-packages reported')}")
    try:
        next(site.iterdir())
    except StopIteration:
        return record("data", str(site), True, False, f"reinstall SimFire dependencies into {site}")
    return record("data", str(site), True, True)


def check_import(module: str, label: str, *, critical: bool = True) -> bool:
    del label
    try:
        proc = run_model_python(f"__import__({module!r})", timeout=60)
    except Exception as exc:
        return record("import", module, critical, False, f"install/fix {module} for {MODEL_PYTHON}: {exc}")
    if proc.returncode == 0:
        return record("import", module, critical, True)
    package = module.split(".")[0]
    return record(
        "import",
        module,
        critical,
        False,
        f"check diagnostics/triplets.yaml, then install/fix {package} for {MODEL_PYTHON}: {last_line(proc, 'import failed')}",
    )


def check_geotiff_read() -> bool:
    """LandFire rasters are read through geotiff -> tifffile.aszarr -> zarr; do that read once."""
    subject = "geotiff.GeoTiff(...).read() round trip (tifffile.aszarr + zarr pairing, dt_024)"
    try:
        proc = run_model_python(GEOTIFF_READ_CODE, timeout=120)
    except Exception as exc:
        return record("run", subject, True, False, f"{GEOTIFF_PAIR_FIX}: {exc}")
    if proc.returncode == 0:
        versions = proc.stdout.strip().splitlines()[-1:] or [""]
        return record("run", f"{subject}: {versions[0]}".rstrip(": "), True, True)
    return record("run", subject, True, False,
                  f"check diagnostics/triplets.yaml (dt_024), then {GEOTIFF_PAIR_FIX} ({last_line(proc, 'geotiff read failed')})")


def check_tools_compile() -> bool:
    missing = [str(path.relative_to(KI_DIR)) for path in TOOLS if not path.is_file()]
    if missing:
        return record("data", "tools/*.py", True, False, f"restore missing tool files: {', '.join(missing)}")
    try:
        proc = subprocess.run(
            [str(MODEL_PYTHON), "-m", "py_compile", *map(str, TOOLS)],
            cwd=str(KI_DIR),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=60,
            check=False,
        )
    except Exception as exc:
        return record("run", "tools/*.py py_compile", True, False, f"fix tool syntax/import-time setup: {exc}")
    if proc.returncode == 0:
        return record("run", "tools/*.py py_compile", True, True)
    return record("run", "tools/*.py py_compile", True, False,
                  f"fix tool syntax; see diagnostics/triplets.yaml: {last_line(proc, 'py_compile failed')}")


def _lfps_routes() -> list[tuple[str, dict[str, str] | None]]:
    """Routes to try: (label, proxies). proxies=None means use the environment."""
    def norm(url: str) -> str:
        return url.strip().rstrip("/")

    # If NO_PROXY covers the host, urllib connects directly even through an
    # explicit ProxyHandler, so every route is effectively direct.
    bypass = bool(proxy_bypass("lfps.usgs.gov"))
    env_proxy = "" if bypass else norm(getproxies().get("https", ""))
    routes: list[tuple[str, dict[str, str] | None]] = [
        (f"environment (proxy {env_proxy})" if env_proxy else "environment (no proxy)", None)
    ]
    seen = {env_proxy}
    if "" not in seen:
        routes.append(("direct (no proxy)", {}))
        seen.add("")
    extra = os.environ.get("SIMFIRE_LFPS_PROXIES", DEFAULT_LFPS_PROXIES)
    for proxy in (norm(p) for p in extra.split(",")):
        effective = "" if bypass else proxy
        if proxy and effective not in seen:
            routes.append((f"proxy {proxy}", {"http": proxy, "https": proxy}))
            seen.add(proxy)
    return routes


def _try_lfps_route(proxies: dict[str, str] | None) -> str:
    """Return '' on success (JSON with a non-empty products list), else the error."""
    opener = build_opener() if proxies is None else build_opener(ProxyHandler(proxies))
    request = Request(LFPS_URL, headers={"User-Agent": "KDT SimFire preflight"})
    try:
        with opener.open(request, timeout=LFPS_TIMEOUT) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:  # network, HTTP, SSL, JSON errors
        return f"{type(exc).__name__}: {exc}"
    products = payload.get("products") if isinstance(payload, dict) else None
    if not isinstance(products, list) or not products:
        return "reply had no non-empty 'products' list"
    return ""


def check_lfps() -> bool:
    """LFPS catalog reachability. Non-critical: LFPS is only needed to download
    LANDFIRE data for new sites; the engine and runs on local data do not need it."""
    failures: list[str] = []
    for label, proxies in _lfps_routes():
        error = _try_lfps_route(proxies)
        if not error:
            subject = f"{LFPS_URL} reachable via {label}"
            if failures:
                subject += f" (failed first: {'; '.join(failures)}; downloads must use the working route)"
            return record("network", subject, False, True)
        failures.append(f"{label}: {error}")
    return record(
        "network",
        f"{LFPS_URL} not reachable on any route",
        False,
        False,
        "LandFire Product Service (LFPS) could not be reached, so LANDFIRE data for new sites cannot be "
        "downloaded right now; the SimFire engine and runs on local data are not blocked. Tried: "
        + " | ".join(failures),
    )


def emit_report(model_id: str, report_checks: list[dict[str, object]]) -> None:
    print("PREFLIGHT_REPORT=" + json.dumps({"model_id": model_id, "checks": report_checks}, sort_keys=True))
    failed_critical = any(c["status"] != "pass" and c.get("critical") for c in report_checks)
    sys.exit(1 if failed_critical else 0)


def main() -> None:
    print(f"{' PREFLIGHT: SimFire ':=^60}")
    print()

    if check_python_starts():
        check_site_packages()

        # The engine and the imports the stage tools make at run time.
        check_import("simfire.sim.simulation", "SimFire package (imports pygame, noise, pkg_resources)", critical=True)
        check_import("numpy", "NumPy", critical=True)
        check_import("rasterio", "rasterio (LandFire georeferencing)", critical=True)
        check_import("xarray", "xarray (ki_tools_common import chain)", critical=True)
        check_import("geopandas", "geopandas (MTBS perimeters)", critical=True)
        check_import("requests", "requests (LandFire/LFPS access)", critical=True)
        check_import("landfire", "landfire (LFPS product client, s2)", critical=True)
        check_import("geotiff", "geotiff (LandFire raster reader, s2)", critical=True)
        check_import("geopy", "geopy (AOI geodesics, s2)", critical=True)
        check_import("pyproj", "pyproj (MTBS perimeter reprojection)", critical=True)
        check_import("pandas", "pandas (wind forcing tables, s3)", critical=True)
        check_import("yaml", "PyYAML (SimFire configs, s4)", critical=True)
        check_import("h5py", "h5py (SimFire HDF5 output, s5)", critical=True)
        check_import("matplotlib", "matplotlib (burn-scar figures, s5)", critical=False)
        check_geotiff_read()
    else:
        record("import", "simfire.sim.simulation", True, False,
               f"the SimFire interpreter {MODEL_PYTHON} does not start; nothing could be imported")

    # Observation data for validation only (mtbs_perimeter_to_grid.py); the
    # engine, LandFire terrain and wind stages do not need it.
    check_file(
        MTBS_SHAPEFILE, "MTBS fire perimeters", critical=False,
        fix="download the MTBS burned-area perimeter shapefile (mtbs_perims_DD) from the MTBS direct-download "
            f"page into {MTBS_SHAPEFILE.parent}; needed only to validate a run against an observed perimeter",
    )
    check_file(TRIPLETS, "diagnostic triplets", critical=False)
    check_tools_compile()
    check_lfps()

    passed = sum(1 for c in checks if c["status"] == "pass")
    failed = len(checks) - passed
    print(f"\n  Results: {passed} passed, {failed} failed")
    if any(c["status"] != "pass" and c.get("critical") for c in checks):
        print("  STATUS: PREFLIGHT FAILED - fix blockers above before running SimFire")
    else:
        print("  STATUS: PREFLIGHT PASSED - safe to proceed with SimFire execution")
    emit_report(MODEL_ID, checks)


if __name__ == "__main__":
    main()
