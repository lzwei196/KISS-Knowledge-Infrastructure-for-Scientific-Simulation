#!/usr/bin/env python3
"""Run a one-subbasin HydroCNHS model (GWLF rainfall-runoff + Lohmann routing at the
gauged outlet) over two synthetic years and check expected.json.

Foundation case for the HydroCNHS KI. The engine is the hydrocnhs package in the Python
interpreter that runs this script, so the engine check is the import: hydrocnhs not
importable -> exit 3. inputs/model.yaml is the model file (written with
hydrocnhs.ModelBuilder, see README), inputs/forcing.csv the daily temperature [degC]
and precipitation [cm] for subbasin Sub1 (5000 ha, 45 N), 2001-01-01 to 2002-12-31.
PET is computed by the engine (Hamon).
Exit 0 PASS, 2 checks failed, 3 hydrocnhs missing."""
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
    ap.add_argument("--hydrocnhs-bin", help="interpreter that carries hydrocnhs (informational: "
                    "this script must be run by that interpreter)")
    a = ap.parse_args()
    eng = a.hydrocnhs_bin or os.environ.get("HYDROCNHS_BIN") or sys.executable
    try:
        import importlib.metadata as md
        import numpy as np
        import hydrocnhs
    except ImportError as e:
        print(f"MISSING DEPENDENCY: hydrocnhs not importable from {sys.executable} ({e}); "
              f"engine hint: {eng}. NOT run.", file=sys.stderr)
        return 3
    print(f"  engine: hydrocnhs {md.version('hydrocnhs')} in {sys.executable}")

    run = Path(tempfile.mkdtemp(prefix="hydrocnhs_gwlf_"))
    cwd0 = os.getcwd()
    fails, got = [], {}
    try:
        shutil.copytree(HERE / "inputs", run, dirs_exist_ok=True)
        os.chdir(run)
        forcing = np.genfromtxt("forcing.csv", delimiter=",", names=True,
                                dtype=None, encoding="utf-8")
        temp = np.asarray(forcing["temp_degC"], dtype=float)
        prec = np.asarray(forcing["prec_cm"], dtype=float)
        model = hydrocnhs.Model("model.yaml", "gwlf_one_subbasin")
        Q = model.run({"Sub1": temp}, {"Sub1": prec})
        if "Sub1" not in Q:
            fails.append("engine returned no streamflow for outlet Sub1")
        else:
            q = np.asarray(Q["Sub1"], dtype=float)
            np.savetxt("streamflow_Sub1_cms.csv", q, fmt="%.6f", header="Q_cms", comments="")
            print(f"  ran {q.size} daily steps; streamflow written to streamflow_Sub1_cms.csv")
            got["n_days"] = float(q.size)
            got["Q_sum_cms"] = float(q.sum())
            got["Q_mean_cms"] = float(q.mean())
            got["Q_peak_cms"] = float(q.max())
            got["Q_peak_day_index"] = float(q.argmax())
            got["Q_min_cms"] = float(q.min())
            got["n_days_with_flow"] = float((q > 0).sum())
            got["precip_sum_cm"] = float(prec.sum())
        check(got, fails)
    finally:
        os.chdir(cwd0)
        shutil.rmtree(run, ignore_errors=True)

    if fails:
        print("FAIL:", file=sys.stderr)
        for f in fails:
            print("  -", f, file=sys.stderr)
        return 2
    print("PASS: HydroCNHS gwlf_one_subbasin reproduced the expected results.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
