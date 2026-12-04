#!/usr/bin/env python3
"""Run the official CE-QUAL-W2 v5 DeGray example in a clean dir and check expected.json.
Foundation test case for the CE_QUAL_W2 KI. inputs/ are the unmodified distribution
files; prepare_example_linux.py (shipped with CE-QUAL-W2 v5) does the authentic
Linux prep — flatten InputFiles/ and add case-fix symlinks — then w2_v5 runs.
On Windows the official w2_v5.exe reads the distribution layout as shipped (the
InputFiles folder paths in w2_con.csv), so no prep runs there; it is a GUI-subsystem
build that prints nothing, keeps its status window open after "Normal termination"
and shows run-time errors in a dialog, so the run is watched through the files it
writes (snp.opt carries the termination line, w2.err a stop reason) and ended by
the runner (ki_tools_common.windowed_engine). The official example ships the empty
output folders DeGrayFish_habitat/ and DeGraydiag/, which a file manifest cannot
carry; they are created before the run, as the KI's run_w2.py does.
Exit 0 PASS, 2 checks failed, 3 w2_v5 missing (reported, not skipped)."""
import argparse, json, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path
HERE=Path(__file__).resolve().parent; EXP=json.loads((HERE/"expected.json").read_text())
PREP=HERE/"prepare_example_linux.py"
_DEF="KISSPATH_BINARIES/ce_qual_w2/bin/w2_v5"
WINDOWS=os.name=="nt"
TERMINATION_FILE="snp.opt"   # the v5 snapshot output ends with the same "Normal termination at ..." line the Linux build prints
def find_bin(a):
    for c in (a, os.environ.get("W2_BIN"), shutil.which("w2_v5"), _DEF, _DEF+".exe"):
        if c and Path(c).exists(): return c
    return None
def output_folders(run):
    """Folders named by '.\folder\file' paths in the w2_*.npt/csv configuration files (ensure_output_dirs)."""
    bs=chr(92); created=[]
    for cfg in list(run.glob("w2_*.npt"))+list(run.glob("w2_*.csv")):
        for line in cfg.read_text(errors="replace").splitlines():
            for token in line.replace('"',"'").split("'"):
                token=token.strip()
                if token.startswith("."+bs) and token.count(bs)>=2:
                    folder=token.split(bs)[1].strip()
                    if folder and folder not in (".","..") and not (run/folder).exists():
                        (run/folder).mkdir(); created.append(folder)
    return created
def run_windows(b, run, timeout):
    """Watch the GUI build through its files; returns (terminated_normally, text)."""
    try:
        from ki_tools_common.windowed_engine import run_windowed_engine, ensure_output_dirs
        ensure_output_dirs(run, list(run.glob("w2_*.npt"))+list(run.glob("w2_*.csv")))
        r=run_windowed_engine([b], run, done_markers=[(TERMINATION_FILE, EXP["stdout_contains"])], error_files=["w2.err"], timeout=timeout)
        return r["status"]=="completed", f"{r['status']}: {r['detail']}"
    except ImportError:
        pass
    output_folders(run)
    marker=run/TERMINATION_FILE; started=time.monotonic()
    proc=subprocess.Popen([b], cwd=run, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        while proc.poll() is None and time.monotonic()-started<timeout:
            if marker.is_file() and EXP["stdout_contains"].encode() in marker.read_bytes()[-65536:]: break
            if (run/"w2.err").is_file() and (run/"w2.err").stat().st_size: break
            time.sleep(2)
    finally:
        if proc.poll() is None: proc.kill(); proc.wait()
    if marker.is_file() and EXP["stdout_contains"].encode() in marker.read_bytes()[-65536:]: return True, "completed"
    if (run/"w2.err").is_file() and (run/"w2.err").stat().st_size: return False, "w2.err: "+(run/"w2.err").read_text(errors="replace")[:300]
    return False, f"no '{EXP['stdout_contains']}' in {TERMINATION_FILE} within {timeout} s (rc={proc.returncode})"
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--w2-bin"); ap.add_argument("--timeout",type=int,default=600); a=ap.parse_args()
    b=find_bin(a.w2_bin)
    if not b:
        print("MISSING DEPENDENCY: w2_v5 binary not found (set W2_BIN). NOT run.",file=sys.stderr); return 3
    run=Path(tempfile.mkdtemp(prefix="w2_degray_"))
    shutil.copytree(HERE/"inputs", run, dirs_exist_ok=True)
    fails=[]
    if WINDOWS:
        ok,text=run_windows(b, run, a.timeout)
        if not ok: fails.append(f"no '{EXP['stdout_contains']}' in {TERMINATION_FILE}: {text}")
    else:
        subprocess.run([sys.executable, str(PREP), str(run)], capture_output=True, text=True, timeout=120)
        cp=subprocess.run([b],cwd=run,capture_output=True,text=True,timeout=a.timeout)
        if EXP["stdout_contains"] not in cp.stdout:
            fails.append(f"no '{EXP['stdout_contains']}' (rc={cp.returncode}); tail: {cp.stdout[-200:]}")
    for o in EXP["outputs_present"]:
        if not (run/o).is_file(): fails.append(f"missing output {o}")
    shutil.rmtree(run,ignore_errors=True)
    if fails:
        print("FAIL:",file=sys.stderr); [print("  -",f,file=sys.stderr) for f in fails]; return 2
    print("PASS: CE-QUAL-W2 DeGray reached Normal termination with expected outputs."); return 0
if __name__=="__main__": raise SystemExit(main())
