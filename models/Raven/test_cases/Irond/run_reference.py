#!/usr/bin/env python3
"""Run Raven's official Irondequoit Creek tutorial model (Tutorial #1, GR4J emulation) in a clean dir
and check expected.json. Foundation case for the Raven KI. Exit 0 PASS, 2 checks failed, 3 Raven binary missing."""
import argparse, csv, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
HERE=Path(__file__).resolve().parent; EXP=json.loads((HERE/"expected.json").read_text(encoding="utf-8"))
_DEF="KISSPATH_BINARIES/raven/Raven"
def column(fp, name):
    rows=list(csv.reader(open(fp, newline="")))
    hdr=[h.strip() for h in rows[0]]; data=[r for r in rows[1:] if r and r[0].strip()!=""]
    ci=hdr.index(name); return data, np.array([float(r[ci]) for r in data])
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--raven-bin"); a=ap.parse_args()
    cands=(a.raven_bin, os.environ.get("RAVEN_BIN"), shutil.which("Raven"), shutil.which("raven"), _DEF)
    b=next((c for c in cands if c and Path(c).is_file()), None)
    if not b: print("MISSING DEPENDENCY: Raven binary not found (set RAVEN_BIN). NOT run.", file=sys.stderr); return 3
    run=Path(tempfile.mkdtemp(prefix="raven_irond_"))
    try:
        for f in sorted((HERE/"inputs").iterdir()):
            if f.is_file(): shutil.copy(f, run/f.name)
        (run/"output").mkdir()
        try:
            cp=subprocess.run([str(Path(b).resolve()), EXP["model_prefix"], "-o", "output/"], cwd=run,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=300)
        except subprocess.TimeoutExpired:
            print("FAIL:\n  - Raven did not finish within 300 s", file=sys.stderr); return 2
        fails=[]
        if EXP["stdout_contains"] not in cp.stdout: fails.append(f"no '{EXP['stdout_contains']}' on stdout (rc={cp.returncode})")
        hyd=run/EXP["hydrograph_file"]
        if not hyd.is_file(): fails.append(f"{EXP['hydrograph_file']} missing")
        else:
            data,_=column(hyd, EXP["flow_column"])
            if len(data)!=EXP["hydrograph_rows"]: fails.append(f"hydrograph rows: {len(data)} vs {EXP['hydrograph_rows']}")
            else: print(f"  OK hydrograph_rows: {len(data)}")
        for chk in EXP["numeric_checks"]:
            fp=run/chk["file"]
            if not fp.is_file(): fails.append(f"{chk['name']}: {chk['file']} missing"); continue
            _,v=column(fp, chk["column"])
            val=float({"max":v.max,"mean":v.mean,"last":lambda: v[-1]}[chk["reduce"]]())
            if abs(val-chk["expected"])>chk["tol"]: fails.append(f"{chk['name']}: {val} vs {chk['expected']} +- {chk['tol']}")
            else: print(f"  OK {chk['name']}: {val}")
    finally:
        shutil.rmtree(run, ignore_errors=True)
    if fails: print("FAIL:", file=sys.stderr); [print("  -", f, file=sys.stderr) for f in fails]; return 2
    print("PASS: Raven Irond reproduced the expected results."); return 0
if __name__=="__main__": raise SystemExit(main())
