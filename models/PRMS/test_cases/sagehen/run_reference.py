#!/usr/bin/env python3
"""Run the official USGS PRMS 6.0.0 sample project "sagehen" (Sagehen Creek, California; station
climate distribution, control/sagehen.control) in a clean dir and check expected.json.
The shipped control file simulates 1980-10-01..1996-09-30; this case shortens the run to
1980-10-01..1983-09-30 and switches off the 25 MB animation and per-HRU files with PRMS's own
command-line "-set" mechanism (the one the sample's sagehen_restart batch files use), so the
inputs stay byte-identical to the distribution.
Foundation case for the PRMS KI. Exit 0 PASS, 2 checks failed, 3 prms binary missing."""
import argparse, json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
HERE = Path(__file__).resolve().parent; EXP = json.loads((HERE / "expected.json").read_text())
_DEF = "KISSPATH_BINARIES/PRMS/bin/prms.exe"
EXE = ".exe" if os.name == "nt" else ""
SET_ARGS = ["-set", "end_time", "1983,9,30,0,0,0", "-set", "aniOutON_OFF", "0", "-set", "nhruOutON_OFF", "0",
            "-set", "print_debug", "-1"]

def csv_rows(fp):
    rows = [ln.split(",") for ln in fp.read_text(errors="replace").splitlines() if ln.strip()]
    return [h.strip() for h in rows[0]], [[c.strip() for c in r] for r in rows[1:]]

def observe(run, cp):
    out = run / "output"; obs = {}
    txt = (out / "sagehen.out").read_text(errors="replace") if (out / "sagehen.out").is_file() else ""
    obs["model_output_complete"] = int("Execution elapsed time" in txt)
    m = re.search(r"Total for run\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)", txt)
    if m: obs["total_precip_in"], obs["total_et_in"] = float(m.group(1)), float(m.group(2))
    sv = out / "statvar.dat"
    if sv.is_file():
        lines = sv.read_text(errors="replace").splitlines(); nvar = int(lines[0].split()[0])
        data = [ln.split() for ln in lines[1 + nvar:] if ln.strip()]
        obs["statvar_rows"] = len(data); obs["statvar_nvars"] = nvar
    else:
        obs["statvar_rows"] = 0
    bo = out / "basinOut.csv"
    if bo.is_file():
        hdr, data = csv_rows(bo); ci = hdr.index("basin_cfs")
        q = np.array([float(r[ci]) for r in data])
        obs["basinout_rows"] = len(data); obs["basin_cfs_mean"] = float(q.mean()); obs["basin_cfs_max"] = float(q.max())
        obs["basin_cfs_last"] = float(q[-1]); obs["basinout_first_date"], obs["basinout_last_date"] = data[0][0], data[-1][0]
    else:
        obs["basinout_rows"] = 0
    return obs

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--prms-bin"); ap.add_argument("--dump", action="store_true")
    a = ap.parse_args()
    b = next((c for c in (a.prms_bin, os.environ.get("PRMS_BIN"), shutil.which("prms" + EXE), _DEF)
              if c and Path(c).exists()), None)
    if not b:
        print("MISSING DEPENDENCY: prms binary not found (set PRMS_BIN). NOT run.", file=sys.stderr); return 3
    run = Path(tempfile.mkdtemp(prefix="prms_sagehen_"))
    shutil.copytree(HERE / "inputs" / "input", run / "input"); shutil.copytree(HERE / "inputs" / "control", run / "control")
    (run / "output").mkdir()
    try:
        cp = subprocess.run([str(Path(b).resolve()), os.path.join("control", "sagehen.control")] + SET_ARGS, cwd=run,
                            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=600)
        obs = observe(run, cp)
    finally:
        shutil.rmtree(run, ignore_errors=True)
    if a.dump: print(json.dumps(obs, indent=2)); return 0
    fails = []
    if not obs["model_output_complete"]: fails.append(f"output/sagehen.out has no 'Execution elapsed time' (rc={cp.returncode})")
    for k in ("basinout_first_date", "basinout_last_date"):
        if obs.get(k) != EXP[k]: fails.append(f"{k}: {obs.get(k)} vs {EXP[k]}")
    for chk in EXP["numeric_checks"]:
        v = obs.get(chk["name"]); e = chk["expected"]; tol = chk.get("tol", 0)
        if v is None or v != v or abs(v - e) > tol: fails.append(f"{chk['name']}: {v} vs {e}+/-{tol}")
        else: print(f"  OK {chk['name']}: {v}")
    if fails:
        print("FAIL:", file=sys.stderr); [print("  -", f, file=sys.stderr) for f in fails]; return 2
    print("PASS: PRMS sagehen reproduced the expected results."); return 0

if __name__ == "__main__": raise SystemExit(main())
