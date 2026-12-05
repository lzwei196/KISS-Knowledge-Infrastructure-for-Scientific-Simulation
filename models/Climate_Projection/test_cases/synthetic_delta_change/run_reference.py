#!/usr/bin/env python3
"""Run the Climate_Projection delta-change pipeline (s2 then s3) on synthetic inputs and check expected.json.

Foundation case for the Climate_Projection KI. Climate_Projection is a data KI: the engine is
the xarray stack (xarray, numpy, pandas, cftime and a NetCDF backend, netCDF4 or scipy) inside
the interpreter that runs this script (the harness runs it with the workspace interpreter).
s1 (NEX-GDDP download / China extraction) needs the network or large archives and is NOT part
of this case; its output layout is supplied as small synthetic files instead
(inputs_generator.py, not run here, documents and rebuilds them).

The KI's own scripts are run, unmodified, with this interpreter and stdin closed:
  s2  tools/s2_compute_deltas/compute_climate_deltas.py
        HIST_DIR FUTURE_DIR SYNTH-ESM 245 synbasin 2005-2014 2041-2050 OUT_DIR
      -> monthly deltas (delta_pr ratio, delta_tasmax/delta_tasmin degC) for 9 basin cells
  s3  tools/s3_apply_deltas/apply_deltas_forcing.py
        FORCING_DIR DELTA_FILE GRID_NC OUT_DIR synbasin SYNTH-ESM 245 2043 2044
      -> projected 3-hourly forcing_1d files for 2043 (non-leap, Feb 29 of the 2004 baseline
         dropped) and 2044 (leap)
The tools are found relative to this file (KI layout: <ki>/test_cases/<case>/ -> <ki>/tools/).
inputs/ is copied to a fresh temp dir, all outputs are written there and the dir is removed.
The script reads the delta file and the projected forcing and compares the numbers with
expected.json.

Exit 0 PASS, 2 checks failed (or a tool failed), 3 engine missing (xarray stack not importable).
"""
import argparse, json, shutil, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[1] / "tools"
S2 = TOOLS / "s2_compute_deltas" / "compute_climate_deltas.py"
S3 = TOOLS / "s3_apply_deltas" / "apply_deltas_forcing.py"
MODEL, SCEN, BASIN = "SYNTH-ESM", "245", "synbasin"
REF, FUT = "2005-2014", "2041-2050"
TARGETS = (2043, 2044)
BASE_YEAR = 2004
VARS = ("temp", "prec", "pres", "srad", "lrad", "wind", "shum")
PASSTHROUGH = ("pres", "srad", "lrad", "wind", "shum")
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


def engine():
    """The xarray stack the tools need, or None (exit 3)."""
    try:
        import importlib.metadata as md
        import numpy, pandas, cftime, xarray  # noqa: F401
    except ImportError as e:
        print(f"MISSING DEPENDENCY: xarray stack not importable ({e}). NOT run.", file=sys.stderr)
        return None
    backends = []
    for mod in ("netCDF4", "scipy"):
        try:
            __import__(mod)
            backends.append(mod)
        except ImportError:
            pass
    if not backends:
        print("MISSING DEPENDENCY: no NetCDF backend (netCDF4 or scipy) importable. NOT run.",
              file=sys.stderr)
        return None
    return f"xarray {md.version('xarray')} (backends: {', '.join(backends)})"


def tool(script, args, cwd):
    """Run one KI tool with this interpreter; return (returncode, parsed JSON or None, tail)."""
    cp = subprocess.run([sys.executable, str(script), *map(str, args)], cwd=cwd,
                        stdin=subprocess.DEVNULL, capture_output=True, timeout=900,
                        env=_env())
    out = cp.stdout.decode("utf-8", "replace")
    err = cp.stderr.decode("utf-8", "replace")
    res = None
    lines = out.splitlines()
    for i, l in enumerate(lines):
        if l.strip() == "{":
            try:
                res = json.loads("\n".join(lines[i:]))
            except ValueError:
                pass
            break
    return cp.returncode, res, (err + out)[-1500:]


def _env():
    import os
    # the tools log non-ASCII characters; keep them from failing under a non-UTF-8 code page
    return dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1", PYTHONWARNINGS="ignore")


def read_series(folder, var, year):
    """Concatenate the 12 monthly files of one variable/year: (times, float64 array t x lat x lon)."""
    import numpy as np
    import xarray as xr
    times, vals = [], []
    for m in range(1, 13):
        f = folder / f"{var}_SYNTH_03hr_025deg_{year}{m:02d}_{BASIN}.nc"
        with xr.open_dataset(f) as ds:
            times.append(ds["time"].values)
            vals.append(ds[var].values.astype(np.float64))
    return np.concatenate(times), np.concatenate(vals)


