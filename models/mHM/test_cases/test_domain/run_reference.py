#!/usr/bin/env python3
"""Run mHM's official test_domain (Mosel basin, 24 km hydrology/routing resolution, 1990-1993,
E-OBS forcing, gauge 398) in a clean dir with the repository's own mhm.nml and check expected.json.
Foundation case for the mHM KI. Exit 0 PASS, 2 checks failed, 3 mhm binary missing."""
import argparse, json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
HERE = Path(__file__).resolve().parent; EXP = json.loads((HERE / "expected.json").read_text())
_DEF = "KISSPATH_BINARIES/mHM/build/mhm.exe"
EXE = ".exe" if os.name == "nt" else ""

def observe(run, cp):
    obs = {"finished": int("mHM: Finished!" in cp.stdout)}
    m = re.search(r"NSE of daily discharge \(gauge #1\):\s*([-\d.]+)", cp.stdout); obs["nse_stdout"] = float(m.group(1)) if m else float("nan")
    m = re.search(r"KGE of daily discharge \(gauge #1\):\s*([-\d.]+)", cp.stdout); obs["kge_stdout"] = float(m.group(1)) if m else float("nan")
    dd = run / "output_b1" / "daily_discharge.out"
    if dd.is_file():
        lines = dd.read_text(errors="replace").splitlines(); hdr = lines[0].split()
        data = np.array([[float(x) for x in ln.split()] for ln in lines[1:] if ln.strip()])
        qs = data[:, hdr.index("Qsim_0000000398")]; qo = data[:, hdr.index("Qobs_0000000398")]
        obs["discharge_rows"] = int(data.shape[0]); obs["qsim_mean"] = float(qs.mean()); obs["qsim_max"] = float(qs.max())
        obs["qsim_last"] = float(qs[-1]); obs["qsim_first"] = float(qs[0])
        ok = qo > -9000; obs["nse_recomputed"] = float(1 - ((qs[ok] - qo[ok]) ** 2).sum() / ((qo[ok] - qo[ok].mean()) ** 2).sum())
    else:
        obs["discharge_rows"] = 0
    for f in ("discharge.nc", "mHM_Fluxes_States.nc", "mRM_Fluxes_States.nc"):
        obs["exists_" + f] = int((run / "output_b1" / f).is_file())
    return obs

def make_workdir():
    """mkdtemp(), but not in a directory where the OS reports a regular file as also existing with a trailing
    separator ("mhm.nml/"): mHM's FORCES library uses that inquire to tell files from directories and then
    refuses every input file. Some Windows temp folders behave like this (filter drivers); fall back to a
    temp dir under the user's home in that case."""
    run = Path(tempfile.mkdtemp(prefix="mhm_test_domain_"))
    probe = run / "probe.txt"; probe.write_text("x")
    try:
        os.stat(str(probe) + os.sep); affected = True
    except OSError:
        affected = False
    probe.unlink()
    if affected:
        shutil.rmtree(run, ignore_errors=True)
        run = Path(tempfile.mkdtemp(prefix="mhm_test_domain_", dir=Path.home()))
        print(f"  note: system temp dir reports 'file{os.sep}' as existing (mHM would refuse its inputs); running in {run.name} under the home directory")
    return run

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--mhm-bin"); ap.add_argument("--dump", action="store_true")
    a = ap.parse_args()
    b = next((c for c in (a.mhm_bin, os.environ.get("MHM_BIN"), shutil.which("mhm" + EXE), _DEF)
              if c and Path(c).exists()), None)
    if not b:
        print("MISSING DEPENDENCY: mhm binary not found (set MHM_BIN). NOT run.", file=sys.stderr); return 3
    run = make_workdir()
    for f in (HERE / "inputs").glob("*.nml"): shutil.copy(f, run / f.name)
    shutil.copytree(HERE / "inputs" / "input", run / "input"); (run / "output_b1").mkdir(); (run / "restart").mkdir()
    try:
        cp = subprocess.run([str(Path(b).resolve())], cwd=run, stdin=subprocess.DEVNULL, capture_output=True,
                            text=True, timeout=600)
        obs = observe(run, cp)
    finally:
        shutil.rmtree(run, ignore_errors=True)
    if a.dump: print(json.dumps(obs, indent=2)); return 0
    fails = []
    if not obs["finished"]: fails.append(f"no 'mHM: Finished!' on stdout (rc={cp.returncode})")
    for f in ("discharge.nc", "mHM_Fluxes_States.nc", "mRM_Fluxes_States.nc"):
        if not obs["exists_" + f]: fails.append(f"output_b1/{f} missing")
    for chk in EXP["numeric_checks"]:
        v = obs.get(chk["name"]); e = chk["expected"]; tol = chk.get("tol", 0)
        if v is None or v != v or abs(v - e) > tol: fails.append(f"{chk['name']}: {v} vs {e}+/-{tol}")
        else: print(f"  OK {chk['name']}: {v}")
    if fails:
        print("FAIL:", file=sys.stderr); [print("  -", f, file=sys.stderr) for f in fails]; return 2
    print("PASS: mHM test_domain reproduced the expected results."); return 0

if __name__ == "__main__": raise SystemExit(main())
