#!/usr/bin/env python3
"""Run SuperflexPy's bundled Hymod unit (superflexpy.implementation.models.hymod) on one
synthetic year of daily precipitation and PET and check expected.json.

Foundation case for the SuperflexPy KI. The engine is the superflexpy package in the
Python interpreter that runs this script, so the engine check is the import: superflexpy
not importable -> exit 3. inputs/forcing.csv holds 365 days of P and PET [mm/day]; the
model structure and parameters are the ones the package itself defines in
superflexpy/implementation/models/hymod.py (upper zone, splitter, three linear channel
reservoirs, linear lower zone, implicit Euler with the Pegasus root finder).
Exit 0 PASS, 2 checks failed, 3 superflexpy missing."""
import argparse, json, os, shutil, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = json.loads((HERE / "expected.json").read_text())
ELEMENTS = ("uz", "cr1", "cr2", "cr3", "lz")
S0_TOTAL_MM = 50.0  # each of the five reservoirs starts at S0 = 10 mm in hymod.py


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
    ap.add_argument("--superflexpy-bin", help="interpreter that carries superflexpy (informational: "
                    "this script must be run by that interpreter)")
    a = ap.parse_args()
    eng = a.superflexpy_bin or os.environ.get("SUPERFLEXPY_BIN") or sys.executable
    try:
        import importlib.metadata as md
        import numpy as np
        import superflexpy
        from superflexpy.implementation.models.hymod import model
    except ImportError as e:
        print(f"MISSING DEPENDENCY: superflexpy not importable from {sys.executable} ({e}); "
              f"engine hint: {eng}. NOT run.", file=sys.stderr)
        return 3
    print(f"  engine: superflexpy {md.version('superflexpy')} in {sys.executable}")

    run = Path(tempfile.mkdtemp(prefix="superflexpy_hymod_"))
    cwd0 = os.getcwd()
    fails, got = [], {}
    try:
        shutil.copytree(HERE / "inputs", run, dirs_exist_ok=True)
        os.chdir(run)
        f = np.genfromtxt("forcing.csv", delimiter=",", names=True)
        P = np.asarray(f["P_mm"], dtype=float)
        PET = np.asarray(f["PET_mm"], dtype=float)
        model.set_timestep(1.0)
        model.set_input([P, PET])
        model.reset_states()
        Q = np.asarray(model.get_output()[0], dtype=float)
        np.savetxt("streamflow_mm.csv", Q, fmt="%.6f", header="Q_mm", comments="")
        if not Path("streamflow_mm.csv").is_file() or Q.size == 0:
            fails.append("no streamflow produced")
        else:
            print(f"  ran {Q.size} daily steps; streamflow written to streamflow_mm.csv")
        S_end = float(sum(model.get_internal(id=e, attribute="state_array")[-1, 0]
                          for e in ELEMENTS))
        got["n_days"] = float(Q.size)
        got["Q_sum_mm"] = float(Q.sum())
        got["Q_peak_mm"] = float(Q.max())
        got["Q_peak_day"] = float(Q.argmax() + 1)
        got["Q_min_mm"] = float(Q.min())
        got["storage_end_mm"] = S_end
        got["AET_mm"] = float(P.sum() - Q.sum() - (S_end - S0_TOTAL_MM))
        got["P_sum_mm"] = float(P.sum())
        got["PET_sum_mm"] = float(PET.sum())
        if not 0.0 <= got["AET_mm"] <= got["PET_sum_mm"]:
            fails.append(f"water balance: AET {got['AET_mm']} outside [0, PET sum {got['PET_sum_mm']}]")
        check(got, fails)
    finally:
        os.chdir(cwd0)
        shutil.rmtree(run, ignore_errors=True)

    if fails:
        print("FAIL:", file=sys.stderr)
        for f in fails:
            print("  -", f, file=sys.stderr)
        return 2
    print("PASS: SuperflexPy hymod_synthetic reproduced the expected results.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
