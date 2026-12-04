#!/usr/bin/env python3
"""Run the official pyGIMLi example "2D ERT modelling and inversion" and check expected.json.

Foundation case for the pyGIMLi KI. Steps:
  1. Copy the unmodified official script (doc/examples/3_ert/plot_01_ert_2d_mod_inv.py)
     to a fresh temp dir and run it with the pyGIMLi Python (non-GUI matplotlib backend).
     The script builds the model, simulates dipole-dipole data with a fixed noise seed
     (seed=1337), writes simple.dat, runs two inversions and checks its own official
     asserts (chi^2 ~ 0.7 and ~ 1.4). A small driver runs it with runpy, records the
     values the script's own asserts see (the asserts still run unchanged) and reads the
     final objects; the script text is not changed.
  2. Invert the script's simple.dat again through the KI tool tools/run_pygimli.py
     (lam=20, the same call as the script's first inversion), then read the result
     with the KI tool tools/parse_gimli_output.py.
  3. Compare with expected.json: recorded anchors (numeric_checks), the upstream asserts
     (official_checks) and case-owned physics checks (physics_checks: chi^2 of the
     first inversion in the noise-fit band, the two synthetic anomalies recovered in
     the inverted model, KI tool and script agree).

The official example needs scipy: mt.createPolygon(..., interpolate='spline') falls back
to a degenerate one-node polygon without it (pygimli only prints a note), the region
marker of the 25 Ohm m body then lands on the surface and the whole top layer becomes
25 Ohm m. The simulated data are then wrong (rhoa 30-67 instead of 43-104 Ohm m) and
the first inversion ends at chi^2 0.96, failing the upstream assert. A Python without
scipy is therefore an incomplete engine: exit 3 (MISSING DEPENDENCY), not a model
difference.

Exit 0 PASS, 2 checks failed, 3 pyGIMLi Python (with pygimli + scipy) missing.

Python lookup: --pygimli-python -> $PYGIMLI_PYTHON -> $PYGIMLI_BIN -> this interpreter
(if it imports pygimli) -> `python3` on PATH (if it imports pygimli) -> server default venv.
"""
import argparse, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = json.loads((HERE / "expected.json").read_text(encoding="utf-8"))
TOOLS = HERE.parents[1] / "tools"
RUN_TOOL = TOOLS / "run_pygimli.py"
PARSE_TOOL = TOOLS / "parse_gimli_output.py"
SCRIPT = "plot_01_ert_2d_mod_inv.py"
_DEF = "KISSPATH_INTERNAL_NOT_SHIPPED/auto_dissect/_work/pyGIMLi/venv/bin/python"
# the engine Python runs with PYTHONUTF8=1 (see main), so its output is decoded as UTF-8 whatever
# the console code page of the Python running this script is
TEXT = dict(capture_output=True, text=True, encoding="utf-8", errors="replace")

