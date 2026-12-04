#!/usr/bin/env python3
"""Run the SNOWPACK 'res1exp' example (Weissfluhjoch MST96 study plot, research mode, flat field) for the
first 45 days of winter 1995/96 in a clean dir and check expected.json. Foundation case for the SNOWPACK KI.
Exit 0 PASS, 2 checks failed, 3 snowpack binary missing."""
import argparse, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
HERE=Path(__file__).resolve().parent; EXP=json.loads((HERE/"expected.json").read_text())
_DEF="KISSPATH_BINARIES/SNOWPACK/bin/snowpack"
def smet(fp):
    """SMET time series -> (field names, 2-D float array of the numeric columns; timestamps dropped)"""
    fields=None; rows=[]
    for ln in open(fp, errors="replace"):
        if ln.startswith("fields"): fields=ln.split("=",1)[1].split()
        elif fields and ln[:1].isdigit(): rows.append([float(x) for x in ln.split()[1:]])
    return fields[1:], np.array(rows)
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--snowpack-bin"); a=ap.parse_args()
    b=next((c for c in (a.snowpack_bin, os.environ.get("SNOWPACK_BIN"), shutil.which("snowpack"), _DEF) if c and Path(c).exists()), None)
    if not b: print("MISSING DEPENDENCY: snowpack binary not found (set SNOWPACK_BIN). NOT run.",file=sys.stderr); return 3
    run=Path(tempfile.mkdtemp(prefix="snowpack_res1exp_"))
    shutil.copytree(HERE/"inputs", run, dirs_exist_ok=True); (run/"output").mkdir()
    cp=subprocess.run([str(Path(b).resolve()),"-c",EXP["config"],"-e",EXP["end_date"]],cwd=run,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=600)
    fails=[]
    if EXP["stdout_contains"] not in cp.stdout+cp.stderr: fails.append(f"output lacks '{EXP['stdout_contains']}' (rc={cp.returncode})")
    for rf in EXP["result_files"]:
        if not (run/rf).is_file(): fails.append(f"missing result {rf}")
    for chk in EXP["numeric_checks"]:
        fp=run/chk["file"]
        if not fp.is_file(): fails.append(f"{chk['name']}: {chk['file']} missing"); continue
        if chk["reduce"]=="count_prefix":
            val=sum(1 for ln in open(fp, errors="replace") if ln.startswith(chk["prefix"]))
        else:
            fields,d=smet(fp)
            if chk["reduce"]=="n_rows": val=d.shape[0]
            else:
                col=d[:,fields.index(chk["field"])]
                val=float({"max":col.max,"last":lambda: col[-1],"mean":col.mean}[chk["reduce"]]())
        if abs(val-chk["expected"])>chk["tol"]: fails.append(f"{chk['name']}: {val} vs {chk['expected']}+-{chk['tol']}")
        else: print(f"  OK {chk['name']}: {val}")
    shutil.rmtree(run,ignore_errors=True)
    if fails: print("FAIL:",file=sys.stderr); [print("  -",f,file=sys.stderr) for f in fails]; return 2
    print("PASS: SNOWPACK res1exp reproduced the expected results."); return 0
if __name__=="__main__": raise SystemExit(main())
