# RAPID — foundation test case: "muskingum_5reach"

**Synthetic** foundation case (documented as such): RAPID's own tests (`tst/tst_pub_*`) download
multi-GB Zenodo datasets, so this case is a tiny river network built in RAPID's documented input
formats and run through the KI's own namelist and run tools.

* Network (`rapid_connect.csv`, space-delimited `id down n_up up1 up2`): reaches 11 and 12 join into
  13; 13 and 14 join into the outlet 15 (`down = 0`). `riv_bas_id.csv` lists all five reaches.
* Muskingum parameters (`k.csv` in seconds, `x.csv`): k = 9000, 7200, 14400, 10800, 18000 s and
  x = 0.20, 0.25, 0.30, 0.15, 0.30 for reaches 11..15.
* Lateral inflow (`Vlat.nc`, netCDF3, `m3_riv(time, rivid)` in m3 per 10800 s step, with `time`,
  `time_bnds`, `lon`, `lat`, `crs` as RAPID reads them): 40 steps from 2020-01-01T00:00Z. Runoff per
  step is 0.05 mm + 6 mm exp(-0.5 ((t - 8) / 2.5)^2) (reach 12 lagged 1 step, reach 14 lagged 2),
  times catchment areas 120, 85, 60, 150, 40 km2.
* `tools/generate_namelist.py` writes the namelist (IS_opt_run 1, IS_opt_routing 1, ZS_TauM 432000,
  ZS_dtM 86400, ZS_TauR 10800, ZS_dtR 900, no initial flow) and `tools/run_rapid.py` runs the engine.

What the anchors prove: RAPID's PETSc solve of the matrix Muskingum scheme equals an independent numpy
implementation (C1, C2, C3 from k, x and ZS_dtR; Qout = mean of the 12 sub-step flows per ZS_TauR)
to float32 precision; the outlet peaks at 209.55 m3/s at step 12, four steps after the storm peak;
99.63 % of the inflow volume leaves the outlet within the five days.

| | |
|---|---|
| Engine | RAPID main@83145101 (c-h-david/rapid commit 83145101ac8b49b8269e330cfc1372876fce8d7d) with PETSc 3.13.6, binary `rapid` (BSD-3-Clause) |
| Source | inputs written for this case (no upstream sample) |
| KI | `RAPID` |

## Run
```
python run_reference.py    # finds rapid (or $RAPID_BIN, --rapid-bin); 0=PASS 2=checks failed 3=binary missing
```
PASS = `Qout.nc` with 40 x 5 values, outlet peak 209.55 m3/s at step 12, outlet mean 41.54 m3/s,
outlet volume fraction 0.9963, and |Qout - numpy Muskingum| below 0.001 m3/s everywhere. Engine run
time well under a second.

Values recorded on 2026-12-04 with the Windows x86_64 lock build (`kiss/locks/RAPID/windows-x86_64.yaml`);
the Linux server has not run this case yet. Missing binary is reported (exit 3), never faked.
