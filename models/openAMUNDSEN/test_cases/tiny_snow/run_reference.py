#!/usr/bin/env python3
"""Run openAMUNDSEN on a synthetic 5x5 alpine grid (100 m cells, 2000-2120 m) driven by
one station for 10 days (hourly, two snowfall events, then a warm spell with melt) and
check expected.json.

Foundation case for the openAMUNDSEN KI. The engine is the openamundsen package in the
Python interpreter that runs this script, so the engine check is the import: openamundsen
not importable -> exit 3. inputs/config.yml is the run configuration (openAMUNDSEN YAML
format), inputs/grids/dem_tiny_100.asc the DEM in the documented
<kind>_<domain>_<resolution>.asc naming, inputs/meteo/stations.csv + st1.csv the station
metadata and hourly forcing (temp K, precip kg m-2 per step, rel_hum %, sw_in W m-2,
wind_speed m s-1) in the documented CSV layout. Daily gridded output stays in memory;
the point time series is written by the engine to results/ as CSV.
Exit 0 PASS, 2 checks failed, 3 openamundsen missing."""
import argparse, json, os, shutil, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = json.loads((HERE / "expected.json").read_text())


def check(got, fails):
    dump = os.environ.get("REFERENCE_DUMP_JSON")
    if dump:
        Path(dump).write_text(json.dumps(got, indent=1))
    for c in EXP["numeric_checks"]:
        v = got.get(c["name"])
        if v is None or not abs(v - c["expected"]) <= c["tol"]:
            fails.append(f"{c['name']}: {v} vs {c['expected']} +/- {c['tol']}")
        else:
            print(f"  OK {c['name']}: {v:.8g}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--openamundsen-bin", help="interpreter that carries openamundsen (informational: "
                    "this script must be run by that interpreter)")
    a = ap.parse_args()
    eng = a.openamundsen_bin or os.environ.get("OPENAMUNDSEN_BIN") or sys.executable
    try:
        import importlib.metadata as md
        import numpy as np
        import openamundsen as oa
    except ImportError as e:
        print(f"MISSING DEPENDENCY: openamundsen not importable from {sys.executable} ({e}); "
              f"engine hint: {eng}. NOT run.", file=sys.stderr)
        return 3
    print(f"  engine: openamundsen {md.version('openamundsen')} in {sys.executable}")

    run = Path(tempfile.mkdtemp(prefix="openamundsen_tiny_"))
    cwd0 = os.getcwd()
    fails, got = [], {}
    try:
        shutil.copytree(HERE / "inputs", run, dirs_exist_ok=True)
        os.chdir(run)
        config = oa.read_config("config.yml")
        model = oa.OpenAmundsen(config)
        model.initialize()
        model.run()
        n = len(model.dates)
        print(f"  ran {n} hourly steps on {int(model.grid.roi.sum())} ROI cells")
        got["n_timesteps"] = float(n)
        got["roi_cells"] = float(model.grid.roi.sum())
        swe = np.asarray(model.state.snow.swe, dtype=float)
        got["swe_final_mean_kg_m2"] = float(np.nanmean(swe))
        got["swe_final_max_kg_m2"] = float(np.nanmax(swe))
        got["snow_depth_final_mean_m"] = float(np.nanmean(model.state.snow.depth))
        g = model.gridded_output.data  # daily grids kept in memory
        got["gridded_days"] = float(g.sizes["time"])
        got["precip_total_kg_m2"] = float(np.asarray(g["precip"]).sum())
        got["melt_total_kg_m2"] = float(np.asarray(g["melt"]).sum())
        got["runoff_total_kg_m2"] = float(np.asarray(g["runoff"]).sum())
        pts = sorted(Path("results").glob("point_*.csv"))
        if not pts:
            fails.append("engine wrote no results/point_*.csv time series")
        else:
            ts = np.genfromtxt(pts[0], delimiter=",", names=True, dtype=None, encoding="utf-8")
            got["point_rows"] = float(ts.shape[0])
            got["point_swe_max_kg_m2"] = float(np.nanmax(np.asarray(ts["swe"], dtype=float)))
            got["point_swe_final_kg_m2"] = float(np.asarray(ts["swe"], dtype=float)[-1])
            print(f"  OK {pts[0].name} has {ts.shape[0]} rows")
        check(got, fails)
    finally:
        os.chdir(cwd0)
        shutil.rmtree(run, ignore_errors=True)

    if fails:
        print("FAIL:", file=sys.stderr)
        for f in fails:
            print("  -", f, file=sys.stderr)
        return 2
    print("PASS: openAMUNDSEN tiny_snow reproduced the expected results.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
