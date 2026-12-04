#!/usr/bin/env python3
"""Run ForeFire's official command-line test tests/runff (three ignitions on the Corsican landscape of
data.nc, Rothermel propagation, 2400 s of spread, state saved to to_reload.ff, then reloaded and
propagated 1200 s more and exported as KML) in a clean dir and check expected.json.
real_case.ff is run as shipped minus its first line, systemExec[bash check_data_nc.bash] (a git-LFS
integrity re-download step; data.nc is pinned by sha256 in manifest.json instead).
Foundation case for the ForeFire KI. Exit 0 PASS, 2 checks failed, 3 forefire binary missing."""
import argparse, json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
HERE = Path(__file__).resolve().parent; EXP = json.loads((HERE / "expected.json").read_text())
_DEF = "KISSPATH_BINARIES/ForeFire/source/repo/bin/forefire.exe"
EXE = ".exe" if os.name == "nt" else ""

def kml_points(fp):
    t = fp.read_text(errors="replace"); c = " ".join(re.findall(r"<coordinates>(.*?)</coordinates>", t, re.S))
    return np.array([[float(x) for x in p.split(",")] for p in c.split()])

def observe(run, cp1, cp2):
    obs = {"rc_real_case": cp1.returncode, "rc_reload_case": cp2.returncode}
    nc = run / "ForeFire.0.nc"; obs["nc_bytes"] = nc.stat().st_size if nc.is_file() else 0
    rl = run / "to_reload.ff"; obs["reload_state_bytes"] = rl.stat().st_size if rl.is_file() else 0
    obs["reload_state_firenodes"] = rl.read_text(errors="replace").count("FireNode[") if rl.is_file() else 0
    kml = run / "real_case.kml"
    if kml.is_file():
        p = kml_points(kml); obs["kml_points"] = int(len(p))
        obs["kml_mean_lon"], obs["kml_mean_lat"] = float(p[:, 0].mean()), float(p[:, 1].mean())
        obs["kml_min_lon"], obs["kml_max_lon"] = float(p[:, 0].min()), float(p[:, 0].max())
        obs["kml_min_lat"], obs["kml_max_lat"] = float(p[:, 1].min()), float(p[:, 1].max())
    else:
        obs["kml_points"] = 0
    return obs

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--forefire-bin"); ap.add_argument("--dump", action="store_true")
    a = ap.parse_args()
    b = next((c for c in (a.forefire_bin, os.environ.get("FOREFIRE_BIN"), shutil.which("forefire" + EXE), _DEF)
              if c and Path(c).exists()), None)
    if not b:
        print("MISSING DEPENDENCY: forefire binary not found (set FOREFIRE_BIN). NOT run.", file=sys.stderr); return 3
    run = Path(tempfile.mkdtemp(prefix="forefire_runff_"))
    for f in ("data.nc", "fuels.csv", "params.ff", "reload_case.ff"): shutil.copy(HERE / "inputs" / f, run / f)
    lines = (HERE / "inputs" / "real_case.ff").read_text().splitlines()
    (run / "real_case.ff").write_text("\n".join(ln for ln in lines if not ln.startswith("systemExec[")) + "\n")
    try:
        exe = str(Path(b).resolve())
        # ForeFire resolves ForeFireDataDirectory=. through $PWD when that variable exists (POSIX shells export
        # it); make it agree with the working directory so the data is looked up in the run dir.
        env = dict(os.environ); env["PWD"] = str(run)
        kw = dict(cwd=run, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300)
        cp1 = subprocess.run([exe, "-i", "real_case.ff"], **kw)
        cp2 = subprocess.run([exe, "-i", "reload_case.ff"], **kw)
        obs = observe(run, cp1, cp2)
    finally:
        shutil.rmtree(run, ignore_errors=True)
    if a.dump: print(json.dumps(obs, indent=2)); return 0
    fails = []
    if obs["rc_real_case"] != 0 or obs["rc_reload_case"] != 0: fails.append(f"forefire exit codes {obs['rc_real_case']}/{obs['rc_reload_case']}")
    if obs["nc_bytes"] < EXP["nc_min_bytes"]: fails.append(f"ForeFire.0.nc {obs['nc_bytes']} bytes < {EXP['nc_min_bytes']}")
    if obs["reload_state_bytes"] == 0: fails.append("to_reload.ff not written")
    for chk in EXP["numeric_checks"]:
        v = obs.get(chk["name"]); e = chk["expected"]; tol = chk.get("tol", 0)
        if v is None or v != v or abs(v - e) > tol: fails.append(f"{chk['name']}: {v} vs {e}+/-{tol}")
        else: print(f"  OK {chk['name']}: {v}")
    if fails:
        print("FAIL:", file=sys.stderr); [print("  -", f, file=sys.stderr) for f in fails]; return 2
    print("PASS: ForeFire runff reproduced the expected results."); return 0

if __name__ == "__main__": raise SystemExit(main())
