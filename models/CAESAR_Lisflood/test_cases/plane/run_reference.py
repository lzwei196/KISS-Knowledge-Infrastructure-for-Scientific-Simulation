#!/usr/bin/env python3
"""Run HAIL-CAESAR on a small synthetic catchment (a 40 x 30 cell, 10 m tilted plane with a central
V channel draining to the bottom edge; 80 mm of rain in two hours, 11 model hours, hydrology only)
in a clean dir and check expected.json. The HAIL-CAESAR archive ships parameter files only (its test
DEMs are not in the repository), so the DEM, rain series and parameter file were generated for this
case from the documented input formats (ASCII grid, mm/h per line, LSDCatchmentModel .params keys).
Foundation case for the CAESAR_Lisflood KI. Exit 0 PASS, 2 checks failed, 3 binary missing."""
import argparse, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
HERE = Path(__file__).resolve().parent; EXP = json.loads((HERE / "expected.json").read_text())
_DEF = "KISSPATH_BINARIES/CAESAR_Lisflood/bin/HAIL-CAESAR.exe"
EXE = ".exe" if os.name == "nt" else ""

def observe(run, cp):
    obs = {"finished": int("THE SIMULATION IS FINISHED" in cp.stdout)}
    ts = run / "plane_timeseries.dat"
    if ts.is_file():
        d = np.array([[float(x) for x in ln.split()] for ln in ts.read_text(errors="replace").splitlines() if ln.strip()])
        obs["timeseries_rows"] = int(d.shape[0]); q = d[:, 1]
        obs["q_peak_m3s"] = float(q.max()); obs["q_peak_hour"] = int(d[q.argmax(), 0]); obs["q_sum_m3s_h"] = float(q.sum())
        obs["q_last_m3s"] = float(q[-1]); obs["sediment_total"] = float(d[:, 4].sum())
    else:
        obs["timeseries_rows"] = 0
    for h in (180, 360, 540):
        f = run / f"WaterDepths{h}.asc"
        if f.is_file():
            a = np.loadtxt(f, skiprows=6); a = a[a > -9999]
            obs[f"depth{h}_max_m"] = float(a.max()); obs[f"depth{h}_wet_cells"] = int((a > 0.001).sum()); obs[f"depth{h}_sum_m"] = float(a.sum())
        else:
            obs[f"depth{h}_wet_cells"] = -1
    return obs

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--caesar-lisflood-bin"); ap.add_argument("--dump", action="store_true")
    a = ap.parse_args()
    b = next((c for c in (a.caesar_lisflood_bin, os.environ.get("CAESAR_LISFLOOD_BIN"), os.environ.get("HAIL_CAESAR_BIN"),
                          shutil.which("HAIL-CAESAR" + EXE), _DEF) if c and Path(c).exists()), None)
    if not b:
        print("MISSING DEPENDENCY: HAIL-CAESAR binary not found (set CAESAR_LISFLOOD_BIN). NOT run.", file=sys.stderr); return 3
    run = Path(tempfile.mkdtemp(prefix="hailcaesar_plane_"))
    for f in (HERE / "inputs").iterdir(): shutil.copy(f, run / f.name)
    try:
        cp = subprocess.run([str(Path(b).resolve()), "./", "plane.params"], cwd=run, stdin=subprocess.DEVNULL,
                            capture_output=True, text=True, timeout=300)
        obs = observe(run, cp)
    finally:
        shutil.rmtree(run, ignore_errors=True)
    if a.dump: print(json.dumps(obs, indent=2)); return 0
    fails = []
    if not obs["finished"]: fails.append(f"no 'THE SIMULATION IS FINISHED' on stdout (rc={cp.returncode})")
    for chk in EXP["numeric_checks"]:
        v = obs.get(chk["name"]); e = chk["expected"]; tol = chk.get("tol", 0)
        if v is None or v != v or abs(v - e) > tol: fails.append(f"{chk['name']}: {v} vs {e}+/-{tol}")
        else: print(f"  OK {chk['name']}: {v}")
    if fails:
        print("FAIL:", file=sys.stderr); [print("  -", f, file=sys.stderr) for f in fails]; return 2
    print("PASS: CAESAR_Lisflood plane reproduced the expected results."); return 0

if __name__ == "__main__": raise SystemExit(main())
