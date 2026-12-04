# PyDeltaRCM — foundation test case: "tiny_delta"

Synthetic foundation case (pyDeltaRCM ships no sample data; its documented way to run is a
YAML configuration whose keys are listed in the package's `default.yml`). `inputs/tiny.yaml`
shrinks the default delta to a 600 m x 1200 m basin at dx = 50 m (12 x 24 cells; inlet
L0 100 m, N0 150 m), 500 water and 500 sediment parcels per step, `itermax` 1, `seed` 42,
eta grids and metadata saved to `out/` every 25 000 s. The runner takes three `update()`
steps of 15 000 s (model time 45 000 s), then `finalize()`. About 20 s.

| | |
|---|---|
| Engine | pyDeltaRCM 2.2.0 (numba-accelerated), a Python package: the engine is the interpreter that runs the script |
| Source | `inputs/tiny.yaml` written for this case (synthetic, public domain); keys from https://deltarcm.org/pyDeltaRCM (default.yml) |
| Licence | inputs public domain; pyDeltaRCM MIT |
| KI | `PyDeltaRCM` |

## Run
```
python run_reference.py        # the python must carry pyDeltaRCM; 0=PASS 2=FAIL 3=pyDeltaRCM missing
```
The script copies `inputs/` to a fresh temp dir, builds `pyDeltaRCM.DeltaModel` there,
runs the steps named in `expected.json` (`simulation.n_update_steps`), reads the bed
elevation grid `eta` of the model object and the eta frames of `out/pyDeltaRCM_output.nc`
(read with netCDF4, a pyDeltaRCM dependency), compares with `expected.json`, closes the
model's log file and deletes the temp dir. `--pydeltarcm-bin` / `PYDELTARCM_BIN` are
accepted for the harness but only reported: a package KI is run by its own interpreter.

## PASS criteria (recorded 2026-12-03 with the Windows x86_64 lock build; the Linux server has not run this case yet)
Model time 45 000 s, grid 12 x 24 (exact); eta mean -4.2322 m (±0.005), min -5.4503 m
(±0.006), max 0.0075 m (±0.001), sum -1218.9 m (±1.3); `out/pyDeltaRCM_output.nc`
written with 2 eta frames (t = 0 and 30 000 s), last frame mean -4.2468 m (±0.005).
Deterministic for the fixed seed on one platform (two clean runs gave identical bytes);
the parcel random walk may differ slightly on another platform, hence the tolerances.
Missing package is reported (exit 3), never faked.
