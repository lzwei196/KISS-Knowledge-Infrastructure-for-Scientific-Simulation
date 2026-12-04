#!/usr/bin/env python3
"""Run COSIPY (cosipymodel) on a synthetic one-cell, 7-day hourly forcing and check expected.json.

Foundation case for the COSIPY KI. COSIPY is a package KI: the workspace interpreter that runs
this script holds the `cosipymodel` wheel (modules `COSIPY` and `cosipy`), and the model is run
exactly as the Desktop harness would, by invoking the package's `main()` with the current
directory set to a copy of this case (`cosipy.config` reads ./config.toml, ./constants.toml and
./slurm_config.toml from the working directory at import time; the forcing is read from
./data/input/<FILENAMES.input_netcdf>). The run is a dask LocalCluster with one worker (the
single glacier cell), no SLURM.

inputs/: config.toml (package template with the period, file names, workers=1, local_port=0),
constants.toml and slurm_config.toml (unmodified package templates), point_7d.nc (synthetic
static + hourly forcing written for this case, 168 steps, 2009-07-01 00:00 .. 2009-07-07 23:00).
Anchors: time-step count, mass-balance sums, surface temperature, snow height, albedo and
longwave emission from the output NetCDF, the final layer count from the restart file, and the
engine's "SIMULATION WAS SUCCESSFUL" notice.
Exit 0 PASS, 2 checks failed, 3 cosipymodel (COSIPY/cosipy) or xarray not importable.
"""
import glob, importlib.util, json, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = json.loads((HERE / "expected.json").read_text())
TOMLS = ("config.toml", "constants.toml", "slurm_config.toml")
FORCING = "point_7d.nc"
INPUT_REL = Path("data") / "input" / "synthetic"   # config.toml: data_path "./data/", input_netcdf "synthetic/point_7d.nc"


def rmtree_retry(p: Path, tries: int = 5):
    for i in range(tries):
        shutil.rmtree(p, ignore_errors=True)
        if not p.exists():
            return
        time.sleep(1.0)  # dask worker processes release their log files a moment after exit


def main():
    missing = [m for m in ("COSIPY", "cosipy", "xarray", "distributed") if importlib.util.find_spec(m) is None]
    if missing:
        print(f"MISSING DEPENDENCY: {', '.join(missing)} not importable in {sys.executable} "
              f"(the COSIPY lock installs the cosipymodel wheel and its closure). NOT run.", file=sys.stderr)
        return 3
    import numpy as np
    import xarray as xr
    from importlib.metadata import version
    print(f"  engine: cosipymodel {version('cosipymodel')} in {sys.executable}")
    run = Path(tempfile.mkdtemp(prefix="cosipy_point7d_"))
    fails, got = [], {}
    try:
        for t in TOMLS:
            shutil.copy(HERE / "inputs" / t, run / t)
        (run / INPUT_REL).mkdir(parents=True)
        shutil.copy(HERE / "inputs" / FORCING, run / INPUT_REL / FORCING)
        env = dict(os.environ, PYTHONIOENCODING="utf-8", COSIPY_DIR=str(run))
        t0 = time.time()
        # the package entry point (cosipy-run = COSIPY:main), cwd = the case copy, no stdin, bounded time
        cp = subprocess.run([sys.executable, "-c", "from COSIPY import main; main()"], cwd=run, env=env,
                            stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=1200)
        got["run_seconds"] = round(time.time() - t0, 1)
        got["rc"] = cp.returncode
        got["successful_notice"] = "SIMULATION WAS SUCCESSFUL" in cp.stdout
        print(f"  COSIPY main() rc={cp.returncode} in {got['run_seconds']} s")
        if cp.returncode != 0 or not got["successful_notice"]:
            tail = (cp.stdout + "\n" + cp.stderr).strip().splitlines()[-25:]
            fails.append("COSIPY did not finish with 'SIMULATION WAS SUCCESSFUL':\n    " + "\n    ".join(tail))
        else:
            print("  OK engine says: SIMULATION WAS SUCCESSFUL")
            outs = glob.glob(str(run / "data" / "output" / "*.nc"))
            rests = glob.glob(str(run / "data" / "restart" / "*.nc"))
            if len(outs) != 1 or len(rests) != 1:
                fails.append(f"expected one output and one restart NetCDF, found {outs} / {rests}")
            else:
                with xr.open_dataset(outs[0]) as ds:
                    def ser(name):
                        return ds[name].values.astype(float).ravel()
                    got["n_time"] = int(ds.sizes["time"])
                    got["n_cells"] = int(ds.sizes["lat"] * ds.sizes["lon"])
                    got["MB_sum_m_we"] = float(np.nansum(ser("MB")))
                    got["surfMB_sum_m_we"] = float(np.nansum(ser("surfMB")))
                    got["intMB_sum_m_we"] = float(np.nansum(ser("intMB")))
                    got["surfM_sum_m_we"] = float(np.nansum(ser("surfM")))
                    got["REFREEZE_sum_m_we"] = float(np.nansum(ser("REFREEZE")))
                    got["SUBLIMATION_sum_m_we"] = float(np.nansum(ser("SUBLIMATION")))
                    got["SNOWFALL_sum_m"] = float(np.nansum(ser("SNOWFALL")))
                    got["RAIN_sum_mm"] = float(np.nansum(ser("RAIN")))
                    got["TS_mean_K"] = float(np.nanmean(ser("TS")))
                    got["TS_min_K"] = float(np.nanmin(ser("TS")))
                    got["TS_max_K"] = float(np.nanmax(ser("TS")))
                    got["ALBEDO_mean"] = float(np.nanmean(ser("ALBEDO")))
                    got["LWout_mean_W_m2"] = float(np.nanmean(ser("LWout")))
                    got["H_mean_W_m2"] = float(np.nanmean(ser("H")))
                    got["LE_mean_W_m2"] = float(np.nanmean(ser("LE")))
                    got["SNOWHEIGHT_first_m"] = float(ser("SNOWHEIGHT")[0])
                    got["SNOWHEIGHT_last_m"] = float(ser("SNOWHEIGHT")[-1])
                    got["TOTALHEIGHT_last_m"] = float(ser("TOTALHEIGHT")[-1])
                    got["LAYERS_last"] = float(ser("LAYERS")[-1])
                    got["nan_in_MB"] = int(np.isnan(ser("MB")).sum())
                with xr.open_dataset(rests[0]) as rs:
                    got["restart_NLAYERS"] = float(rs["NLAYERS"].values.ravel()[0])
                    got["restart_layers_with_height"] = int(np.isfinite(rs["LAYER_HEIGHT"].values).sum())
    except Exception as e:  # engine failure is a FAIL, never a fake pass
        fails.append(f"COSIPY run failed: {type(e).__name__}: {e}")
    finally:
        os.chdir(HERE)
        rmtree_retry(run)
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
    print("PASS: COSIPY synthetic_point_7d reproduced the expected results.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
