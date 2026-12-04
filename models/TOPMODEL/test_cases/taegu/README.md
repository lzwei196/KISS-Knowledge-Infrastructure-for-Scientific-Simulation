# TOPMODEL - foundation test case: "taegu"

Authentic foundation case: the sample data set shipped in `data/` of the NOAA-OWP TOPMODEL BMI
repository ("Taegu Pyungkwang River Catchment: Calibration Data": 950 hourly steps of rain,
potential ET and observed discharge, 30 topographic-index classes, one subcatchment). It is
the data set the repository's `run_bmi` reads in stand-alone mode and whose outputs
(`topmod.out`, `hyd.out`) the upstream README documents as a 1-1 match with the original
TOPMODEL code. `inputs/data/` are the unmodified files `topmod.run`, `inputs.dat`,
`params.dat`, `subcat.dat`.

| | |
|---|---|
| Engine | TOPMODEL BMI (NOAA-OWP), binary `run_bmi` |
| Source | github.com/NOAA-OWP/topmodel commit 7e193d3fb3d94ffec448b04bcbe0b5d01c53bb36, `data/` |
| Licence | US Government work (NOAA), not subject to copyright in the United States (repository LICENSE) |
| KI | `TOPMODEL` |

## Run
```
python run_reference.py    # finds run_bmi (or $TOPMODEL_BIN, --topmodel-bin); 0=PASS 2=FAIL 3=binary missing
# equivalently, in a dir holding data/ (run_bmi reads ./data/topmod.run):  run_bmi
```
PASS = `topmod.out` with its water-balance block (SUMP 0.189 m, SUMQ 0.1292 m) and NSE 0.81572,
`hyd.out` with 950 rows, peak/mean/final simulated discharge as recorded. Values recorded
2026-12-03 with the Windows x86_64 lock build (the Linux server has not run this case yet);
deterministic (two runs identical). Missing binary reported, never faked.
