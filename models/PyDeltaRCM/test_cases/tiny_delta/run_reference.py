#!/usr/bin/env python3
"""Run pyDeltaRCM on a tiny seeded domain (600 m x 1200 m at dx = 50 m, 500 water and
500 sediment parcels, seed 42) for three 15000 s timesteps and check expected.json.

Foundation case for the PyDeltaRCM KI. The engine is the pyDeltaRCM package in the
Python interpreter that runs this script, so the engine check is the import: pyDeltaRCM
not importable -> exit 3. inputs/tiny.yaml is the model configuration (pyDeltaRCM YAML
format; keys as in the package's default.yml). The bed elevation grid eta of the model
object and the netCDF file the model writes (out/pyDeltaRCM_output.nc) give the anchors.
Exit 0 PASS, 2 checks failed, 3 pyDeltaRCM missing."""
import argparse, json, logging, os, shutil, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = json.loads((HERE / "expected.json").read_text())


def check(got, fails):
    dump = os.environ.get("REFERENCE_DUMP_JSON")
    if dump:
        Path(dump).write_text(json.dumps(got, indent=1))
    for c in EXP["numeric_checks"]:
        v = got.get(c["name"])
        if v is None or not abs(v - c["expected"]) <= c["tol"]:
            fails.append(f"{c['name']}: {v} vs {c['expected']} +/- {c['tol']}")
        else:
            print(f"  OK {c['name']}: {v:.8g}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pydeltarcm-bin", help="interpreter that carries pyDeltaRCM (informational: "
                    "this script must be run by that interpreter)")
    a = ap.parse_args()
    eng = a.pydeltarcm_bin or os.environ.get("PYDELTARCM_BIN") or sys.executable
    try:
        import importlib.metadata as md
        import numpy as np
        import pyDeltaRCM
    except ImportError as e:
        print(f"MISSING DEPENDENCY: pyDeltaRCM not importable from {sys.executable} ({e}); "
              f"engine hint: {eng}. NOT run.", file=sys.stderr)
        return 3
    print(f"  engine: pyDeltaRCM {md.version('pydeltarcm')} in {sys.executable}")

    run = Path(tempfile.mkdtemp(prefix="pydeltarcm_tiny_"))
    cwd0 = os.getcwd()
    fails, got = [], {}
    try:
        shutil.copytree(HERE / "inputs", run, dirs_exist_ok=True)
        os.chdir(run)
        n_steps = int(EXP["simulation"]["n_update_steps"])
        model = pyDeltaRCM.DeltaModel(input_file="tiny.yaml")
        for _ in range(n_steps):
            model.update()
        model.finalize()
        eta = np.asarray(model.eta, dtype=float)
        print(f"  ran {n_steps} update steps to t = {model.time} s on a {eta.shape[0]}x{eta.shape[1]} grid")
        got["model_time_s"] = float(model.time)
        got["grid_rows"] = float(eta.shape[0])
        got["grid_cols"] = float(eta.shape[1])
        got["eta_mean_m"] = float(eta.mean())
        got["eta_min_m"] = float(eta.min())
        got["eta_max_m"] = float(eta.max())
        got["eta_sum_m"] = float(eta.sum())
        nc = Path("out") / "pyDeltaRCM_output.nc"
        if not nc.is_file():
            fails.append("model did not write out/pyDeltaRCM_output.nc")
        else:
            got["netcdf_bytes_nonzero"] = float(nc.stat().st_size > 0)
            try:
                import netCDF4  # a pyDeltaRCM dependency; used only to read the model's own output
                with netCDF4.Dataset(str(nc)) as ds:
                    e = np.asarray(ds["eta"][:], dtype=float)
                    got["netcdf_eta_frames"] = float(e.shape[0])
                    got["netcdf_last_eta_mean_m"] = float(e[-1].mean())
                print(f"  OK output netCDF has {int(got['netcdf_eta_frames'])} eta frames")
            except ImportError:
                print("  note: netCDF4 not importable; netCDF frame checks skipped")
        # close the model's log file so the temp dir can be removed on Windows
        for h in list(getattr(model, "logger", logging.getLogger()).handlers):
            h.close()
        logging.shutdown()
        check(got, fails)
    finally:
        os.chdir(cwd0)
        shutil.rmtree(run, ignore_errors=True)

    if fails:
        print("FAIL:", file=sys.stderr)
        for f in fails:
            print("  -", f, file=sys.stderr)
        return 2
    print("PASS: PyDeltaRCM tiny_delta reproduced the expected results.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
