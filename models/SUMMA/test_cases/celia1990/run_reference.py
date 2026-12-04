#!/usr/bin/env python3
"""Run SUMMA's official celia1990 synthetic test case (Celia et al. 1990 infiltration into a 1-D soil
column, 120 half-hourly steps) in a clean dir and check expected.json. Foundation case for the SUMMA KI.
Exit 0 PASS, 2 checks failed, 3 summa binary (or the netCDF4 reader) missing."""
import argparse, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
HERE=Path(__file__).resolve().parent; EXP=json.loads((HERE/"expected.json").read_text(encoding="utf-8"))
_DEF="KISSPATH_BINARIES/summa/bin/summa"
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--summa-bin"); a=ap.parse_args()
    cands=(a.summa_bin, os.environ.get("SUMMA_BIN"), shutil.which("summa"), shutil.which("summa.exe"), _DEF)
    b=next((c for c in cands if c and Path(c).is_file()), None)
    if not b: print("MISSING DEPENDENCY: summa binary not found (set SUMMA_BIN). NOT run.", file=sys.stderr); return 3
    try:
        import netCDF4
    except ImportError:
        print("MISSING DEPENDENCY: netCDF4 (Python) is needed to read SUMMA output. NOT run.", file=sys.stderr); return 3
    run=Path(tempfile.mkdtemp(prefix="summa_celia1990_"))
    try:
        shutil.copy(HERE/"inputs"/EXP["file_manager"], run/EXP["file_manager"])
        shutil.copytree(HERE/"inputs"/"settings", run/"settings"); shutil.copytree(HERE/"inputs"/"forcing", run/"forcing")
        (run/"output").mkdir()
        try:
            cp=subprocess.run([str(Path(b).resolve()), "-p", "never", "-s", EXP["suffix"], "-m", EXP["file_manager"]], cwd=run,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=600)
        except subprocess.TimeoutExpired:
            print("FAIL:\n  - SUMMA did not finish within 600 s", file=sys.stderr); return 2
        fails=[]
        if EXP["stdout_contains"] not in cp.stdout: fails.append(f"no '{EXP['stdout_contains']}' on stdout (rc={cp.returncode})")
        out=run/EXP["output_file"]
        if not out.is_file(): fails.append(f"{EXP['output_file']} missing")
        else:
            ds=netCDF4.Dataset(out)
            nt=len(ds.dimensions["time"])
            if nt!=EXP["time_steps"]: fails.append(f"time steps: {nt} vs {EXP['time_steps']}")
            else: print(f"  OK time_steps: {nt}")
            nsoil=int(np.asarray(ds.variables["nSoil"][:]).ravel()[-1])
            if nsoil!=EXP["n_soil_layers"]: fails.append(f"nSoil: {nsoil} vs {EXP['n_soil_layers']}")
            liq=np.asarray(ds.variables["mLayerVolFracLiq"][-1]).ravel()[:nsoil]
            dz=np.asarray(ds.variables["mLayerDepth"][-1]).ravel()[:nsoil]
            vals={
              "final_infiltration_m_s": float(np.asarray(ds.variables["scalarInfiltration"][-1]).ravel()[0]),
              "final_surface_runoff_m_s": float(np.asarray(ds.variables["scalarSurfaceRunoff"][-1]).ravel()[0]),
              "final_top_matric_head_m": float(np.asarray(ds.variables["mLayerMatricHead"][-1]).ravel()[0]),
              "final_bottom_matric_head_m": float(np.asarray(ds.variables["mLayerMatricHead"][-1]).ravel()[nsoil-1]),
              "final_total_soil_water_m": float(np.sum(liq*dz)),
              "final_top_vol_frac_liq": float(liq[0]),
            }
            ds.close()
            for chk in EXP["numeric_checks"]:
                val=vals[chk["name"]]; tol=chk.get("tol",0.0)+chk.get("rtol",0.0)*abs(chk["expected"])
                if abs(val-chk["expected"])>tol: fails.append(f"{chk['name']}: {val} vs {chk['expected']} +- {tol:g}")
                else: print(f"  OK {chk['name']}: {val}")
    finally:
        shutil.rmtree(run, ignore_errors=True)
    if fails: print("FAIL:", file=sys.stderr); [print("  -", f, file=sys.stderr) for f in fails]; return 2
    print("PASS: SUMMA celia1990 reproduced the expected results."); return 0
if __name__=="__main__": raise SystemExit(main())
