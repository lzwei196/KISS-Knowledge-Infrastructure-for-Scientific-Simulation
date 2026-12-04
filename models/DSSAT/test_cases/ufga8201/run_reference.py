#!/usr/bin/env python3
"""Run the DSSAT CSM maize experiment UFGA8201 (Gainesville 1982, 4 N x irrigation treatments, CERES-Maize) in a
clean DSSAT48-style dir and check expected.json. Foundation case for the DSSAT KI.
Exit 0 PASS, 2 checks failed, 3 dscsm048 binary missing."""
import argparse, json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent; EXP=json.loads((HERE/"expected.json").read_text())
_DEF="KISSPATH_BINARIES/DSSAT/build/bin/dscsm048.exe"
def summary(fp):
    """Summary.OUT -> list of dict rows; columns are fixed-width, right-aligned under the '@' header labels"""
    hdr=None; rows=[]
    for ln in open(fp, errors="replace"):
        if ln.startswith("@"): hdr=[(m.start(),m.end(),m.group()) for m in re.finditer(r"\S+", ln[1:])]
        elif hdr and ln.strip() and not ln.startswith(("*","!")):
            rows.append({name: ln[1:][ (hdr[i-1][1] if i else 0) : end ].strip() for i,(start,end,name) in enumerate(hdr)})
    return rows
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--dssat-bin"); a=ap.parse_args()
    b=next((c for c in (a.dssat_bin, os.environ.get("DSSAT_BIN"), shutil.which("dscsm048"), _DEF) if c and Path(c).exists()), None)
    if not b: print("MISSING DEPENDENCY: DSSAT CSM (dscsm048) not found (set DSSAT_BIN). NOT run.",file=sys.stderr); return 3
    run=Path(tempfile.mkdtemp(prefix="dssat_"))
    shutil.copytree(HERE/"inputs", run, dirs_exist_ok=True)
    # DSSATPRO: the upstream profile template points every code at C:\DSSAT48; point it at the run dir instead
    # (Windows layout 'CODE C: \path', Linux layout 'CODE // /path'); DSSAT looks for DSSATPRO.V48/.L48 in the cwd first.
    drive,rest=os.path.splitdrive(str(run)); tmpl=(run/"DSSATPRO.v48").read_text()
    (run/"DSSATPRO.V48").write_text(tmpl.replace("C: \\DSSAT48", f"{drive} {rest}" if drive else f"// {rest}"))
    (run/"DSSATPRO.L48").write_text(tmpl.replace("C: \\DSSAT48", f"// {run.as_posix()}"))
    # batch file: one line per treatment, FILEX path left-justified in a 92-character field
    mzx=str(run/"Maize"/EXP["filex"])
    lines=["$BATCH(MAIZE)","!","@FILEX"+" "*86+"TRTNO     RP     SQ     OP     CO"]+[f"{mzx:<93}{t:5d}      1      0      0      0" for t in EXP["treatments"]]
    (run/"DSSBatch.v48").write_text("\n".join(lines)+"\n")
    cp=subprocess.run([str(Path(b).resolve()),EXP["crop_module"],"B","DSSBatch.v48"],cwd=run,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=600)
    fails=[]
    for rf in EXP["result_files"]:
        if not (run/rf).is_file(): fails.append(f"missing result {rf} (rc={cp.returncode})")
    if (run/"Summary.OUT").is_file():
        rows=summary(run/"Summary.OUT")
        if len(rows)!=len(EXP["treatments"]): fails.append(f"Summary.OUT has {len(rows)} runs vs {len(EXP['treatments'])}")
        else: print(f"  OK summary_rows: {len(rows)}")
        for chk in EXP["numeric_checks"]:
            got=[float(r[chk["column"]]) for r in rows] if rows and chk["column"] in rows[0] else []
            bad=[(g,e) for g,e in zip(got,chk["expected"]) if abs(g-e)>chk["tol"]]
            if len(got)!=len(chk["expected"]) or bad: fails.append(f"{chk['name']}: {got} vs {chk['expected']}+-{chk['tol']}")
            else: print(f"  OK {chk['name']}: {got}")
    shutil.rmtree(run,ignore_errors=True)
    if fails: print("FAIL:",file=sys.stderr); [print("  -",f,file=sys.stderr) for f in fails]; return 2
    print("PASS: DSSAT ufga8201 reproduced the expected results."); return 0
if __name__=="__main__": raise SystemExit(main())
