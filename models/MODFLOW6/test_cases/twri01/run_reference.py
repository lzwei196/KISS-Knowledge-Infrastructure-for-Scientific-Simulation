#!/usr/bin/env python3
"""Run the official MODFLOW 6 example ex-gwf-twri01 (TWRI, 3 aquifers / 5 layers, 15x15 cells,
one steady-state stress period) in a clean dir and check expected.json.
Foundation case for the MODFLOW6 KI. Exit 0 PASS, 2 checks failed, 3 mf6 binary missing."""
import argparse, json, os, re, shutil, struct, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
HERE = Path(__file__).resolve().parent; EXP = json.loads((HERE / "expected.json").read_text())
_DEF = "KISSPATH_BINARIES/MODFLOW6/mf6.6.3_win64/bin/mf6.exe"
EXE = ".exe" if os.name == "nt" else ""

def read_heads(fp):
    """MODFLOW 6 binary head file -> list of (kstp, kper, totim, ilay, 2-D array)."""
    recs = []
    with open(fp, "rb") as f:
        while True:
            h = f.read(52)
            if len(h) < 52: break
            kstp, kper = struct.unpack("<ii", h[:8]); pertim, totim = struct.unpack("<dd", h[8:24])
            ncol, nrow, ilay = struct.unpack("<iii", h[40:52])
            a = np.frombuffer(f.read(8 * ncol * nrow), dtype="<f8").reshape(nrow, ncol)
            recs.append((kstp, kper, totim, ilay, a))
    return recs

def observe(run, cp):
    obs = {"normal_termination": int("Normal termination of simulation" in cp.stdout)}
    lst = (run / "ex-gwf-twri01.lst").read_text(errors="replace") if (run / "ex-gwf-twri01.lst").is_file() else ""
    m = re.findall(r"PERCENT DISCREPANCY =\s+([-+\d.Ee]+)", lst)
    obs["abs_percent_discrepancy"] = max(abs(float(x)) for x in m) if m else float("nan")
    m = re.findall(r"TOTAL IN =\s+([-+\d.Ee]+)\s+TOTAL IN =\s+([-+\d.Ee]+)", lst)
    obs["total_in_rate"] = float(m[-1][1]) if m else float("nan")
    m = re.findall(r"DRN =\s+([-+\d.Ee]+)\s+DRN =\s+([-+\d.Ee]+)", lst)   # IN block first, OUT block second
    obs["drain_out_rate"] = float(m[1][1]) if len(m) >= 2 else float("nan")
    hds = run / "ex-gwf-twri01.hds"
    if hds.is_file():
        recs = read_heads(hds); obs["n_head_records"] = len(recs)
        lay = {r[3]: r[4] for r in recs}
        if 1 in lay: obs["head_layer1_max"] = float(lay[1].max()); obs["head_layer1_mean"] = float(lay[1].mean())
        if 5 in lay: obs["head_layer5_min"] = float(lay[5].min())
    else:
        obs["n_head_records"] = 0
    return obs

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--modflow6-bin"); ap.add_argument("--dump", action="store_true")
    a = ap.parse_args()
    b = next((c for c in (a.modflow6_bin, os.environ.get("MODFLOW6_BIN"), os.environ.get("MF6_BIN"),
                          shutil.which("mf6" + EXE), _DEF) if c and Path(c).exists()), None)
    if not b:
        print("MISSING DEPENDENCY: mf6 binary not found (set MODFLOW6_BIN). NOT run.", file=sys.stderr); return 3
    run = Path(tempfile.mkdtemp(prefix="mf6_twri01_"))
    for f in (HERE / "inputs").iterdir(): shutil.copy(f, run / f.name)
    try:
        cp = subprocess.run([str(Path(b).resolve())], cwd=run, stdin=subprocess.DEVNULL, capture_output=True,
                            text=True, timeout=300)
        obs = observe(run, cp)
    finally:
        shutil.rmtree(run, ignore_errors=True)
    if a.dump: print(json.dumps(obs, indent=2)); return 0
    fails = []
    if not obs["normal_termination"]: fails.append(f"no 'Normal termination of simulation' on stdout (rc={cp.returncode})")
    for chk in EXP["numeric_checks"]:
        v = obs.get(chk["name"]); e = chk["expected"]; tol = chk.get("tol", 0)
        if v is None or v != v or abs(v - e) > tol: fails.append(f"{chk['name']}: {v} vs {e}+/-{tol}")
        else: print(f"  OK {chk['name']}: {v}")
    if fails:
        print("FAIL:", file=sys.stderr); [print("  -", f, file=sys.stderr) for f in fails]; return 2
    print("PASS: MODFLOW6 twri01 reproduced the expected results."); return 0

if __name__ == "__main__": raise SystemExit(main())
