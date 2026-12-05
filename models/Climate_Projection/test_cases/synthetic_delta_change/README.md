# Climate_Projection — foundation test case: "synthetic_delta_change"

Offline case for the **Climate_Projection** delta-change pipeline. It runs the KI's own scripts,
unmodified, on small synthetic inputs:

1. **s2** `tools/s2_compute_deltas/compute_climate_deltas.py` — monthly change signals of a
   synthetic GCM (`SYNTH-ESM`, SSP `245`, basin `synbasin`) between the reference period
   2005-2014 and the future period 2041-2050: `delta_pr` (ratio), `delta_tasmax` and
   `delta_tasmin` (degC) for 9 basin cells x 12 months.
2. **s3** `tools/s3_apply_deltas/apply_deltas_forcing.py` — applies those deltas to a 3-hourly
   baseline forcing (the leap year 2004, 7 variables x 12 monthly files on a 3 x 4 grid) and
   writes projected forcing for 2043 (non-leap: the baseline's Feb 29 is dropped) and 2044 (leap).

s1 (NEX-GDDP download or China archive extraction) needs the network or large archives and is
not part of this case; `inputs/cmip6/` holds files in the layout s1 writes instead.

| | |
|---|---|
| Engine | the xarray stack of `kiss/locks/Climate_Projection/windows-x86_64.yaml` (xarray 2026.9.0, numpy, pandas, cftime, netCDF4, scipy); data KI: the interpreter running the case is the engine |
| Inputs | synthetic, closed-form, 2.3 MB (91 classic NetCDF files), rebuilt by `inputs_generator.py` |
| Licence | inputs synthetic; xarray Apache-2.0 |
| KI | `Climate_Projection` |

## Inputs (`inputs/`, see `inputs_generator.py` for every formula)
- `grid/basin_grid_synbasin.nc` — 0.25 deg grid, lat 30.125-30.625, lon 110.125-110.875, `mask`
  1 in the 3 western columns (9 basin cells), 0 in the eastern column.
- `cmip6/historical/SYNTH-ESM_r1_{pr,tasmax,tasmin}_synbasin.nc` (2003-2014) and
  `cmip6/ssp245/SYNTH-ESM_245_{pr,tasmax,tasmin}_synbasin.nc` (2039-2052): daily, `noleap`
  calendar, dims (time, cell) with `cell_lat`/`cell_lon`, pr in mm/day, temperatures in degC.
  Designed change: tasmax +2.0 +0.6 cos(2 pi (m-7)/12) +0.05 k degC, tasmin +2.6 -0.4 cos(...)
  +0.05 k degC, precipitation x (1 + 0.15 cos(2 pi (m-1)/12) + 0.02 (k-4)). Built-in edge cases:
  cell 0 January is drier than s2's 0.1 mm/day floor (the floor sets the ratio, about 3.2), cell 8
  July has a ratio of 8 (clipped to 5.0). Years outside the two periods carry a +-5 degC / x3
  precipitation trap, so a wrong period slice shows up in the deltas.
- `forcing_1d/{temp,prec,pres,srad,lrad,wind,shum}_SYNTH_03hr_025deg_2004MM_synbasin.nc` —
  forcing_1d layout and NetCDF units (temp K, prec kg m-2 s-1, pres Pa, srad/lrad W m-2,
  wind m s-1, shum kg kg-1), 3-hourly, standard calendar, dims (time, lat, lon) on the full 3 x 4
  grid; the eastern column is matched by s3 to its nearest basin cell.

## Run
```
python run_reference.py    # the interpreter must import xarray; 0=PASS 2=FAIL 3=engine missing
```
`--climate_projection-bin` is accepted and ignored. The script copies `inputs/` to a fresh temp
dir, runs s2 and s3 there with the same interpreter (stdin closed), reads the delta file and the
168 projected files and removes the temp dir. The tools are found relative to the script
(`<ki>/test_cases/synthetic_delta_change/` -> `<ki>/tools/`). About 40 s.

## PASS criteria (recorded 2026-12-04 with the Windows x86_64 lock build; the Linux server has not run this case yet)
- s2 and s3 exit 0 and report success; 9 cells in the delta file; 168 projected files
- monthly cell-mean deltas for pr, tasmax and tasmin (36 values) equal the designed signal,
  e.g. tasmax January +1.60, July +2.80 degC; tasmin January +3.20, July +2.40 degC; annual means
  +2.20 / +2.80 degC; floor case 3.194, clip case 5.0
- projected forcing: mean/min/max of all 7 variables over 2043-2044, 2920 steps in 2043 (no
  Feb 29) and 2928 in 2044, temp shift vs the baseline +2.513 K, precipitation ratio 1.0912,
  pass-through variables unchanged, eastern column takes its western neighbour's delta
Two clean runs gave identical values; tolerances are float32 rounding bands. A missing engine is
reported (exit 3), never faked.
