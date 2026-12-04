# ESMF — foundation test case: "scrip_bilinear_4x8_to_3x6"

Synthetic foundation case: **ESMF_RegridWeightGen** computes bilinear regridding weights
between two tiny global lat-lon grids in SCRIP format, a 4 x 8 source grid
(`inputs/src_grid_4x8.nc`) and a 3 x 6 destination grid (`inputs/dst_grid_3x6.nc`). The grids
were generated once with the netCDF4 module of the lock's own conda environment (cell centres
and the four corners of equal-angle cells, all cells unmasked) and are shipped as bytes
(5.4 KB together). The run takes well under a second.

| | |
|---|---|
| Engine | ESMF 8.4.0 (conda-forge nompi build), binary `ESMF_RegridWeightGen` |
| Source | synthetic SCRIP grids written for this case; ESMF from https://github.com/esmf-org/esmf (conda-forge `esmf 8.4.0 nompi_h693c31f_5`) |
| Licence | Apache-2.0 (ESMF); the inputs are synthetic |
| KI | `ESMF` |

## Run
```
python run_reference.py [--esmf-bin PATH]   # 0=PASS 2=FAIL 3=engine missing
# equivalently, in a dir with the two grids:
#   ESMF_RegridWeightGen -s src_grid_4x8.nc -d dst_grid_3x6.nc -m bilinear -w weights.nc
```
The executable is found from `--esmf-bin`, `$ESMF_BIN`, `$ESMF_REGRIDWEIGHTGEN_BIN`,
`ESMF_RegridWeightGen` on PATH, then the lock's literal default. The conda environment's
`Library/bin` (and the other directories the lock's probe uses) are prepended to PATH because
the exe loads `netcdf.dll` and friends from there; `ESMFMKFILE` is set to the environment's
`esmf.mk`. `weights.nc` is read with the environment's own python (`env/python.exe`, part of the
lock's runtime closure) and its netCDF4 module; the script's own interpreter is only used if the
environment has no python. The temp dir is deleted afterwards.

## PASS criteria (recorded 2026-12-03 with the Windows x86_64 lock build; the Linux server has not run this case yet)
- stdout contains "Completed weight generation successfully.", exit code 0, `weights.nc` written
- n_a = 32 source cells, n_b = 18 destination cells, n_s = 72 weights (4 per destination cell)
- weights between 0.0356 and 0.6574, sum of all weights 18, and every destination cell's
  row sum of S equal to 1 (1e-6)
Two clean runs gave identical values. A missing engine is reported (exit 3), never faked.
