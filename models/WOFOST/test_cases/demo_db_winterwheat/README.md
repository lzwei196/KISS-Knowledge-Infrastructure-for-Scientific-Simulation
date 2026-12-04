# WOFOST — foundation test case: "demo_db_winterwheat"

Authentic foundation case: the **PCSE demo database** that ships inside the pcse package
(`pcse/tests/test_data/pcse_dump.sql`, an SQLite dump with grid 31031 in Spain, winter wheat,
the year-2000 weather and agromanagement, and the `wofost_unittest_benchmarks` table pcse's own
unit tests compare against). `inputs/pcse_dump.sql` is the unmodified copy (sha256
`5263a15a...6face4`, identical to the file in the pcse 6.0.12 wheel the lock pins).

The run is the one `pcse/tests/test_wofost72.py::TestWaterlimitedWinterWheat` performs:
`Wofost72_WLP_CWB` (water-limited, classic water balance), crop 1, grid 31031, year 2000,
emergence 2000-01-01 to maturity 2000-05-31 (152 days, about 1 s).

| | |
|---|---|
| Engine | pcse 6.0.12 (PCSE/WOFOST), package KI: the workspace interpreter imports `pcse` |
| Source | pcse 6.0.12 wheel, `pcse/tests/test_data/pcse_dump.sql`; upstream https://github.com/ajwdewit/pcse |
| Licence | EUPL-1.2 (pcse, including its test data) |
| KI | `WOFOST` |

## Run
```
python run_reference.py    # the interpreter must import pcse; 0=PASS 2=FAIL 3=package missing
```
The script copies `inputs/` to a fresh temp dir, loads the dump into a new `pcse.db` there
(`pcse.util.load_SQLite_dump_file`), builds the providers the way `pcse/tests/run_wofost.py`
does (`pcse.tests.db_input`), runs `Wofost72_WLP_CWB.run_till_terminate()` and reads
`get_output()` / `get_summary_output()`. It then compares the daily series with the bundled
`wofost_unittest_benchmarks` rows at pcse's own precision (DVS/TRA/RD/SM 3 decimals, LAI 2,
biomass pools 1). The temp dir is deleted afterwards. No network, no downloads.
Note: `import pcse` itself builds a demo database under the user's `~/.pcse` on first import
(package behaviour); this case does not use that copy.

## PASS criteria (recorded 2026-12-03 with the Windows x86_64 lock build; the Linux server has not run this case yet)
- 152 daily records 2000-01-01 .. 2000-05-31, anthesis 2000-03-28, maturity 2000-05-31
- final TWSO 7179.8 kg/ha, TAGP 15261.75 kg/ha (the value `pcse.start_wofost`'s docstring
  quotes), LAI max 6.133, cumulative transpiration 22.46 cm (0.1 % bands)
- 1510 benchmark values compared with the bundled benchmark table, 0 mismatches
Two clean runs gave identical values. A missing package is reported (exit 3), never faked.
