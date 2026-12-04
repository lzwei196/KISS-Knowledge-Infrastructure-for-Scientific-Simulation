#!/usr/bin/env python3
"""Run MARRMoT model m_01 (Collie River 1, one store) over the toolbox example data with GNU Octave and check
expected.json. Foundation case for the MARRMoT KI. Exit 0 PASS, 2 checks failed, 3 Octave or MARRMoT source missing."""
import argparse, json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent; EXP=json.loads((HERE/"expected.json").read_text())
_DEF="KISSPATH_BINARIES/MARRMoT/octave/octave-11.3.0-w64/mingw64/bin/octave-cli"
def find_src(b, given):
    """MARRMoT toolbox folder (holds Functions/ and Models/): explicit path, $MARRMOT_SRC, or source/repo/MARRMoT
    under the lock prefix that also holds the Octave tree."""
    for c in (given, os.environ.get("MARRMOT_SRC")):
        if c and (Path(c)/"Models").is_dir(): return Path(c)
    for p in Path(b).resolve().parents:
        c=p/"source"/"repo"/"MARRMoT"
        if (c/"Models").is_dir(): return c
    return None
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--marrmot-bin"); ap.add_argument("--marrmot-src"); a=ap.parse_args()
    b=next((c for c in (a.marrmot_bin, os.environ.get("MARRMOT_BIN"), shutil.which("octave-cli"), _DEF) if c and Path(c).exists()), None)
    if not b: print("MISSING DEPENDENCY: GNU Octave (octave-cli) not found (set MARRMOT_BIN). NOT run.",file=sys.stderr); return 3
    src=find_src(b, a.marrmot_src)
    if not src: print("MISSING DEPENDENCY: MARRMoT toolbox source (Models/, Functions/) not found beside Octave (set MARRMOT_SRC). NOT run.",file=sys.stderr); return 3
    run=Path(tempfile.mkdtemp(prefix="marrmot_collie1_"))
    for f in (HERE/"inputs").iterdir(): shutil.copy(f, run/f.name)
    env=dict(os.environ, MARRMOT_SRC=str(src))
    cp=subprocess.run([str(Path(b).resolve()),"--no-gui","--no-window-system","--norc","--no-history","--quiet","driver.m"],
                      cwd=run,env=env,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=600)
    fails=[]
    if cp.returncode!=0: fails.append(f"octave exited {cp.returncode}: {cp.stderr.strip()[-400:]}")
    for chk in EXP["numeric_checks"]:
        m=re.search(r"^"+chk["key"]+r"\s+([-+0-9.eE]+)\s*$", cp.stdout, re.M)
        if not m: fails.append(f"{chk['name']}: '{chk['key']}' not printed"); continue
        val=float(m.group(1))
        if abs(val-chk["expected"])>chk["tol"]: fails.append(f"{chk['name']}: {val} vs {chk['expected']}+-{chk['tol']}")
        else: print(f"  OK {chk['name']}: {val}")
    shutil.rmtree(run,ignore_errors=True)
    if fails: print("FAIL:",file=sys.stderr); [print("  -",f,file=sys.stderr) for f in fails]; return 2
    print("PASS: MARRMoT collie1_example reproduced the expected results."); return 0
if __name__=="__main__": raise SystemExit(main())
