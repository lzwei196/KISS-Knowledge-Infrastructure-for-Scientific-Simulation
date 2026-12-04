#!/usr/bin/env python3
"""Run the Alpine3D Stillberg (Dischma) example for its first 15 days (2014-10-01T01:00 .. 2014-10-16T00:00) in a
clean dir and check expected.json. Foundation case for the Alpine3D KI. Exit 0 PASS, 2 checks failed, 3 binary missing."""
import argparse, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
HERE=Path(__file__).resolve().parent; EXP=json.loads((HERE/"expected.json").read_text())
_DEF="KISSPATH_BINARIES/Alpine3D/source/repo/Source/alpine3d/bin/alpine3d"
def smet_col(fp, name):
    fields=None; vals=[]
    for ln in open(fp, errors="replace"):
        if ln.startswith("fields"): fields=ln.split("=",1)[1].split()
        elif fields and ln[:1].isdigit(): vals.append(float(ln.split()[fields.index(name)]))
    return np.array(vals)
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--alpine3d-bin"); a=ap.parse_args()
    b=next((c for c in (a.alpine3d_bin, os.environ.get("ALPINE3D_BIN"), shutil.which("alpine3d"), _DEF) if c and Path(c).exists()), None)
    if not b: print("MISSING DEPENDENCY: alpine3d binary not found (set ALPINE3D_BIN). NOT run.",file=sys.stderr); return 3
    run=Path(tempfile.mkdtemp(prefix="alpine3d_stillberg_"))
    shutil.copytree(HERE/"inputs", run, dirs_exist_ok=True)
    (run/"output"/"grids").mkdir(parents=True); (run/"output"/"snowfiles").mkdir()
    # the upstream run.sh launches from setup/ with io.ini paths relative to it (../input, ../output)
    cmd=[str(Path(b).resolve()),"--iofile=./io.ini","--enable-eb","--np-ebalance=1","--np-snowpack=1",f"--startdate={EXP['start']}",f"--enddate={EXP['end']}"]
    cp=subprocess.run(cmd,cwd=run/"setup",stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=600)
    fails=[]
    if EXP["stdout_contains"] not in cp.stdout+cp.stderr: fails.append(f"output lacks '{EXP['stdout_contains']}' (rc={cp.returncode})")
    grids=sorted(p.name for p in (run/"output"/"grids").iterdir())
    if len(grids)!=EXP["n_grid_files"]: fails.append(f"{len(grids)} grid files vs {EXP['n_grid_files']}")
    else: print(f"  OK grid_files: {len(grids)}")
    for rf in EXP["result_files"]:
        if not (run/rf).is_file(): fails.append(f"missing result {rf}")
    for chk in EXP["numeric_checks"]:
        fp=run/chk["file"]
        if not fp.is_file(): fails.append(f"{chk['name']}: {chk['file']} missing"); continue
        r=chk["reduce"]
        if chk["file"].endswith(".smet"):
            v=smet_col(fp, chk["field"])
            val={"n_rows":lambda: len(v),"max":lambda: float(v.max()),"last":lambda: float(v[-1]),"mean":lambda: float(v.mean())}[r]()
        else:
            g=np.loadtxt(fp, skiprows=6); g=np.where(g<=-999, np.nan, g)
            val={"max":lambda: float(np.nanmax(g)),"sum":lambda: float(np.nansum(g)),"n_positive":lambda: int((g>0).sum()),"n_cells":lambda: int(g.size)}[r]()
        if abs(val-chk["expected"])>chk["tol"]: fails.append(f"{chk['name']}: {val} vs {chk['expected']}+-{chk['tol']}")
        else: print(f"  OK {chk['name']}: {val}")
    shutil.rmtree(run,ignore_errors=True)
    if fails: print("FAIL:",file=sys.stderr); [print("  -",f,file=sys.stderr) for f in fails]; return 2
    print("PASS: Alpine3D stillberg reproduced the expected results."); return 0
if __name__=="__main__": raise SystemExit(main())
