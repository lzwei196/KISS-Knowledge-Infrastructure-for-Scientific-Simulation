#!/usr/bin/env python3
"""Run EF5 (CREST water balance + kinematic-wave routing) on the synthetic "minibasin" case in a clean dir and
check expected.json. Foundation case for the CREST KI. Exit 0 PASS, 2 checks failed, 3 EF5 binary missing."""
import argparse, csv, json, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path
import numpy as np
HERE=Path(__file__).resolve().parent; EXP=json.loads((HERE/"expected.json").read_text(encoding="utf-8"))
_DEF="KISSPATH_BINARIES/CREST/bin/ef5"
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--crest-bin"); a=ap.parse_args()
    cands=(a.crest_bin, os.environ.get("CREST_BIN"), os.environ.get("CREST_EF5_BINARY"), os.environ.get("EF5_BIN"), shutil.which("ef5"), _DEF)
    b=next((c for c in cands if c and Path(c).is_file()), None)
    if not b: print("MISSING DEPENDENCY: EF5 binary (ef5) not found (set CREST_BIN). NOT run.", file=sys.stderr); return 3
    run=Path(tempfile.mkdtemp(prefix="crest_minibasin_"))
    try:
        for p in (HERE/"inputs").iterdir():
            (shutil.copytree if p.is_dir() else shutil.copy)(p, run/p.name)
        (run/"output").mkdir()
        done=run/"output"/EXP["done_marker"]
        # The official EF5 1.2.3 Windows build writes results.json as its last act and then does not return;
        # the runner waits for that marker (plus a grace second) and terminates a lingering process. On Linux
        # the engine exits by itself.
        with open(run/"ef5_stdout.txt","w") as log:
            proc=subprocess.Popen([str(Path(b).resolve()), "control.txt"], cwd=run, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
            t0=time.time(); rc=None
            while time.time()-t0<600:
                rc=proc.poll()
                if rc is not None: break
                if done.is_file(): time.sleep(1.0); break
                time.sleep(0.2)
            if proc.poll() is None:
                proc.kill(); proc.wait(timeout=30)
                if not done.is_file(): print("FAIL:\n  - EF5 did not finish within 600 s", file=sys.stderr); return 2
        fails=[]
        if not done.is_file(): fails.append(f"output/{EXP['done_marker']} missing (EF5 did not finish)")
        else:
            res=json.loads(done.read_text())
            for k in ("missingQPE","missingQPF"):
                if res.get(k,1)!=0: fails.append(f"{k}={res.get(k)} (forcing files not read)")
        ts=run/EXP["timeseries"]
        if not ts.is_file(): fails.append(f"{EXP['timeseries']} missing")
        else:
            rows=list(csv.reader(open(ts, newline=""))); hdr=[h.strip() for h in rows[0]]; data=[r for r in rows[1:] if r]
            if len(data)!=EXP["rows"]: fails.append(f"rows: {len(data)} vs {EXP['rows']}")
            else: print(f"  OK rows: {len(data)}")
            q=np.array([float(r[hdr.index("Discharge(m^3 s^-1)")]) for r in data])
            tpk=data[int(np.argmax(q))][0]
            if tpk!=EXP["time_of_peak"]: fails.append(f"time_of_peak: {tpk} vs {EXP['time_of_peak']}")
            else: print(f"  OK time_of_peak: {tpk}")
            for chk in EXP["numeric_checks"]:
                v=np.array([float(r[hdr.index(chk["column"])]) for r in data])
                val=float({"max":v.max,"mean":v.mean,"sum":v.sum,"last":lambda: v[-1]}[chk["reduce"]]())
                if abs(val-chk["expected"])>chk["tol"]: fails.append(f"{chk['name']}: {val} vs {chk['expected']} +- {chk['tol']}")
                else: print(f"  OK {chk['name']}: {val}")
    finally:
        shutil.rmtree(run, ignore_errors=True)
    if fails: print("FAIL:", file=sys.stderr); [print("  -", f, file=sys.stderr) for f in fails]; return 2
    print("PASS: CREST minibasin reproduced the expected results."); return 0
if __name__=="__main__": raise SystemExit(main())
