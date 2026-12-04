#!/usr/bin/env python3
"""Run GEOtop's official 1D test case ColdelaPorte (Col de Porte snow site, French Alps; one day of
hourly forcing, 1-D energy and water balance, 12 soil layers) in a clean dir and check expected.json.
Foundation case for the GEOtop KI. Exit 0 PASS, 2 checks failed, 3 geotop binary missing."""
import argparse, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
HERE = Path(__file__).resolve().parent; EXP = json.loads((HERE / "expected.json").read_text())
_DEF = "KISSPATH_BINARIES/GEOtop/source/repo/build/geotop.exe"
EXE = ".exe" if os.name == "nt" else ""

def rows(fp):
    return [ln.split(",") for ln in fp.read_text(errors="replace").splitlines()[1:] if ln.strip()]

def observe(run, cp):
    obs = {"successful_run_file": int((run / "_SUCCESSFUL_RUN").is_file()),
           "end_of_simulation": int("End of simulation!" in cp.stdout)}
    tabs = run / "output-tabs"
    g = tabs / "ground0001.txt"
    if g.is_file():
        d = rows(g); obs["ground_rows"] = len(d)
        last = [float(x) for x in d[-1][6:9]]
        obs["ground_last_date"] = d[-1][0]
        obs["soil_temp_100mm_final"], obs["soil_temp_200mm_final"], obs["soil_temp_500mm_final"] = last
        t100 = np.array([float(r[6]) for r in d]); obs["soil_temp_100mm_max"] = float(t100.max())
    else:
        obs["ground_rows"] = 0
    s = tabs / "surface0001.txt"
    if s.is_file():
        d = rows(s); hdr = s.read_text(errors="replace").splitlines()[0].split(",")
        obs["surface_rows"] = len(d)
        ci = hdr.index("Tsurface[C]"); ts = np.array([float(r[ci]) for r in d])
        obs["tsurface_max"] = float(ts.max()); obs["tsurface_final"] = float(ts[-1])
    else:
        obs["surface_rows"] = 0
    q = tabs / "discharge.txt"
    obs["discharge_rows"] = len(rows(q)) if q.is_file() else 0
    return obs

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--geotop-bin"); ap.add_argument("--dump", action="store_true")
    a = ap.parse_args()
    b = next((c for c in (a.geotop_bin, os.environ.get("GEOTOP_BIN"), shutil.which("geotop" + EXE), _DEF)
              if c and Path(c).exists()), None)
    if not b:
        print("MISSING DEPENDENCY: geotop binary not found (set GEOTOP_BIN). NOT run.", file=sys.stderr); return 3
    run = Path(tempfile.mkdtemp(prefix="geotop_cdp_"))
    shutil.copy(HERE / "inputs" / "geotop.inpts", run / "geotop.inpts")
    shutil.copytree(HERE / "inputs" / "meteo", run / "meteo"); (run / "output-tabs").mkdir()
    try:
        cp = subprocess.run([str(Path(b).resolve()), "."], cwd=run, stdin=subprocess.DEVNULL, capture_output=True,
                            text=True, timeout=300)
        obs = observe(run, cp)
    finally:
        shutil.rmtree(run, ignore_errors=True)
    if a.dump: print(json.dumps(obs, indent=2)); return 0
    fails = []
    if not obs["successful_run_file"]: fails.append(f"_SUCCESSFUL_RUN not written (rc={cp.returncode})")
    if obs.get("ground_last_date") != EXP["ground_last_date"]: fails.append(f"ground_last_date: {obs.get('ground_last_date')} vs {EXP['ground_last_date']}")
    for chk in EXP["numeric_checks"]:
        v = obs.get(chk["name"]); e = chk["expected"]; tol = chk.get("tol", 0)
        if v is None or v != v or abs(v - e) > tol: fails.append(f"{chk['name']}: {v} vs {e}+/-{tol}")
        else: print(f"  OK {chk['name']}: {v}")
    if fails:
        print("FAIL:", file=sys.stderr); [print("  -", f, file=sys.stderr) for f in fails]; return 2
    print("PASS: GEOtop coldelaporte reproduced the expected results."); return 0

if __name__ == "__main__": raise SystemExit(main())
