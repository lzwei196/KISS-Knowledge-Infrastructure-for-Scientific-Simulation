#!/usr/bin/env python3
"""Route a synthetic 1990 daily runoff pulse through the Ohio-basin sample network (UW VIC_Routing samp_inputs)
to the ALDERSON station and check expected.json. Foundation case for the Lohmann_Routing KI.
Exit 0 PASS, 2 checks failed, 3 rout binary missing."""
import argparse, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
HERE=Path(__file__).resolve().parent; EXP=json.loads((HERE/"expected.json").read_text())
_DEF="KISSPATH_BINARIES/Lohmann_Routing/src/rout"
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--lohmann-routing-bin"); a=ap.parse_args()
    b=next((c for c in (a.lohmann_routing_bin, os.environ.get("LOHMANN_ROUTING_BIN"), shutil.which("rout"), _DEF) if c and Path(c).exists()), None)
    if not b: print("MISSING DEPENDENCY: Lohmann routing program (rout) not found (set LOHMANN_ROUTING_BIN). NOT run.",file=sys.stderr); return 3
    run=Path(tempfile.mkdtemp(prefix="lohmann_alderson_"))
    shutil.copytree(HERE/"inputs", run, dirs_exist_ok=True); (run/"out").mkdir()
    cp=subprocess.run([str(Path(b).resolve()),"rout.inp"],cwd=run,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=300)
    fails=[]
    if EXP["stdout_contains"] not in cp.stdout: fails.append(f"stdout lacks '{EXP['stdout_contains']}' (rc={cp.returncode})")
    for rf in EXP["result_files"]:
        if not (run/rf).is_file(): fails.append(f"missing result {rf}")
    for chk in EXP["numeric_checks"]:
        fp=run/chk["file"]
        if not fp.is_file(): fails.append(f"{chk['name']}: {chk['file']} missing"); continue
        d=np.loadtxt(fp, ndmin=2); v=d[:,chk["col"]]
        r=chk["reduce"]
        if r=="n_rows": val=d.shape[0]
        elif r=="mean": val=float(v.mean())
        elif r=="max": val=float(v.max())
        elif r=="argmax": val=int(v.argmax())
        elif r=="sum": val=float(v.sum())
        elif r=="row": val=float(v[chk["row"]])
        else: fails.append(f"{chk['name']}: unknown reduce {r}"); continue
        if abs(val-chk["expected"])>chk["tol"]: fails.append(f"{chk['name']}: {val} vs {chk['expected']}+-{chk['tol']}")
        else: print(f"  OK {chk['name']}: {val}")
    shutil.rmtree(run,ignore_errors=True)
    if fails: print("FAIL:",file=sys.stderr); [print("  -",f,file=sys.stderr) for f in fails]; return 2
    print("PASS: Lohmann_Routing alderson reproduced the expected results."); return 0
if __name__=="__main__": raise SystemExit(main())
