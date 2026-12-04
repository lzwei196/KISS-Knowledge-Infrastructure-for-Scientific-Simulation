# FloPy — foundation test case: "chd_well_10x10"

Synthetic foundation case: a small **MODFLOW 6** groundwater-flow model built with FloPy, run
with the `mf6` executable the FloPy lock installs (MODFLOW 6.6.3 distribution), read back with
FloPy. One confined layer, 10 x 10 cells of 100 m, K = 10 m/d, constant heads of 12 m along the
west column and 8 m along the east column, one well pumping 500 m3/d at the centre cell
(row 5, column 5), one steady-state stress period (about 1 s). `inputs/model.json` carries
these parameters.

| | |
|---|---|
| Engine | flopy 3.11.0 (package KI, the workspace interpreter imports `flopy`) + `mf6` 6.6.3 from the lock's `mf6.6.3_win64` distribution |
| Source | synthetic model written for this case; MODFLOW 6 from https://github.com/MODFLOW-ORG/modflow6 (release 6.6.3) |
| Licence | MODFLOW 6: public domain (USGS); flopy: CC0-1.0 |
| KI | `FloPy` |

## Run
```
python run_reference.py [--mf6-bin PATH]   # 0=PASS 2=FAIL 3=flopy or mf6 missing
```
`mf6` is found from `--mf6-bin`, `$MF6_BIN`, `mf6` on PATH, then an `mf6`/`mf6.exe` under the
`binaries/` directory of the workspace that holds the interpreter
(`Path(sys.executable).parents[2] / "binaries"`, the KISS layout, where the lock unpacks the
distribution as `FloPy/mf6/mf6.6.3_win64/bin/mf6.exe`), then the lock's literal default path.
The script writes the MF6 input files with FloPy into a fresh temp dir, runs `mf6` there
(no stdin, 300 s limit), reads the binary head file and the listing-file budget, and deletes
the temp dir.

## PASS criteria (recorded 2026-12-03 with the Windows x86_64 lock build; the Linux server has not run this case yet)
- mf6 prints "Normal termination of simulation"; 100 heads read; max 12 m, min 8 m
- head 9.66862 m in the pumped cell, 9.64365 m at row 1 column 6, 11.04598 m at row 10 column 3
  (0.001 m bands)
- budget: WEL out 500 m3/d, CHD in 2500 m3/d, CHD out 2000 m3/d, percent discrepancy 0 (|x| < 0.001)
Two clean runs gave identical values. Missing flopy or mf6 is reported (exit 3), never faked.
