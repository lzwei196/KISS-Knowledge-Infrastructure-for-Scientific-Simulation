# GEOtop - foundation test case: "coldelaporte"

Authentic foundation case: GEOtop's official 1D test **ColdelaPorte** (`tests/1D/ColdelaPorte`
in the GEOtop repository: the Col de Porte snow research site, French Alps, 1325 m; point
simulation with coupled energy and water balance, 12 soil layers, hourly steps for one day,
01/08/1993). `inputs/` are the unmodified repository files `geotop.inpts` and
`meteo/GEOtop_CDP_0001.txt`. The repository also ships this test's reference outputs
(`output-tabs-SE27XX/`, GEOtop 2.x on Linux); the Windows 3.0 build reproduces its final soil
temperatures to all printed digits.

| | |
|---|---|
| Engine | GEOtop 3.0 (branch v3.0, commit 1f1fc5af), binary `geotop` |
| Source | github.com/geotopmodel/geotop commit 1f1fc5afc7a4b0b9daacef181d8be21a8dac47cb, `tests/1D/ColdelaPorte/` (the Windows lock extracts only `src/`; the test was taken from the same pinned archive) |
| Licence | GPL-3.0 (GEOtop repository) |
| KI | `GEOtop` |

## Run
```
python run_reference.py    # finds geotop (or $GEOTOP_BIN, --geotop-bin); 0=PASS 2=FAIL 3=binary missing
# equivalently, in a dir with geotop.inpts, meteo/ and an empty output-tabs/:  geotop .
```
PASS = `_SUCCESSFUL_RUN` written, `output-tabs/ground0001.txt` with 24 rows ending 01/08/1993 23:00
and soil temperatures 12.439 / 9.297 / 2.444 degC at 100 / 200 / 500 mm, `surface0001.txt` and
`discharge.txt` with 23 hourly rows each, surface temperature maxima as recorded. Values recorded
2026-12-03 with the Windows x86_64 lock build (the Linux server has not run this case yet);
deterministic (two runs identical). Missing binary reported, never faked.
