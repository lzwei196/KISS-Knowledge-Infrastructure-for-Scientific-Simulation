#!/usr/bin/env python3
"""Run the NOAA-OWP TOPMODEL BMI sample (data/: Taegu Pyungkwang River catchment calibration data,
950 hourly steps, stand-alone mode) in a clean dir and check expected.json.
run_bmi reads ./data/topmod.run from its working directory and writes topmod.out and hyd.out.
Foundation case for the TOPMODEL KI. Exit 0 PASS, 2 checks failed, 3 run_bmi binary missing."""
import argparse, json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
HERE = Path(__file__).resolve().parent; EXP = json.loads((HERE / "expected.json").read_text())
_DEF = "KISSPATH_BINARIES/TOPMODEL/run_bmi.exe"
EXE = ".exe" if os.name == "nt" else ""

def observe(run, cp):
    obs = {}
    tm = run / "topmod.out"; hy = run / "hyd.out"
    txt = tm.read_text(errors="replace") if tm.is_file() else ""
    obs["topmod_out_complete"] = int("Water Balance for Subcatchment" in txt)
    m = re.search(r"NSE\s+([-\d.]+)", txt); obs["nse"] = float(m.group(1)) if m else float("nan")
    m = re.search(r"Mean Obs Q\s+([-\d.eE+]+)", txt); obs["mean_obs_q"] = float(m.group(1)) if m else float("nan")
    m = re.search(r"SUMP\s+SUMAE\s+SUMQ\s+SUMRZ\s+SUMUZ\s+SBAR\s+BAL\s*\n\s*([-\d.eE+]+)\s+([-\d.eE+]+)\s+([-\d.eE+]+)", txt)
    if m: obs["sum_precip"], obs["sum_ae"], obs["sum_q"] = float(m.group(1)), float(m.group(2)), float(m.group(3))
    if hy.is_file():
        d = np.array([[float(x) for x in ln.split()] for ln in hy.read_text(errors="replace").splitlines() if ln.strip()])
        obs["hyd_rows"] = int(d.shape[0]); obs["q_sim_peak"] = float(d[:, 2].max()); obs["q_sim_mean"] = float(d[:, 2].mean())
        obs["q_sim_last"] = float(d[-1, 2]); obs["q_obs_peak"] = float(d[:, 1].max())
    else:
        obs["hyd_rows"] = 0
    return obs

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--topmodel-bin"); ap.add_argument("--dump", action="store_true")
    a = ap.parse_args()
    b = next((c for c in (a.topmodel_bin, os.environ.get("TOPMODEL_BIN"), os.environ.get("RUN_BMI_BIN"),
                          shutil.which("run_bmi" + EXE), _DEF) if c and Path(c).exists()), None)
    if not b:
        print("MISSING DEPENDENCY: run_bmi binary not found (set TOPMODEL_BIN). NOT run.", file=sys.stderr); return 3
    run = Path(tempfile.mkdtemp(prefix="topmodel_taegu_"))
    shutil.copytree(HERE / "inputs" / "data", run / "data")
    try:
        cp = subprocess.run([str(Path(b).resolve())], cwd=run, stdin=subprocess.DEVNULL, capture_output=True,
                            text=True, timeout=300)
        obs = observe(run, cp)
    finally:
        shutil.rmtree(run, ignore_errors=True)
    if a.dump: print(json.dumps(obs, indent=2)); return 0
    fails = []
    if not obs["topmod_out_complete"]: fails.append(f"topmod.out has no water-balance block (rc={cp.returncode})")
    for chk in EXP["numeric_checks"]:
        v = obs.get(chk["name"]); e = chk["expected"]; tol = chk.get("tol", 0)
        if v is None or v != v or abs(v - e) > tol: fails.append(f"{chk['name']}: {v} vs {e}+/-{tol}")
        else: print(f"  OK {chk['name']}: {v}")
    if fails:
        print("FAIL:", file=sys.stderr); [print("  -", f, file=sys.stderr) for f in fails]; return 2
    print("PASS: TOPMODEL taegu reproduced the expected results."); return 0

if __name__ == "__main__": raise SystemExit(main())
