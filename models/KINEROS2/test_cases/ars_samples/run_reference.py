#!/usr/bin/env python3
"""Run the two official USDA-ARS KINEROS2 sample events (EX1 and Walnut Gulch subwatershed 11, 4 Aug 1980) in a
clean dir and check expected.json. Foundation case for the KINEROS2 KI. Exit 0 PASS, 2 checks failed, 3 engine missing."""
import argparse, json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent; EXP=json.loads((HERE/"expected.json").read_text())
_DEF="KISSPATH_BINARIES/KINEROS2/x64/k2_x64.exe"
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--kineros2-bin"); a=ap.parse_args()
    b=next((c for c in (a.kineros2_bin, os.environ.get("KINEROS2_BIN"), shutil.which("k2_x64"), shutil.which("kineros2"), _DEF) if c and Path(c).exists()), None)
    if not b: print("MISSING DEPENDENCY: KINEROS2 engine (k2_x64.exe) not found (set KINEROS2_BIN). NOT run.",file=sys.stderr); return 3
    run=Path(tempfile.mkdtemp(prefix="kineros2_ars_"))
    for f in (HERE/"inputs").iterdir(): shutil.copy(f, run/f.name)
    fails=[]; outs={}
    for ev in EXP["events"]:
        # batch control file: par, rain, out, "title", duration (min), dt (min), Courant adjust Y/N, sediment Y/N, multiplier file or N, Y
        (run/ev["filfile"]).write_text(f'{ev["parfile"]},{ev["rainfile"]},{ev["outfile"]},"{ev["title"]}",{ev["tfin_min"]},{ev["dt_min"]},'
                                       f'{ev["courant"]},{ev["sediment"]},{ev["multfile"]},Y\n')
        cp=subprocess.run([str(Path(b).resolve()),"-b",ev["filfile"]],cwd=run,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=300)
        if EXP["stdout_contains"] not in cp.stdout: fails.append(f'{ev["name"]}: stdout lacks "{EXP["stdout_contains"]}" (rc={cp.returncode})')
        if (run/ev["outfile"]).is_file(): outs[ev["outfile"]]=(run/ev["outfile"]).read_text(errors="replace")
        else: fails.append(f'{ev["name"]}: {ev["outfile"]} not written')
    for chk in EXP["numeric_checks"]:
        text=outs.get(chk["file"])
        if text is None: fails.append(f'{chk["name"]}: {chk["file"]} missing'); continue
        m=re.search(chk["pattern"], text, re.M)
        if not m: fails.append(f'{chk["name"]}: pattern not found in {chk["file"]}'); continue
        val=float(m.group(chk["group"]))
        if abs(val-chk["expected"])>chk["tol"]: fails.append(f'{chk["name"]}: {val} vs {chk["expected"]}+-{chk["tol"]}')
        else: print(f'  OK {chk["name"]}: {val}')
    shutil.rmtree(run,ignore_errors=True)
    if fails: print("FAIL:",file=sys.stderr); [print("  -",f,file=sys.stderr) for f in fails]; return 2
    print("PASS: KINEROS2 ars_samples reproduced the expected results."); return 0
if __name__=="__main__": raise SystemExit(main())
