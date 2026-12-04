# COSIPY — foundation test case: "synthetic_point_7d"

Synthetic foundation case: **COSIPY** (the `cosipymodel` 2.0.2 package, modules `COSIPY` and
`cosipy`) run on one glacier cell (4500 m, slope 10 deg, aspect 180 deg) with 168 hourly
forcing steps, 2009-07-01 00:00 .. 2009-07-07 23:00. The forcing (`inputs/point_7d.nc`) is
closed-form, written for this case: a diurnal air temperature around 272 K, relative
humidity, wind, pressure near 580 hPa, cloud-reduced shortwave radiation, a cloud fraction,
and two precipitation events (12.8 mm in all). The model derives snowfall and incoming
longwave radiation itself. `inputs/constants.toml` and `inputs/slurm_config.toml` are the
unmodified templates shipped in the package (`cosipy/utilities/setup_cosipy/`);
`inputs/config.toml` is the package template with the period, the file names, `workers = 1`
and `local_port = 0` (any free port) changed. About 25 s, of which ~20 s is the dask
LocalCluster (one worker process) starting, computing the 168 steps and stopping.

| | |
|---|---|
| Engine | cosipymodel 2.0.2 (package KI: the workspace interpreter imports `COSIPY`/`cosipy`; dask LocalCluster, one worker, no SLURM) |
| Source | synthetic forcing written for this case; COSIPY from https://github.com/cryotools/cosipy (PyPI `cosipymodel` 2.0.2) |
| Licence | COSIPY: GPL-3.0 |
| KI | `COSIPY` |

## Run
```
python run_reference.py        # 0=PASS 2=FAIL 3=cosipymodel (COSIPY/cosipy), xarray or distributed missing
```
The script copies the three `.toml` files and `data/input/synthetic/point_7d.nc` into a fresh
temp dir and runs the package entry point exactly as the harness would: the interpreter that
runs the script executes `from COSIPY import main; main()` with that temp dir as the working
directory (`cosipy.config` reads `./config.toml`, `./constants.toml`, `./slurm_config.toml`
there at import time; `COSIPY_DIR` is set to the same dir), no stdin, 1200 s limit. It then
reads `data/output/synthetic_point_20090701-20090707.nc` and
`data/restart/restart_2009-07-07T23-00.nc` with xarray and deletes the temp dir.

## PASS criteria (recorded 2026-12-03 on Windows x86_64, Python 3.11; the Linux server has not run this case yet)
- the engine prints "SIMULATION WAS SUCCESSFUL"; 168 steps for 1 cell, no NaN in MB
- mass balance sums over the week (m w.e., 1e-5 bands): MB +0.011856, surfMB +0.005243,
  intMB +0.006613, refreeze 0.006734, surface melt 0.001271, sublimation -0.000776;
  snowfall 0.0072 m, rain 5.413 mm
- surface temperature mean 265.619 K, min 249.971 K, max 273.16 K (0.01 K bands; max 0.001)
- albedo mean 0.8237; LWout -280.09, H 8.59, LE -3.03 W m-2 (0.05 bands)
- snow height 0.2000 m after the first step and 0.2575 m at the end; total height 40.2575 m
- 37 layers at the end, in the output and in the restart file (NLAYERS and LAYER_HEIGHT)
Two clean runs gave identical values. A missing package is reported (exit 3), never faked.

## Environment note (lock)
Recorded with the pins of `kiss/locks/COSIPY/windows-x86_64.yaml` (numpy 2.2.6, scipy 1.17.1,
numba 0.68.1, xarray 2026.9.0, dask/distributed 2026.8.0) **except pandas 2.3.3 instead of the
lock's pandas 3.1.1**. With pandas 3.x cosipymodel 2.0.2 aborts after computing all steps, at
`cosipy/cpkernel/cosipy_core.py` line 496 (`RESTART.NLAYERS.values[:] = ...`,
"assignment destination is read-only"): `IOClass.add_variable_along_scalar` assigns
`ds[name] = var.data` (a memoryview of a 1-element array), which xarray turns into a dimension
coordinate backed by a pandas Index, and pandas 3 (copy-on-write) makes those values
read-only. pandas is not used in the model numerics, so the values above hold for any
pandas 2.x; the lock needs `pandas<3` for the engine to finish a run.
