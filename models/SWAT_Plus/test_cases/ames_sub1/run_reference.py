#!/usr/bin/env python3
"""Run the SWAT+ reference data set Ames_sub1 (one subbasin near Ames, Iowa, 12 HRUs) for 1975-1977 in a clean dir
and check expected.json. Foundation case for the SWAT_Plus KI. Exit 0 PASS, 2 checks failed, 3 swatplus binary missing."""
import argparse, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent; EXP=json.loads((HERE/"expected.json").read_text())
_DEF="KISSPATH_BINARIES/SWAT_Plus/swatplus"
def table(fp):
    """SWAT+ text output: title line(s), header line starting with jday, optional units line, rows -> list of dict(header -> token)"""
    lines=[ln.split() for ln in open(fp, errors="replace") if ln.strip()]
    h=next(i for i,l in enumerate(lines) if l[0]=="jday")
    return [dict(zip(lines[h], l)) for l in lines[h+1:] if l[0].isdigit()]
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--swat-plus-bin"); a=ap.parse_args()
    b=next((c for c in (a.swat_plus_bin, os.environ.get("SWAT_PLUS_BIN"), shutil.which("swatplus"), _DEF) if c and Path(c).exists()), None)
    if not b: print("MISSING DEPENDENCY: swatplus binary not found (set SWAT_PLUS_BIN). NOT run.",file=sys.stderr); return 3
    run=Path(tempfile.mkdtemp(prefix="swatplus_ames_"))
    shutil.copytree(HERE/"inputs", run, dirs_exist_ok=True)
    # Shorten the upstream 1975-2020 simulation to 1975-1977 and print only the yearly + average-annual HRU water
    # balance (the upstream print.prt also asks for daily and carbon outputs, gigabytes over 46 years).
    y0,y1=EXP["years"]
    ts=(run/"time.sim").read_text().splitlines(); ts[2]=f"       0      {y0}         0      {y1}         0  "
    (run/"time.sim").write_text("\n".join(ts)+"\n")
    pp=(run/"print.prt").read_text().splitlines(); pp[2]=f"0           0               {y0}         0     {y1}         1         "
    pp[10:]=[f"{ln.split()[0]:<28}"+("n             n             y             y" if ln.split()[0]=="hru_wb" else "n             n             n             n") for ln in pp[10:]]
    (run/"print.prt").write_text("\n".join(pp)+"\n")
    cp=subprocess.run([str(Path(b).resolve())],cwd=run,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=600)
    fails=[]
    if EXP["stdout_contains"] not in cp.stdout: fails.append(f"stdout lacks '{EXP['stdout_contains']}' (rc={cp.returncode})")
    for rf in EXP["result_files"]:
        if not (run/rf).is_file(): fails.append(f"missing result {rf}")
    for chk in EXP["numeric_checks"]:
        fp=run/chk["file"]
        if not fp.is_file(): fails.append(f"{chk['name']}: {chk['file']} missing"); continue
        rows=table(fp)
        if chk["reduce"]=="n_rows": val=len(rows)
        else:
            sel=[r for r in rows if all(r.get(k)==v for k,v in chk["where"].items())]
            if len(sel)!=1: fails.append(f"{chk['name']}: {len(sel)} rows match {chk['where']}"); continue
            val=float(sel[0][chk["column"]])
        if abs(val-chk["expected"])>chk["tol"]: fails.append(f"{chk['name']}: {val} vs {chk['expected']}+-{chk['tol']}")
        else: print(f"  OK {chk['name']}: {val}")
    shutil.rmtree(run,ignore_errors=True)
    if fails: print("FAIL:",file=sys.stderr); [print("  -",f,file=sys.stderr) for f in fails]; return 2
    print("PASS: SWAT_Plus ames_sub1 reproduced the expected results."); return 0
if __name__=="__main__": raise SystemExit(main())
