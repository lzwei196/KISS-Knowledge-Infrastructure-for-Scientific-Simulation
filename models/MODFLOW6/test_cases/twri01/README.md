# MODFLOW6 - foundation test case: "twri01"

Authentic foundation case: the official MODFLOW 6 example **ex-gwf-twri01** (the TWRI
three-aquifer problem of McDonald and Harbaugh: 5 layers x 15 rows x 15 columns, wells,
drains, recharge and constant heads, one steady-state stress period). `inputs/` are the
unmodified files of `mf6.6.3_win64/examples/ex-gwf-twri01/` from the MODFLOW 6 6.6.3
release archive (the `mf2005/` sub-folder and `run.bat` are not part of the case).

| | |
|---|---|
| Engine | MODFLOW 6 6.6.3 (USGS), binary `mf6` |
| Source | `mf6.6.3_win64.zip` (github.com/MODFLOW-ORG/modflow6 release 6.6.3), member `mf6.6.3_win64/examples/ex-gwf-twri01/` |
| Licence | USGS software, public domain (CC0) |
| KI | `MODFLOW6` |

## Run
```
python run_reference.py    # finds mf6 (or $MODFLOW6_BIN, --modflow6-bin); 0=PASS 2=FAIL 3=binary missing
# equivalently, in a dir holding the inputs/ files:  mf6
```
PASS = "Normal termination of simulation", 5 HEAD records in `ex-gwf-twri01.hds` (read with
numpy, no FloPy needed), budget discrepancy 0.00 %, recharge in 157.5 L3/T, drain out 31.97 L3/T,
layer-1 max head 129.86 m, layer-5 min head -4.39 m. Values recorded 2026-12-03 with the Windows
x86_64 lock build (the Linux server has not run this case yet); deterministic (two runs identical).
Missing binary reported, never faked.

Note: `models/MODFLOW6/test_cases/GWSTN_360681210141` is a KDT real-data case without a runner
and is left as is; this folder is the portable reference case.
