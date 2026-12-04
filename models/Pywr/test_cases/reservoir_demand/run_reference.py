#!/usr/bin/env python3
"""Run a small Pywr water-allocation network (catchment -> reservoir -> demand + spill)
for January 2020 and check expected.json.

Foundation case for the Pywr KI. The engine is the pywr package in the Python
interpreter that runs this script, so the engine check is the import: pywr not
importable -> exit 3. inputs/model.json is the network (Pywr JSON format), inputs/inflow.csv
the daily inflow series. The reservoir (20 units) cannot carry the 10 units/day demand
through the dry spell, so the recorders show deficit, spill and an emptied store.
Exit 0 PASS, 2 checks failed, 3 pywr missing."""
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
    ap.add_argument("--pywr-bin", help="interpreter that carries pywr (informational: "
                    "this script must be run by that interpreter)")
    a = ap.parse_args()
    eng = a.pywr_bin or os.environ.get("PYWR_BIN") or sys.executable
    try:
        import importlib.metadata as md
        import numpy as np
        import pywr
        from pywr.model import Model
    except ImportError as e:
        print(f"MISSING DEPENDENCY: pywr not importable from {sys.executable} ({e}); "
              f"engine hint: {eng}. NOT run.", file=sys.stderr)
        return 3
    print(f"  engine: pywr {md.version('pywr')} in {sys.executable}")

    run = Path(tempfile.mkdtemp(prefix="pywr_reservoir_demand_"))
    cwd0 = os.getcwd()
    fails, got = [], {}
    try:
        shutil.copytree(HERE / "inputs", run, dirs_exist_ok=True)
        os.chdir(run)
        model = Model.load("model.json")
        print(f"  solver: {model.solver.name}")
        model.run()
        rec = model.recorders
        storage = np.asarray(rec["storage"].data, dtype=float)[:, 0]
        demand = np.asarray(rec["demand_flow"].data, dtype=float)[:, 0]
        # Pywr's own recorder table is the engine output; write it and read it back.
        rec["storage"].to_dataframe().to_csv("storage.csv")
        rows = [ln for ln in Path("storage.csv").read_text().splitlines() if ln.strip()]
        if not Path("storage.csv").is_file() or len(rows) < 2:
            fails.append("recorder output storage.csv missing or empty")
        else:
            print(f"  ran {len(rows) - 1} daily timesteps")
        got["n_timesteps"] = float(len(rows) - 1)
        got["storage_rows"] = float(storage.size)
        got["total_deficit"] = float(rec["demand_deficit"].aggregated_value())
        got["total_supplied"] = float(rec["demand_supplied"].aggregated_value())
        got["total_spill"] = float(rec["spill_total"].aggregated_value())
        got["final_storage"] = float(storage[-1])
        got["max_storage"] = float(storage.max())
        got["min_daily_supply"] = float(demand.min())
        inflow = np.genfromtxt("inflow.csv", delimiter=",", names=True)["flow"]
        initial = 15.0  # initial_volume in model.json
        got["water_balance_residual"] = float(
            inflow.sum() - got["total_supplied"] - got["total_spill"] - (storage[-1] - initial))
        check(got, fails)
    finally:
        os.chdir(cwd0)
        shutil.rmtree(run, ignore_errors=True)

    if fails:
        print("FAIL:", file=sys.stderr)
        for f in fails:
            print("  -", f, file=sys.stderr)
        return 2
    print("PASS: Pywr reservoir_demand reproduced the expected results.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