def compute(work):
    """Run s2 and s3 in `work` and return {check name: value}."""
    import numpy as np
    import pandas as pd
    import xarray as xr
    inp = work / "inputs"
    shutil.copytree(HERE / "inputs", inp)
    got = {}

    rc, res, tail = tool(S2, [inp / "cmip6" / "historical", inp / "cmip6" / "ssp245", MODEL, SCEN,
                              BASIN, REF, FUT, work / "deltas"], work)
    if rc != 0 or not res or res.get("status") != "success":
        raise RuntimeError(f"s2 compute_climate_deltas.py rc={rc}: {tail}")
    delta_file = work / "deltas" / f"{MODEL}_{SCEN}_deltas_{BASIN}_{FUT}.nc"
    if not delta_file.is_file():
        raise RuntimeError(f"s2 did not write {delta_file.name}")
    print(f"  s2 compute_climate_deltas.py: ok, wrote {delta_file.name}")

    rc, res, tail = tool(S3, [inp / "forcing_1d", delta_file, inp / "grid" / f"basin_grid_{BASIN}.nc",
                              work / "projected", BASIN, MODEL, SCEN, *TARGETS], work)
    if rc != 0 or not res or res.get("status") != "success":
        raise RuntimeError(f"s3 apply_deltas_forcing.py rc={rc}: {tail}")
    print(f"  s3 apply_deltas_forcing.py: ok, {res.get('n_files')} projected files for "
          f"{TARGETS[0]}-{TARGETS[-1]}")
    got["s3_reported_files"] = float(res.get("n_files", -1))

    # --- s2 deltas: per variable, monthly means over the 9 basin cells -----------------------
    with xr.open_dataset(delta_file) as d:
        d = d.load()
    got["delta_cells"] = float(d.sizes["cell"])
    for v in ("delta_pr", "delta_tasmax", "delta_tasmin"):
        a = d[v].values.astype(np.float64)                     # (month, cell)
        for m in range(12):
            got[f"{v}_{MONTHS[m]}_cellmean"] = float(a[m].mean())
        got[f"{v}_annual_mean"] = float(a.mean())
        got[f"{v}_min"] = float(a.min())
        got[f"{v}_max"] = float(a.max())
    got["delta_pr_cell0_jan"] = float(d["delta_pr"].values[0, 0])   # PR_FLOOR case
    got["delta_pr_cell8_jul"] = float(d["delta_pr"].values[6, 8])   # clip-at-5 case

    # --- s3 projected forcing -----------------------------------------------------------------
    proj, base = work / "projected", inp / "forcing_1d"
    got["projected_files"] = float(len(list(proj.glob("*.nc"))))
    bt = {v: read_series(base, v, BASE_YEAR) for v in VARS}
    pt = {(v, y): read_series(proj, v, y) for v in VARS for y in TARGETS}
    scale = {"prec": 86400.0}                                   # report prec in mm/day
    for v in VARS:
        allv = np.concatenate([pt[(v, y)][1] for y in TARGETS]) * scale.get(v, 1.0)
        got[f"{v}_mean"] = float(allv.mean())
        got[f"{v}_min"] = float(allv.min())
        got[f"{v}_max"] = float(allv.max())
    bad_years = 0
    for y in TARGETS:
        t = pd.DatetimeIndex(pt[("temp", y)][0])
        got[f"steps_{y}"] = float(len(t))
        got[f"feb29_steps_{y}"] = float(((t.month == 2) & (t.day == 29)).sum())
        for v in VARS:
            bad_years += int((pd.DatetimeIndex(pt[(v, y)][0]).year != y).sum())
        got[f"temp_mean_{y}"] = float(pt[("temp", y)][1].mean())
        got[f"prec_mean_{y}"] = float(pt[("prec", y)][1].mean() * 86400.0)
    got["time_stamps_outside_target_year"] = float(bad_years)
    # 2044 (leap) reuses the whole 2004 baseline step by step: compare directly
    y = TARGETS[-1]
    dtemp = pt[("temp", y)][1] - bt["temp"][1]
    got[f"temp_shift_vs_baseline_{y}"] = float(dtemp.mean())
    got[f"prec_ratio_vs_baseline_{y}"] = float(pt[("prec", y)][1].sum() / bt["prec"][1].sum())
    got[f"passthrough_max_abs_diff_{y}"] = float(max(
        np.abs(pt[(v, y)][1] - bt[v][1]).max() for v in PASSTHROUGH))
    # eastern column (outside the basin mask) takes the delta of its western neighbour
    got[f"east_column_temp_shift_mismatch_{y}"] = float(np.abs(dtemp[:, :, 3] - dtemp[:, :, 2]).max())
    return got


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--climate_projection-bin", "--climate-projection-bin",
                    help="ignored: data KI, the interpreter running this script is the engine")
    ap.parse_known_args()
    exp = json.loads((HERE / "expected.json").read_text(encoding="utf-8"))
    eng = engine()
    if eng is None:
        return 3
    print(f"  engine: {eng} in {sys.executable}")
    for s in (S2, S3):
        if not s.is_file():
            print(f"FAIL: KI tool not found: tools/{s.parent.name}/{s.name}", file=sys.stderr)
            return 2
    work = Path(tempfile.mkdtemp(prefix="climproj_delta_"))
    fails, got = [], {}
    try:
        got = compute(work)
    except Exception as e:  # a tool failure is a FAIL, never a fake pass
        fails.append(f"pipeline failed: {type(e).__name__}: {e}")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if not fails:
        for c in exp["numeric_checks"]:
            v = got.get(c["name"])
            if v is None:
                fails.append(f"{c['name']}: not produced")
            elif abs(v - c["expected"]) > c["tol"]:
                fails.append(f"{c['name']}: {v:.10g} vs {c['expected']}+-{c['tol']}")
            else:
                print(f"  OK {c['name']}: {v:.10g}")
    if fails:
        print("FAIL:", file=sys.stderr)
        for f in fails:
            print("  -", f, file=sys.stderr)
        return 2
    print(f"PASS: Climate_Projection synthetic_delta_change reproduced the expected results "
          f"({len(exp['numeric_checks'])} checks).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
