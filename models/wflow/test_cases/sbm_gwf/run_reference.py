#!/usr/bin/env python3
"""Run Wflow.jl's official sbm_gwf test model (SBM + unconfined groundwater flow, 30 daily steps) in a clean
dir and check expected.json. Foundation case for the wflow KI (engine = Julia + Wflow.jl).
Exit 0 PASS, 2 checks failed, 3 Julia or the Wflow package missing."""
import argparse, csv, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
HERE=Path(__file__).resolve().parent; EXP=json.loads((HERE/"expected.json").read_text(encoding="utf-8"))
_DEF="KISSPATH_BINARIES/wflow/julia-1.10.7/bin/julia"
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--wflow-bin", help="julia executable of the Wflow install"); a=ap.parse_args()
    cands=(a.wflow_bin, os.environ.get("WFLOW_BIN"), os.environ.get("JULIA_BIN"), shutil.which("julia"), _DEF)
    b=next((c for c in cands if c and Path(c).is_file()), None)
    if not b: print("MISSING DEPENDENCY: julia (Wflow engine) not found (set WFLOW_BIN or JULIA_BIN). NOT run.", file=sys.stderr); return 3
    jl=Path(b).resolve(); prefix=jl.parents[2] if len(jl.parents)>2 else None
    # Windows lock layout: <prefix>/julia-1.10.7/bin/julia.exe, <prefix>/env (Project+Manifest with Wflow),
    # <prefix>/depot. Server layout: the KI's julia/ project and the default depot (override via env vars).
    project=os.environ.get("WFLOW_JULIA_PROJECT") or os.environ.get("JULIA_PROJECT")
    if not project and prefix and (prefix/"env"/"Project.toml").is_file(): project=str(prefix/"env")
    env=dict(os.environ); env.setdefault("JULIA_PKG_PRECOMPILE_AUTO","0")
    if "JULIA_DEPOT_PATH" not in env and prefix and (prefix/"depot").is_dir(): env["JULIA_DEPOT_PATH"]=str(prefix/"depot")
    run=Path(tempfile.mkdtemp(prefix="wflow_sbm_gwf_"))
    try:
        shutil.copy(HERE/"inputs"/EXP["config"], run/EXP["config"])
        shutil.copytree(HERE/"inputs"/"data", run/"data"); (run/"data"/"output").mkdir(exist_ok=True)
        cmd=[str(jl), "--startup-file=no"]+([f"--project={project}"] if project else [])+["-e", 'using Wflow; Wflow.run("%s")' % EXP["config"]]
        try:
            cp=subprocess.run(cmd, cwd=run, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=600)
        except subprocess.TimeoutExpired:
            print("FAIL:\n  - Wflow did not finish within 600 s", file=sys.stderr); return 2
        if "Package Wflow not found" in cp.stderr or "ArgumentError: Package Wflow" in cp.stderr:
            print("MISSING DEPENDENCY: the Wflow.jl package is not installed in the Julia project. NOT run.", file=sys.stderr); return 3
        fails=[]
        if cp.returncode!=0:
            tail=cp.stderr.strip().splitlines()[-1] if cp.stderr.strip() else ""
            fails.append(f"julia exited {cp.returncode}: {tail}")
        for rel in EXP["output_files"]:
            if not (run/rel).is_file(): fails.append(f"missing output {rel}")
        fp=run/EXP["csv"]
        if fp.is_file():
            rows=list(csv.reader(open(fp, newline=""))); hdr=[h.strip() for h in rows[0]]; data=[r for r in rows[1:] if r]
            if len(data)!=EXP["csv_rows"]: fails.append(f"csv rows: {len(data)} vs {EXP['csv_rows']}")
            else: print(f"  OK csv_rows: {len(data)}")
            for chk in EXP["numeric_checks"]:
                ci=hdr.index(chk["column"]); v=np.array([float(r[ci]) for r in data])
                val=float({"first":lambda: v[0],"last":lambda: v[-1],"max":v.max,"mean":v.mean}[chk["reduce"]]())
                tol=chk.get("tol", 0.0)+chk.get("rtol", 0.0)*abs(chk["expected"])
                if abs(val-chk["expected"])>tol: fails.append(f"{chk['name']}: {val} vs {chk['expected']} +- {tol:g}")
                else: print(f"  OK {chk['name']}: {val}")
    finally:
        shutil.rmtree(run, ignore_errors=True)
    if fails: print("FAIL:", file=sys.stderr); [print("  -", f, file=sys.stderr) for f in fails]; return 2
    print("PASS: wflow sbm_gwf reproduced the expected results."); return 0
if __name__=="__main__": raise SystemExit(main())
