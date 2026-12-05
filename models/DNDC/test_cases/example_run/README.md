# DNDC — foundation test case: "example_run"

Authentic foundation case: the example site run that Agriculture and Agri-Food Canada ship
with **DNDCv.CAN 9.6.0** (`example/exampleRun.dnd` of the November 2024 distribution). One
site ("Example", latitude 42 N, silt loam), 13 simulated years of continuous corn with
150 kg N/ha urea a year: cropping system 1 for 10 years, then system 2, a 3-year cycle with
surface urea and a different residue return.

| | |
|---|---|
| Engine | DNDCv.CAN 9.6.0, console build: `DNDC95.exe` + `DNDCgo.dll` from the distribution's `exe/console` folder (Windows PE32; needs the 32-bit Visual C++ 2015-2022 runtime with MFC) |
| Source | https://github.com/BrianBGrant/DNDCv.CAN, `DNDC-Nov2024.zip` (commit `0c95d66`, 2024-11-22) |
| Licence | Free download from AAFC's repository; no licence file, source code not public. Inputs are redistributed unchanged except for the path token |
| KI | `DNDC` (same command line as `tools/run_dndc.py`) |

`inputs/` holds `exampleRun.dnd`, `exampleSoil.spf`, the 13 weather files and the CO2
series from `example/`, plus the two Library files this run reads:
`Library/Lib_soil/soil_4` and `Library/Lib_crop/Crop_Parameters.txt` (found by removing the
rest of the Library; DNDC stops on any other missing file). The one change: the
example was written for a DNDC folder on the D drive, and those absolute paths (15 in
`exampleRun.dnd`, one on the last line of `exampleSoil.spf`) are replaced by the token
`@DNDC_CASE@`. Otherwise the inputs are byte copies of the user's
copy of the distribution; they were not compared byte for byte with `DNDC-Nov2024.zip`.

## Run
```
python run_reference.py    # needs DNDC95.exe with DNDCgo.dll beside it (--dndc-bin, $DNDC_BIN, PATH, or the KI install default); 0=PASS 2=FAIL 3=missing
```
It copies `DNDC95.exe`, `DNDCgo.dll`, `inputs/Library` and the inputs to a fresh temp
folder, replaces the token with the relative folder `case`, runs
`DNDC95.exe -s case\batch.txt -daily 0 -output out\` there with stdin closed, checks
the results, then deletes the folder. A run takes about 10 seconds (up to about 50
when on-access scanning inspects the temp folder).

Every path the program sees is relative to the run folder. DNDCv.CAN 9.6.0 crashes on
exit (status 0xC000041D, after writing all results) when the `-output` path is longer
than 47 characters (measured with this example), which a temp path usually is. Relative paths also keep spaces and
non-ASCII letters in a temp path away from the program's ANSI file handling.

## Expected results
The distribution ships no reference outputs for this example, so the values come from our
run (2026-12-04, Windows 11 x64, engine installed by the DNDC manual lock). Two clean runs
gave identical values; their result files differ only in the date stamp of the annual
reports. A run that ran with absolute paths (outside this script) gave the same values.
The checks read `out/Record/Batch/Case1-Example/Multi_year_summary.csv`,
`Multi_year_water.csv` and `out/Record/Batch/BatchSummary.csv`:
- 13 year rows in each table
- yearly N2O, CH4, SOC change, soil CO2, corn grain C, crop N uptake and nitrate leaching
  (13 values each)
- 13-year totals: N2O 72.20 kg N/ha, CH4 -12.18 kg C/ha (uptake), SOC change +1271.7 kg C/ha
  (212,188 to 213,459 kg C/ha), NO, N2, NH3, transpiration, evaporation, drainage, runoff,
  precipitation
- mean corn grain C 3681.2 kg C/ha
- the batch table (2 decimals) agrees with the site table

A missing engine or a missing `DNDCgo.dll` is reported (exit 3), never faked. If the
32-bit Visual C++ runtime is missing, the program cannot start and the run fails (exit 2).

## KI gaps (status 2026-12-04)
- `tools/run_dndc.py` passes an absolute `-output` path. With a path longer than 47
  characters, DNDC exits with 0xC000041D after writing its results; the tool then logs an
  error, but its own output check still passes.
- `tools/parse_dndc_output.py` looks for `Result/Inter`, `Result/Record/...` below the
  output folder. With `-output <dir>`, the console build writes `<dir>/Inter/Summary-<n>`
  and `<dir>/Record/Batch/Case<n>-<site>/`, so the parser finds no summary files there.
  This case reads the result tables itself.
- `SKILL.md` and `docs/s4_execution_skill.md` say `Result/Record/Site/` holds the output and
  that a `Database/` folder is needed. In batch mode the console build writes below
  `-output`, and this run needs only `Library/` (resolved under `-root`, which defaults to
  the working directory).
- The distribution's top-level `DNDC95.exe` is the GUI build. It refuses `-s`/`-output`
  with a dialog. Only `exe/console/DNDC95.exe` runs batch files from the command line.
