#!/usr/bin/env python3
"""Run SFINCS on a synthetic 20 x 20 cell sloping-beach domain forced by a 6-hour tide in a clean dir and check
expected.json. Foundation case for the SFINCS KI. Exit 0 PASS, 2 checks failed, 3 sfincs binary missing."""
import argparse, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
HERE=Path(__file__).resolve().parent; EXP=json.loads((HERE/"expected.json").read_text())
_DEF="KISSPATH_BINARIES/SFINCS/source/repo/bin/sfincs"
def records(fp, dtype):
    """Fortran unformatted sequential file (4-byte record markers) -> list of 1-D arrays, one per record"""
    b=Path(fp).read_bytes(); out=[]; i=0
    while i+4<=len(b):
        n=int(np.frombuffer(b[i:i+4],"<i4")[0]); out.append(np.frombuffer(b[i+4:i+4+n],dtype)); i+=8+n
    return out
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--sfincs-bin"); a=ap.parse_args()
    b=next((c for c in (a.sfincs_bin, os.environ.get("SFINCS_BIN"), shutil.which("sfincs"), _DEF) if c and Path(c).exists()), None)
    if not b: print("MISSING DEPENDENCY: sfincs binary not found (set SFINCS_BIN). NOT run.",file=sys.stderr); return 3
    run=Path(tempfile.mkdtemp(prefix="sfincs_tidal_slope_"))
    for f in (HERE/"inputs").iterdir(): shutil.copy(f, run/f.name)
    # sfincs reads sfincs.inp from its working directory; outputformat = bin gives zsmax.dat / zs.dat (binary,
    # one value per active cell) and zst.txt (ASCII water level at the observation points) -- no netCDF reader needed
    cp=subprocess.run([str(Path(b).resolve())],cwd=run,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=300)
    fails=[]
    if EXP["stdout_contains"] not in cp.stdout: fails.append(f"stdout lacks '{EXP['stdout_contains']}' (rc={cp.returncode})")
    for rf in EXP["result_files"]:
        if not (run/rf).is_file(): fails.append(f"missing result {rf}")
    for chk in EXP["numeric_checks"]:
        fp=run/chk["file"]
        if not fp.is_file(): fails.append(f"{chk['name']}: {chk['file']} missing"); continue
        r=chk["reduce"]
        if chk["file"].endswith(".dat"):
            recs=records(fp, chk["dtype"]); a=recs[-1]; wet=a[a>-998.0]
            val={"n_records":lambda: len(recs),"n_values":lambda: a.size,"max":lambda: float(a.max()),"min":lambda: float(a.min()),
                 "n_wet":lambda: int(wet.size),"mean_wet":lambda: float(wet.mean())}[r]()
        else:
            d=np.loadtxt(fp, ndmin=2)
            val={"n_rows":lambda: d.shape[0],"col_max":lambda: float(d[:,chk["col"]].max()),"col_last":lambda: float(d[-1,chk["col"]]),
                 "col_argmax":lambda: int(d[:,chk["col"]].argmax())}[r]()
        if abs(val-chk["expected"])>chk["tol"]: fails.append(f"{chk['name']}: {val} vs {chk['expected']}+-{chk['tol']}")
        else: print(f"  OK {chk['name']}: {val}")
    shutil.rmtree(run,ignore_errors=True)
    if fails: print("FAIL:",file=sys.stderr); [print("  -",f,file=sys.stderr) for f in fails]; return 2
    print("PASS: SFINCS tidal_slope reproduced the expected results."); return 0
if __name__=="__main__": raise SystemExit(main())
