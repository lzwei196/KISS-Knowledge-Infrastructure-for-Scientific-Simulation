#!/usr/bin/env python3
"""Run PCR-GLOBWB 2 on the upstream RhineMeuse 30-arcmin example for 2001 and check expected.json.

Reference case for the PCR_GLOBWB_2 KI. Inputs are the RhineMeuse30min sample set of
UU-Hydro/PCR-GLOBWB_input_example (13 x 17 cells of 0.5 deg, 103 land cells; daily precipitation
and temperature 2001-2010), with the global groundwaterProperties.nc cropped to the clone (see
README). inputs/setup_rhinemeuse_30min.ini is a natural run (no water use), Hamon reference ET,
cold start, 2001-01-01 to 2001-12-31; the runner fills its inputDir/outputDir placeholders.

PCR-GLOBWB is a Python KI: the engine is the interpreter running this script (it must import
pcraster and netCDF4). The model directory is --pcrglobwb-model-dir -> $PCRGLOBWB_MODEL_DIR ->
source/repo/model beside the interpreter's environment (the Windows lock layout
<prefix>/env/python.exe + <prefix>/source/repo/model). PCRaster's mapattr must be reachable;
the environment's executable folders are put on PATH for the model.
Inputs are copied to a fresh temp dir; stdin is closed.
Exit 0 reproduced, 2 differs (or the model failed), 3 engine missing.
"""
import argparse, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = json.loads((HERE / "expected.json").read_text(encoding="utf-8"))
INI = "setup_rhinemeuse_30min.ini"


def find_model_dir(arg):
    env_root = Path(sys.executable).resolve().parent
    cands = [arg, os.environ.get("PCRGLOBWB_MODEL_DIR"),
             env_root.parent / "source" / "repo" / "model",          # Windows: <prefix>/env/python.exe
             env_root.parent.parent / "source" / "repo" / "model"]   # POSIX: <prefix>/env/bin/python
    return next((Path(c) for c in cands if c and (Path(c) / "deterministic_runner.py").is_file()), None)


def model_env():
    env = dict(os.environ)
    root = Path(sys.executable).resolve().parent
    extra = [root, root / "Library" / "bin", root / "Scripts", root / "bin"]
    env["PATH"] = os.pathsep.join([str(p) for p in extra if p.is_dir()] + [env.get("PATH", "")])
    return env


def run_case(model_dir):
    """Run the model on a temp copy of inputs/; return (got, fails)."""
    import numpy as np
    import netCDF4 as nc
    run = Path(tempfile.mkdtemp(prefix="pcrglobwb_rm30_"))
    got, fails = {}, []
    try:
        shutil.copytree(HERE / "inputs", run / "in")
        out = run / "out"
        out.mkdir()
        ini = (run / "in" / INI).read_text(encoding="utf-8")
        ini = ini.replace("@INPUT_DIR@", (run / "in").as_posix() + "/").replace("@OUTPUT_DIR@", out.as_posix() + "/")
        (run / INI).write_text(ini, encoding="utf-8")
        env = model_env()
        if not shutil.which("mapattr", path=env["PATH"]):
            fails.append("PCRaster mapattr not found beside the interpreter")
            return got, fails
        cp = subprocess.run([sys.executable, str(model_dir / "deterministic_runner.py"), str(run / INI)],
                            cwd=run, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=3600)
        log = cp.stdout + cp.stderr
        if cp.returncode != 0 or EXP["log_contains"] not in log:
            fails.append(f"PCR-GLOBWB run failed (rc={cp.returncode}): {log.strip()[-800:]}")
            return got, fails
        print("  ran deterministic_runner.py 2001-01-01 .. 2001-12-31")
        ncdir = out / "netcdf"

        def field(name, var):
            with nc.Dataset(ncdir / name) as d:
                return np.ma.masked_invalid(d[var][:]), d["lat"][:], d["lon"][:]

        for key, name, var in (("precipitation", "precipitation_annuaTot_output.nc", "precipitation"),
                               ("totalEvaporation", "totalEvaporation_annuaTot_output.nc", "total_evaporation"),
                               ("totalRunoff", "totalRunoff_annuaTot_output.nc", "total_runoff"),
                               ("gwRecharge", "gwRecharge_annuaTot_output.nc", "groundwater_recharge"),
                               ("storGroundwater_end", "storGroundwater_annuaEnd_output.nc", "groundwater_storage")):
            a, _, _ = field(name, var)
            got[key + "_mean_2001"] = float(a[0].mean())
        q, lat, lon = field("discharge_dailyTot_output.nc", "discharge")
        got["n_days"] = float(q.shape[0])
        got["n_land_cells"] = float(q[0].count())
        qm = q.mean(axis=0)
        r, c = np.unravel_index(int(np.argmax(qm)), qm.shape)
        got["outlet_lat"], got["outlet_lon"] = float(lat[r]), float(lon[c])
        s = q[:, r, c]
        got["outlet_discharge_mean"] = float(s.mean())
        got["outlet_discharge_max"] = float(s.max())
        got["outlet_discharge_argmax_day"] = float(int(np.argmax(s)))
        got["outlet_discharge_day_182"] = float(s[181])
        got["domain_discharge_mean"] = float(q.mean())
    except Exception as e:  # engine failure is a FAIL, never a fake pass
        fails.append(f"run failed: {type(e).__name__}: {e}")
    finally:
        shutil.rmtree(run, ignore_errors=True)
    return got, fails


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pcrglobwb-model-dir", help="PCR-GLOBWB model/ directory (deterministic_runner.py)")
    a = ap.parse_args()
    try:
        import pcraster  # noqa: F401
        import netCDF4  # noqa: F401
        import numpy  # noqa: F401
    except ImportError as e:
        print(f"MISSING DEPENDENCY: this interpreter cannot import the PCR-GLOBWB runtime ({e}). NOT run.",
              file=sys.stderr)
        return 3
    model_dir = find_model_dir(a.pcrglobwb_model_dir)
    if not model_dir:
        print("MISSING DEPENDENCY: PCR-GLOBWB model/deterministic_runner.py not found "
              "(set PCRGLOBWB_MODEL_DIR or --pcrglobwb-model-dir). NOT run.", file=sys.stderr)
        return 3
    print(f"  engine: {Path(sys.executable).name} + PCR-GLOBWB model/ (pcraster {pcraster.__version__ if hasattr(pcraster, '__version__') else '?'})")
    got, fails = run_case(model_dir)
    if not fails:
        for c in EXP["numeric_checks"]:
            v = got.get(c["name"])
            tol = max(c.get("abs_tol", 0.0), c.get("rel_tol", 0.0) * abs(c["expected"]))
            if v is None:
                fails.append(f"{c['name']}: not produced")
            elif abs(v - c["expected"]) > tol:
                fails.append(f"{c['name']}: {v:.10g} vs {c['expected']:.10g} +- {tol:.3g}")
            else:
                print(f"  OK {c['name']}: {v:.8g}")
    if fails:
        print("FAIL:", file=sys.stderr)
        for f in fails:
            print("  -", f, file=sys.stderr)
        return 2
    print("PASS: PCR-GLOBWB 2 rhinemeuse_30min_2001 reproduced the expected results.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
