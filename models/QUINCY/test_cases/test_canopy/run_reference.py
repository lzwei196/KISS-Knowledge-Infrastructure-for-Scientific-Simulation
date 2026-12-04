#!/usr/bin/env python3
"""Run the QUINCY built-in canopy self-test (quincy_model_name = 'test_canopy') in a clean dir and check
expected.json. Foundation case for the QUINCY KI. Exit 0 PASS, 2 checks failed, 3 qs.bin missing."""
import argparse, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
HERE=Path(__file__).resolve().parent; EXP=json.loads((HERE/"expected.json").read_text())
_DEF="KISSPATH_BINARIES/QUINCY/engine/src/x86_64-gfortran/bin/qs.bin"
def table(fp, header):
    """Rows of floats under the line whose stripped text equals `header`; the fort.* files hold one or more
    such blocks (a header line, then one row per PAR / VPD / PFT value)."""
    rows=[]; on=False
    for ln in open(fp, errors="replace"):
        if ln.strip()==header: on=True; continue
        if on:
            try: rows.append([float(x) for x in ln.split()])
            except ValueError: break
    return np.array(rows)
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--quincy-bin"); a=ap.parse_args()
    b=next((c for c in (a.quincy_bin, os.environ.get("QUINCY_BIN"), shutil.which("qs.bin"), _DEF) if c and Path(c).exists()), None)
    if not b: print("MISSING DEPENDENCY: QUINCY qs.bin not found (set QUINCY_BIN). NOT run.",file=sys.stderr); return 3
    run=Path(tempfile.mkdtemp(prefix="quincy_test_canopy_"))
    for f in (HERE/"inputs").iterdir(): shutil.copy(f, run/f.name)
    # qs.bin reads qs.namelist and the lctlib from its working directory and writes fort.10 .. fort.17
    cp=subprocess.run([str(Path(b).resolve())],cwd=run,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=300)
    fails=[]
    if EXP["stdout_contains"] not in cp.stdout: fails.append(f"stdout lacks '{EXP['stdout_contains']}' (rc={cp.returncode})")
    for rf in EXP["result_files"]:
        if not (run/rf).is_file(): fails.append(f"missing result {rf}")
    for chk in EXP["numeric_checks"]:
        fp=run/chk["file"]
        if not fp.is_file(): fails.append(f"{chk['name']}: {chk['file']} missing"); continue
        t=table(fp, chk["table"])
        if chk.get("reduce")=="n_rows":
            if len(t)!=chk["expected"]: fails.append(f"{chk['name']}: {len(t)} rows vs {chk['expected']}")
            else: print(f"  OK {chk['name']}: {len(t)} rows")
            continue
        sel=t[np.isclose(t[:,0], chk["key"])] if len(t) else t
        if len(sel)!=1: fails.append(f"{chk['name']}: row {chk['key']} not found under '{chk['table']}'"); continue
        val=float(sel[0][chk["col"]])
        if abs(val-chk["expected"])>chk["tol"]: fails.append(f"{chk['name']}: {val} vs {chk['expected']}+-{chk['tol']}")
        else: print(f"  OK {chk['name']}: {val}")
    shutil.rmtree(run,ignore_errors=True)
    if fails: print("FAIL:",file=sys.stderr); [print("  -",f,file=sys.stderr) for f in fails]; return 2
    print("PASS: QUINCY test_canopy reproduced the expected results."); return 0
if __name__=="__main__": raise SystemExit(main())
