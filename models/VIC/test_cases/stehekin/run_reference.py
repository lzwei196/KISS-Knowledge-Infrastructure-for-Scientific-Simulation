#!/usr/bin/env python3
"""Run the VIC classic-driver Stehekin example (16 cells, 1949-01-01 .. 1949-01-10, hourly) in a clean dir and
check expected.json. Foundation case for the VIC KI. Exit 0 PASS, 2 checks failed, 3 vic_classic binary missing."""
import argparse, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
HERE=Path(__file__).resolve().parent; EXP=json.loads((HERE/"expected.json").read_text())
_DEF="KISSPATH_BINARIES/VIC/vic/drivers/classic/vic_classic.exe"
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--vic-bin"); a=ap.parse_args()
    b=next((c for c in (a.vic_bin, os.environ.get("VIC_BIN"), shutil.which("vic_classic"), _DEF) if c and Path(c).exists()), None)
    if not b: print("MISSING DEPENDENCY: VIC classic driver (vic_classic) not found (set VIC_BIN). NOT run.",file=sys.stderr); return 3
    run=Path(tempfile.mkdtemp(prefix="vic_stehekin_"))
    shutil.copytree(HERE/"inputs", run, dirs_exist_ok=True); (run/"out").mkdir()
    # the upstream global-parameter template carries $test_data_dir / $result_dir placeholders (filled by VIC's own test suite)
    g=(run/EXP["global_template"]).read_text().replace("$test_data_dir", run.as_posix()).replace("$result_dir", (run/"out").as_posix())
    (run/"global.txt").write_text(g)
    cp=subprocess.run([str(Path(b).resolve()),"-g","global.txt"],cwd=run,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=600)
    fails=[]
    files=sorted(p.name for p in (run/"out").glob("fluxes_*.txt"))
    if len(files)!=EXP["n_flux_files"]: fails.append(f"{len(files)} fluxes_* files vs {EXP['n_flux_files']} (rc={cp.returncode})")
    for rf in EXP["result_files"]:
        if not (run/"out"/rf).is_file(): fails.append(f"missing result out/{rf}")
    def col(fp, name):
        hdr=[ln for ln in open(fp, errors="replace") if not ln.startswith("#")][0].split()
        return np.loadtxt(fp, skiprows=3, ndmin=2)[:, hdr.index(name)]
    for chk in EXP["numeric_checks"]:
        try:
            if chk["reduce"]=="n_rows": val=np.loadtxt(run/"out"/chk["file"], skiprows=3, ndmin=2).shape[0]
            elif chk["reduce"]=="sum": val=float(col(run/"out"/chk["file"], chk["column"]).sum())
            elif chk["reduce"]=="last": val=float(col(run/"out"/chk["file"], chk["column"])[-1])
            elif chk["reduce"]=="sum_all_files": val=float(sum(col(run/"out"/f, chk["column"]).sum() for f in files))
            else: fails.append(f"{chk['name']}: unknown reduce"); continue
        except (OSError, IndexError, ValueError) as e: fails.append(f"{chk['name']}: {e}"); continue
        if abs(val-chk["expected"])>chk["tol"]: fails.append(f"{chk['name']}: {val} vs {chk['expected']}+-{chk['tol']}")
        else: print(f"  OK {chk['name']}: {val}")
    shutil.rmtree(run,ignore_errors=True)
    if fails: print("FAIL:",file=sys.stderr); [print("  -",f,file=sys.stderr) for f in fails]; return 2
    print("PASS: VIC stehekin reproduced the expected results."); return 0
if __name__=="__main__": raise SystemExit(main())
