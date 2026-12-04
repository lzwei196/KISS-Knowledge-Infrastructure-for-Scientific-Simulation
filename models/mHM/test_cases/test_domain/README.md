# mHM - foundation test case: "test_domain"

Authentic foundation case: mHM's official **test_domain** (the Mosel basin at 24 km
hydrology/routing resolution, E-OBS forcing, gauge 398), run with the repository's own
`mhm.nml`, `mhm_parameter.nml`, `mhm_outputs.nml` and `mrm_outputs.nml` for their default
period 1990-01-01..1993-12-31 (hourly steps, daily discharge output). `inputs/` are the
unmodified repository files: the four namelists and the `input/` files this namelist reads
(`morph/`, `luse/`, `latlon/latlon_1.nc`, `meteo/pre`, `meteo/tavg`, `meteo/pet`,
`gauge/00398.txt`). `lai/lai.nc` (16 MB; `timeStep_LAI_input = 0` uses the LAI class
look-up table instead), `optional_data/`, the extra meteo files of the PET processes and
`latlon_2.nc` are not read by this configuration and are left out to stay under the size cap.

| | |
|---|---|
| Engine | mHM v5.13.1 (UFZ), binary `mhm` (netCDF/HDF5 DLLs beside it) |
| Source | github.com/mhm-ufz/mHM commit 2aa1adc676593c84e1c59d0bd6d100def2081bee, `test_domain/` |
| Licence | LGPL-3.0 (mHM repository) |
| KI | `mHM` |

## Run
```
python run_reference.py    # finds mhm (or $MHM_BIN, --mhm-bin); 0=PASS 2=FAIL 3=binary missing
# equivalently, in a dir with the four .nml files, input/, empty output_b1/ and restart/:  mhm
```
PASS = "mHM: Finished!", `output_b1/daily_discharge.out` with 1461 daily rows, Qsim 20.24 m3/s
on 1990-01-01 and 621.24 m3/s on 1993-12-31, NSE 0.7669 / KGE 0.7460 for gauge 398 (both as
printed by mHM and recomputed from the file), plus the three netCDF outputs. Values recorded
2026-12-03 with the Windows x86_64 lock build (the Linux server has not run this case yet);
deterministic (two runs identical). Missing binary reported, never faked.

The repository's `check/case_*` folders drive the same domain with modified namelists and keep
reference `b1_daily_discharge.out` files; they are not used here because this case runs the
unmodified `test_domain/mhm.nml`.
