#!/usr/bin/env python3
"""Run the FSM2 Alptal 2004-2005 example (two points: open and forest) in a clean dir and check expected.json.
Foundation case for the FSM2 KI. Exit 0 PASS, 2 checks failed, 3 FSM2 binary missing."""
import argparse, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
HERE=Path(__file__).resolve().parent; EXP=json.loads((HERE/"expected.json").read_text())
_DEF="KISSPATH_BINARIES/FSM2/FSM2"
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--fsm2-bin"); a=ap.parse_args()
    b=next((c for c in (a.fsm2_bin, os.environ.get("FSM2_BIN"), shutil.which("FSM2"), _DEF) if c and Path(c).exists()), None)
    if not b: print("MISSING DEPENDENCY: FSM2 binary not found (set FSM2_BIN). NOT run.",file=sys.stderr); return 3
    run=Path(tempfile.mkdtemp(prefix="fsm2_alptal_"))
    for f in (HERE/"inputs").iterdir(): shutil.copy(f, run/f.name)
    # FSM2 reads its namelists from standard input: the upstream command is  FSM2 < nlst_Alptal.txt
    with open(run/EXP["namelist"]) as nml:
        cp=subprocess.run([str(Path(b).resolve())],cwd=run,stdin=nml,capture_output=True,text=True,timeout=300)
    fails=[]
    for rf in EXP["result_files"]:
        if not (run/rf).is_file(): fails.append(f"missing result {rf} (rc={cp.returncode})")
    for chk in EXP["numeric_checks"]:
        fp=run/chk["file"]
        if not fp.is_file(): fails.append(f"{chk['name']}: {chk['file']} missing"); continue
        d=np.loadtxt(fp, ndmin=2)
        if chk["reduce"]=="n_rows": val=d.shape[0]
        elif chk["reduce"]=="n_cols": val=d.shape[1]
        elif chk["reduce"]=="col_max": val=float(d[:,chk["col"]].max())
        elif chk["reduce"]=="col_mean": val=float(d[:,chk["col"]].mean())
        else: fails.append(f"{chk['name']}: unknown reduce"); continue
        if abs(val-chk["expected"])>chk["tol"]: fails.append(f"{chk['name']}: {val} vs {chk['expected']}+-{chk['tol']}")
        else: print(f"  OK {chk['name']}: {val}")
    shutil.rmtree(run,ignore_errors=True)
    if fails: print("FAIL:",file=sys.stderr); [print("  -",f,file=sys.stderr) for f in fails]; return 2
    print("PASS: FSM2 alptal reproduced the expected results."); return 0
if __name__=="__main__": raise SystemExit(main())