# The driver runs the official script unchanged. np.testing.assert_approx_equal is wrapped so
# the values the script's own two asserts see are recorded (mgr.inv is overwritten by the
# second inversion, so the first inversion's chi^2 is only visible at assert time); the
# original assert still runs, so an upstream failure still fails the script.
DRIVER = r'''
import json, runpy, sys
import matplotlib; matplotlib.use("Agg")
import numpy as np
from matplotlib.path import Path as MPath
asserts = []
_orig = np.testing.assert_approx_equal
def _recording_assert(actual, desired, significant=7, *a, **k):
    asserts.append({"actual": float(actual), "desired": float(desired), "significant": int(significant)})
    return _orig(actual, desired, significant, *a, **k)
np.testing.assert_approx_equal = _recording_assert
g = runpy.run_path(sys.argv[1], run_name="__main__")
mgr, data, inv, model, mesh, meshPD = g["mgr"], g["data"], g["inv"], g["model"], g["mesh"], g["meshPD"]
# recovery of the two synthetic anomalies in the first inversion (model inv on meshPD):
# ellipse (150 Ohm m) at (-5,-3) radii 4 x 1; polygon (25 Ohm m) with the script's vertices;
# both sit in layer 2 (75 Ohm m); layer 1 (100 Ohm m) is 0 to -1 m
inv_a = np.asarray(inv, dtype=float)
cc = np.array([[c.center().x(), c.center().y()] for c in meshPD.cells()])
in_ell = ((cc[:, 0] + 5.0) / 4.0) ** 2 + ((cc[:, 1] + 3.0) / 1.0) ** 2 <= 1.0
in_poly = MPath([(1, -4), (2, -1.5), (4, -2), (5, -2), (8, -3), (5, -3.5), (3, -4.5)]).contains_points(cc)
in_lay1 = (cc[:, 1] > -1.0) & (np.abs(cc[:, 0]) < 14.0)
first = [a for a in asserts if a["desired"] == 0.7]
print("RESULT_JSON " + json.dumps({
    "mesh_cells": mesh.cellCount(), "n_data": data.size(), "n_electrodes": data.sensorCount(),
    "rhoa_min": float(np.min(data["rhoa"])), "rhoa_max": float(np.max(data["rhoa"])),
    "inv_unstructured_ncells": len(inv),
    "inv_unstructured_min": float(np.min(inv)), "inv_unstructured_max": float(np.max(inv)),
    "inv_auto_chi2": first[0]["actual"] if first else float("nan"),
    "n_upstream_asserts": len(asserts),
    "anomaly_high_cells": int(in_ell.sum()), "anomaly_low_cells": int(in_poly.sum()),
    "anomaly_high_mean": float(inv_a[in_ell].mean()) if in_ell.any() else float("nan"),
    "anomaly_low_mean": float(inv_a[in_poly].mean()) if in_poly.any() else float("nan"),
    "layer1_mean": float(inv_a[in_lay1].mean()) if in_lay1.any() else float("nan"),
    "inv_grid_chi2": float(mgr.inv.chi2()), "inv_grid_rrms": float(mgr.inv.relrms()),
    "inv_grid_ncells": len(model),
    "inv_grid_min": float(np.min(model)), "inv_grid_max": float(np.max(model)),
}))
'''


