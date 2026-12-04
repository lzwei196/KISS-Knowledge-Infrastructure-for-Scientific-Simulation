#!/usr/bin/env python3
"""Route a synthetic 5-reach storm through RAPID in a clean dir and check expected.json.

Foundation case for the RAPID KI. The KI's own tools/generate_namelist.py writes the
namelist and tools/run_rapid.py runs the engine (IS_opt_run=1, IS_opt_routing=1:
matrix Muskingum solved by PETSc). Qout.nc is then checked two ways: against the
values recorded in expected.json, and against an independent numpy implementation of
RAPID's Muskingum scheme (C1/C2/C3 from k, x and ZS_dtR; Qout is the mean of the
sub-step flows over each ZS_TauR). Exit 0 PASS, 2 checks failed, 3 rapid binary missing.
"""
import argparse, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
import netCDF4

HERE = Path(__file__).resolve().parent
EXP = json.loads((HERE / "expected.json").read_text())
TOOLS = HERE.parents[1] / "tools"
_DEF = ("KISSPATH_BINARIES/RAPID/source/repo/src/rapid.exe" if os.name == "nt"  # the Windows lock's build
        else "KISSPATH_BINARIES/RAPID/source/repo/src/rapid")
INPUTS = ("rapid_connect.csv", "riv_bas_id.csv", "k.csv", "x.csv", "Vlat.nc")
SIM = EXP["simulation"]


def muskingum(connect, bas, k, x, vlat, tau_r, dt_r):
    """RAPID's IS_opt_routing=1 scheme in numpy: (I - C1 N) Q = C1 Qe + C2 (N Qp + Qe) + C3 Qp."""
    pos = {r: i for i, r in enumerate(bas)}
    n = len(bas)
    net = np.zeros((n, n))
    for rid, down in connect:
        if down in pos and rid in pos:
            net[pos[down], pos[rid]] = 1.0
    den = k * (1 - x) + dt_r / 2
    c1, c2, c3 = (dt_r / 2 - k * x) / den, (dt_r / 2 + k * x) / den, (k * (1 - x) - dt_r / 2) / den
    a = np.eye(n) - c1[:, None] * net
    q = np.zeros(n)
    sub = int(round(tau_r / dt_r))
    out = []
    for step in vlat:
        qe = step / tau_r
        bar = np.zeros(n)
        for _ in range(sub):
            bar += q / sub
            q = np.linalg.solve(a, c2 * (net @ q) + (c1 + c2) * qe + c3 * q)
        out.append(bar)
    return np.array(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rapid-bin")
    a = ap.parse_args()
    b = next((c for c in (a.rapid_bin, os.environ.get("RAPID_BIN"), shutil.which("rapid"), _DEF)
              if c and Path(c).exists()), None)
    if not b:
        print("MISSING DEPENDENCY: rapid binary not found (set RAPID_BIN or --rapid-bin). NOT run.", file=sys.stderr)
        return 3
    run = Path(tempfile.mkdtemp(prefix="rapid_m5_"))
    for f in INPUTS:
        shutil.copy(HERE / "inputs" / f, run / f)
    fails = []
    gen = subprocess.run([sys.executable, str(TOOLS / "generate_namelist.py"),
                          "--rapid_connect", "rapid_connect.csv", "--riv_bas_id", "riv_bas_id.csv",
                          "--k_file", "k.csv", "--x_file", "x.csv", "--vlat_file", "Vlat.nc",
                          "--qout_file", "Qout.nc", "--tau_m", str(SIM["ZS_TauM"]), "--dt_m", str(SIM["ZS_dtM"]),
                          "--tau_r", str(SIM["ZS_TauR"]), "--dt_r", str(SIM["ZS_dtR"]), "--output", "rapid_namelist"],
                         cwd=run, capture_output=True, text=True, timeout=120)
    if gen.returncode != 0:
        fails.append(f"generate_namelist.py failed (rc={gen.returncode}): {(gen.stdout + gen.stderr)[-400:]}")
    else:
        cp = subprocess.run([sys.executable, str(TOOLS / "run_rapid.py"), "--rapid_bin", str(Path(b).resolve()),
                             "--namelist", str(run / "rapid_namelist"), "--work_dir", str(run), "--timeout", "600"],
                            capture_output=True, text=True, timeout=900)
        report = cp.stdout[cp.stdout.find("{"):] if "{" in cp.stdout else ""
        status = json.loads(report).get("status") if report else None
        if cp.returncode != 0 or status != "success" or not (run / "Qout.nc").is_file():
            fails.append(f"run_rapid.py: status={status} rc={cp.returncode}: {(cp.stdout + cp.stderr)[-600:]}")
        else:
            print("  ran rapid through tools/run_rapid.py")
    if not fails:
        with netCDF4.Dataset(run / "Qout.nc") as d:
            q = np.asarray(d["Qout"][:], dtype=float)
            rivid = [int(v) for v in d["rivid"][:]]
        with netCDF4.Dataset(run / "Vlat.nc") as d:
            vlat_all = np.asarray(d["m3_riv"][:], dtype=float)
            vids = [int(v) for v in d["rivid"][:]]
        connect = [tuple(int(v) for v in line.replace(",", " ").split()[:2])
                   for line in (run / "rapid_connect.csv").read_text().splitlines() if line.strip()]
        bas = [int(v) for v in (run / "riv_bas_id.csv").read_text().split()]
        k = np.loadtxt(run / "k.csv")
        x = np.loadtxt(run / "x.csv")
        vlat = vlat_all[:, [vids.index(r) for r in bas]]
        ref = muskingum(connect, bas, k, x, vlat, SIM["ZS_TauR"], SIM["ZS_dtR"])
        outlet = rivid.index(SIM["outlet"])
        got = {
            "n_time": q.shape[0], "n_rivid": q.shape[1],
            "outlet_peak_m3s": float(q[:, outlet].max()),
            "outlet_peak_step": int(q[:, outlet].argmax()),
            "outlet_mean_m3s": float(q[:, outlet].mean()),
            "outlet_volume_fraction": float(q[:, outlet].sum() * SIM["ZS_TauR"] / vlat.sum()),
            "max_abs_diff_vs_numpy_m3s": float(np.abs(q - ref[:, [bas.index(r) for r in rivid]]).max()),
        }
        for c in EXP["numeric_checks"]:
            v = got[c["name"]]
            if abs(v - c["expected"]) > c["tol"]:
                fails.append(f"{c['name']}: {v:.6g} vs {c['expected']}+-{c['tol']}")
            else:
                print(f"  OK {c['name']}: {v:.6g}")
    shutil.rmtree(run, ignore_errors=True)
    if fails:
        print("FAIL:", file=sys.stderr)
        for f in fails:
            print("  -", f, file=sys.stderr)
        return 2
    print("PASS: RAPID muskingum_5reach reproduced the expected results.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
