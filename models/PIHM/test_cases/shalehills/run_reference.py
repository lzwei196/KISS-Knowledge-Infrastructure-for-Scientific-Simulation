#!/usr/bin/env python3
"""Run MM-PIHM's official Flux-PIHM example ShaleHills (Shale Hills CZO, Pennsylvania; 535 triangular
elements, 20 river segments, Noah land-surface module) in a clean dir and check expected.json.
The shipped ShaleHills.para simulates 2008-10-20..2010-01-01 (about 1 s of wall time per model hour on
this build); inputs/ShaleHills/ShaleHills.para is a copy whose END line is moved to 2008-10-27 00:00
(7 days); every other input byte is the upstream file.
Foundation case for the PIHM KI. Exit 0 PASS, 2 checks failed, 3 flux-pihm binary missing."""
import argparse, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
HERE = Path(__file__).resolve().parent; EXP = json.loads((HERE / "expected.json").read_text())
_DEF = "KISSPATH_BINARIES/PIHM/source/repo/flux-pihm.exe"
EXE = ".exe" if os.name == "nt" else ""

def table(fp):
    """MM-PIHM ASCII output: one row per output step, quoted date then tab-separated values."""
    rows = [ln.rstrip("\r\n").split("\t") for ln in fp.read_text(errors="replace").splitlines() if ln.strip()]
    return [r[0].strip('"') for r in rows], np.array([[float(x) for x in r[1:]] for r in rows])

def observe(run, cp):
    out = run / "output" / "run"; obs = {}
    obs["completed"] = int("Simulation completed" in cp.stdout or cp.returncode == 0)
    rf = out / "ShaleHills.river.flx1.txt"
    if rf.is_file():
        dates, v = table(rf); obs["river_rows"] = len(dates); obs["river_segments"] = int(v.shape[1])
        obs["first_date"], obs["last_date"] = dates[0], dates[-1]
        obs["outlet_flow_day1"] = float(v[0, -1]); obs["outlet_flow_day7"] = float(v[-1, -1])
        obs["river_flow_max_day1"] = float(v[0].max()); obs["outlet_flow_mean"] = float(v[:, -1].mean())
    else:
        obs["river_rows"] = 0
    gw = out / "ShaleHills.gw.txt"
    if gw.is_file():
        dates, g = table(gw); obs["gw_rows"] = len(dates); obs["gw_elements"] = int(g.shape[1])
        obs["gw_mean_day7"] = float(g[-1].mean()); obs["gw_max_day7"] = float(g[-1].max())
    else:
        obs["gw_rows"] = 0
    obs["n_output_files"] = len(list(out.glob("ShaleHills.*.txt"))) if out.is_dir() else 0
    return obs

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--pihm-bin"); ap.add_argument("--dump", action="store_true")
    a = ap.parse_args()
    b = next((c for c in (a.pihm_bin, os.environ.get("PIHM_BIN"), os.environ.get("FLUX_PIHM_BIN"),
                          shutil.which("flux-pihm" + EXE), _DEF) if c and Path(c).exists()), None)
    if not b:
        print("MISSING DEPENDENCY: flux-pihm binary not found (set PIHM_BIN). NOT run.", file=sys.stderr); return 3
    run = Path(tempfile.mkdtemp(prefix="pihm_shalehills_"))
    shutil.copytree(HERE / "inputs", run / "input"); (run / "output").mkdir()
    try:
        cp = subprocess.run([str(Path(b).resolve()), "-o", "run", "ShaleHills"], cwd=run, stdin=subprocess.DEVNULL,
                            capture_output=True, text=True, timeout=600)
        obs = observe(run, cp)
    finally:
        shutil.rmtree(run, ignore_errors=True)
    if a.dump: print(json.dumps(obs, indent=2)); return 0
    fails = []
    if cp.returncode != 0: fails.append(f"flux-pihm exit code {cp.returncode}")
    for k in ("first_date", "last_date"):
        if obs.get(k) != EXP[k]: fails.append(f"{k}: {obs.get(k)} vs {EXP[k]}")
    for chk in EXP["numeric_checks"]:
        v = obs.get(chk["name"]); e = chk["expected"]; tol = chk.get("tol", 0)
        if v is None or v != v or abs(v - e) > tol: fails.append(f"{chk['name']}: {v} vs {e}+/-{tol}")
        else: print(f"  OK {chk['name']}: {v}")
    if fails:
        print("FAIL:", file=sys.stderr); [print("  -", f, file=sys.stderr) for f in fails]; return 2
    print("PASS: PIHM shalehills reproduced the expected results."); return 0

if __name__ == "__main__": raise SystemExit(main())