def imports(py, modules):
    try:
        return subprocess.run([py, "-X", "utf8", "-c", "import " + ", ".join(modules)],
                              capture_output=True, timeout=120).returncode == 0
    except Exception:
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pygimli-python")
    a = ap.parse_args()
    cands = [a.pygimli_python, os.environ.get("PYGIMLI_PYTHON"), os.environ.get("PYGIMLI_BIN"),
             sys.executable, shutil.which("python3"), _DEF]
    cands = [c for c in cands if c and Path(c).exists()]
    py = next((c for c in cands if imports(c, ["pygimli"])), None)
    if not py:
        print("MISSING DEPENDENCY: no Python with pygimli found (set PYGIMLI_PYTHON or "
              "--pygimli-python). NOT run.", file=sys.stderr)
        return 3
    if not imports(py, ["scipy"]):
        print(f"MISSING DEPENDENCY: {py} imports pygimli but not scipy; the official example "
              "needs scipy (createPolygon interpolate='spline'), without it pygimli silently builds "
              "a wrong model (see README). Install scipy into that Python. NOT run.", file=sys.stderr)
        return 3
    # installed package versions (pygimli.__version__ follows git in the cwd, so not used)
    vcode = ("from importlib.metadata import version as v; "
             "print('pygimli', v('pygimli'), '+ pgcore', v('pgcore'), '+ scipy', v('scipy'))")
    ver = (subprocess.run([py, "-c", vcode], capture_output=True, text=True, encoding="utf-8",
                          errors="replace")
           .stdout.strip().splitlines() or ["?"])[-1]
    print(f"  {ver} via {py}")

    # PYTHONUTF8: pygimli prints 'chi²' while inverting; under a non-UTF-8 console code page
    # (e.g. GBK on Windows) that print raises UnicodeEncodeError and aborts the inversion.
    env = dict(os.environ, MPLBACKEND="Agg", PYTHONUTF8="1",
               OMP_NUM_THREADS=os.environ.get("OMP_NUM_THREADS", "4"))
    run = Path(tempfile.mkdtemp(prefix="pygimli_ert2d_"))
    fails, got = [], {}
    try:
        shutil.copy(HERE / "inputs" / SCRIPT, run / SCRIPT)
        (run / "driver.py").write_text(DRIVER)
        cp = subprocess.run([py, "driver.py", SCRIPT], cwd=run, env=env, **TEXT, timeout=1200)
        (run / "script.log").write_text(cp.stdout + cp.stderr, encoding="utf-8")
        line = [l for l in cp.stdout.splitlines() if l.startswith("RESULT_JSON ")]
        if cp.returncode != 0 or not line:
            fails.append(f"official script failed (rc={cp.returncode}); its own asserts or "
                         f"the run broke: {(cp.stdout + cp.stderr)[-600:]}")
        else:
            got.update(json.loads(line[0][len("RESULT_JSON "):]))
            print(f"  ran official script (its own {got.get('n_upstream_asserts')} chi^2 asserts passed)")

        if not fails:
            cp = subprocess.run([py, str(RUN_TOOL), "--data", "simple.dat", "--method", "ert",
                                 "--mode", "invert", "--lam", "20", "--max-iter", "20",
                                 "--output", "ki_results"], cwd=run, env=env, **TEXT, timeout=1200)
            if cp.returncode != 0:
                fails.append(f"KI run_pygimli.py failed (rc={cp.returncode}): {cp.stderr[-400:]}")
            else:
                cp = subprocess.run([py, str(PARSE_TOOL), "-r", "ki_results", "-m", "ert",
                                     "-o", "ki_parsed"], cwd=run, env=env, **TEXT, timeout=600)
                if cp.returncode != 0:
                    fails.append(f"KI parse_gimli_output.py failed (rc={cp.returncode}): "
                                 f"{cp.stderr[-400:]}")
                else:
                    print("  ran KI tools run_pygimli.py + parse_gimli_output.py")
                    m = json.loads((run / "ki_parsed" / "metrics.json").read_text(encoding="utf-8"))
                    meta = m["inversion_metadata"]
                    got.update({
                        "ki_status": 1 if meta["status"] == "success" else 0,
                        "ki_chi2": m["chi2"], "ki_iterations": meta["n_iterations"],
                        "ki_ncells": m["model_stats"]["n_cells"], "ki_ndata": meta["n_data"],
                        "ki_model_min": m["model_stats"]["min"],
                        "ki_model_max": m["model_stats"]["max"],
                        "ki_model_mean": m["model_stats"]["mean"],
                    })
                    got["ki_vs_script_chi2_diff"] = abs(got["ki_chi2"] - got["inv_auto_chi2"])
                    got["ki_vs_script_ncells_diff"] = abs(got["ki_ncells"] - got["inv_unstructured_ncells"])

        if not fails:
            for c in EXP["numeric_checks"]:
                v = got[c["name"]]
                if abs(v - c["expected"]) > c["tol"]:
                    fails.append(f"{c['name']}: {v:.6g} vs {c['expected']}±{c['tol']}")
                else:
                    print(f"  OK {c['name']}: {v:.6g}")
            for c in EXP["official_checks"]:
                v = got[c["name"]]
                if abs(v - c["expected"]) > c["tol"]:
                    fails.append(f"official {c['name']}: {v:.6g} vs {c['expected']}±{c['tol']}")
                else:
                    print(f"  OK official {c['name']}: {v:.4g} (upstream value {c['expected']})")
            for c in EXP["physics_checks"]:
                v = got[c["name"]]
                if not (v == v) or v < c["min"] or v > c["max"]:
                    fails.append(f"physics {c['name']}: {v:.6g} outside [{c['min']}, {c['max']}]")
                else:
                    print(f"  OK physics {c['name']}: {v:.6g} in [{c['min']}, {c['max']}]")
    finally:
        shutil.rmtree(run, ignore_errors=True)

    if fails:
        print("FAIL:", file=sys.stderr)
        for f in fails:
            print("  -", f, file=sys.stderr)
        return 2
    print("PASS: pyGIMLi 2D ERT modelling + inversion reproduced the expected results.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
