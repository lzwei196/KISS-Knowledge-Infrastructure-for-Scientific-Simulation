#!/usr/bin/env python3
"""Run ESMF_RegridWeightGen on two tiny SCRIP grids in a clean dir and check expected.json.

Foundation case for the ESMF KI. inputs/ holds two synthetic global lat-lon grids in SCRIP
format (src 4 x 8 cells, dst 3 x 6 cells; generated once with netCDF4 from the lock's own
environment, see README). The engine computes bilinear regridding weights:
    ESMF_RegridWeightGen -s src_grid_4x8.nc -d dst_grid_3x6.nc -m bilinear -w weights.nc
Checks: the program's "Completed weight generation successfully." line, weights.nc exists, the
number of sparse-matrix entries n_s, grid sizes n_a/n_b, every weight in [0, 1], and every
destination cell's row sum of S equal to 1 (bilinear weights of a fully covered global grid).
weights.nc is read with the netCDF4 module of the python interpreter that ships inside the
ESMF environment (env/python.exe or env/bin/python; part of the lock's runtime closure).

Lookup: --esmf-bin, $ESMF_BIN, $ESMF_REGRIDWEIGHTGEN_BIN, ESMF_RegridWeightGen on PATH, then
the lock's literal default. The conda environment's library directories are prepended to PATH
(the exe needs netcdf.dll and friends from env/Library/bin on Windows).
Exit 0 PASS, 2 checks failed, 3 engine missing.
"""
import argparse, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = json.loads((HERE / "expected.json").read_text())
_DEF = "KISSPATH_BINARIES/ESMF/env/Library/bin/ESMF_RegridWeightGen"
SRC, DST, WGT = "src_grid_4x8.nc", "dst_grid_3x6.nc", "weights.nc"

READ_WEIGHTS = r'''
import json, sys
import numpy as np, netCDF4
d = netCDF4.Dataset(sys.argv[1])
S = np.asarray(d["S"][:], dtype=float); row = np.asarray(d["row"][:], dtype=int)
n_b = d.dimensions["n_b"].size
rs = np.zeros(n_b); np.add.at(rs, row - 1, S)
print("WEIGHTS=" + json.dumps({"n_a": d.dimensions["n_a"].size, "n_b": n_b, "n_s": d.dimensions["n_s"].size,
      "s_min": float(S.min()), "s_max": float(S.max()), "s_sum": float(S.sum()),
      "row_sum_min": float(rs.min()), "row_sum_max": float(rs.max())}))
'''


def env_root(exe):
    """The conda environment holding the exe (has python.exe or bin/python)."""
    for p in Path(exe).resolve().parents:
        if (p / "python.exe").is_file() or (p / "bin" / "python").is_file():
            return p
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--esmf-bin", help="ESMF_RegridWeightGen executable")
    a, _ = ap.parse_known_args()
    exe = next((c for c in (a.esmf_bin, os.environ.get("ESMF_BIN"), os.environ.get("ESMF_REGRIDWEIGHTGEN_BIN"),
                            shutil.which("ESMF_RegridWeightGen"), _DEF) if c and Path(c).is_file()), None)
    if not exe:
        print("MISSING DEPENDENCY: ESMF_RegridWeightGen not found (set ESMF_BIN or --esmf-bin). NOT run.", file=sys.stderr)
        return 3
    exe = str(Path(exe).resolve())
    env = dict(os.environ)
    root = env_root(exe)
    pre = [str(Path(exe).parent)]
    py = None
    if root:
        pre = [str(root / d) for d in ("", "Library/mingw-w64/bin", "Library/usr/bin", "Library/bin", "Library/lib",
                                      "Scripts", "bin")] + pre
        mk = root / "Library" / "lib" / "esmf.mk"
        if not mk.is_file():
            mk = root / "lib" / "esmf.mk"
        if mk.is_file():
            env["ESMFMKFILE"] = str(mk)
        py = next((str(c) for c in (root / "python.exe", root / "bin" / "python") if c.is_file()), None)
    env["PATH"] = os.pathsep.join(pre + [env.get("PATH", "")])
    print(f"  engine: {exe}")
    run = Path(tempfile.mkdtemp(prefix="esmf_rwg_"))
    fails, got = [], {}
    try:
        shutil.copy(HERE / "inputs" / SRC, run / SRC)
        shutil.copy(HERE / "inputs" / DST, run / DST)
        cp = subprocess.run([exe, "-s", SRC, "-d", DST, "-m", "bilinear", "-w", WGT], cwd=run, env=env,
                            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300)
        got["rc"] = cp.returncode
        if EXP["stdout_contains"] not in cp.stdout:
            fails.append(f"no '{EXP['stdout_contains']}' on stdout (rc={cp.returncode}): "
                         f"{(cp.stdout + cp.stderr)[-400:]}")
        else:
            print(f"  OK program says: {EXP['stdout_contains']}")
        if not (run / WGT).is_file():
            fails.append(f"{WGT} not written")
        elif not fails:
            reader = py or sys.executable
            cp2 = subprocess.run([reader, "-I", "-c", READ_WEIGHTS, str(run / WGT)], cwd=run, env=env,
                                 stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300)
            line = next((l for l in cp2.stdout.splitlines() if l.startswith("WEIGHTS=")), None)
            if cp2.returncode != 0 or not line:
                fails.append(f"could not read {WGT} with {reader} (rc={cp2.returncode}): {cp2.stderr[-400:]}")
            else:
                got.update(json.loads(line[8:]))
                print(f"  read {WGT}: n_s={got['n_s']} (n_a={got['n_a']}, n_b={got['n_b']})")
    finally:
        shutil.rmtree(run, ignore_errors=True)
    if not fails:
        for c in EXP["numeric_checks"]:
            v = got.get(c["name"])
            if v is None:
                fails.append(f"{c['name']}: not produced")
            elif abs(v - c["expected"]) > c["tol"]:
                fails.append(f"{c['name']}: {v:.8g} vs {c['expected']}+-{c['tol']}")
            else:
                print(f"  OK {c['name']}: {v:.8g}")
    if fails:
        print("FAIL:", file=sys.stderr)
        for f in fails:
            print("  -", f, file=sys.stderr)
        return 2
    print("PASS: ESMF scrip_bilinear_4x8_to_3x6 reproduced the expected results.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
