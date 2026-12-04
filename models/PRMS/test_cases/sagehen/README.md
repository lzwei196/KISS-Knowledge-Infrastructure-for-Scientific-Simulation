# PRMS - foundation test case: "sagehen"

Authentic foundation case: the official USGS PRMS 6.0.0 sample project **sagehen** (Sagehen Creek
watershed, California, described in the GSFLOW documentation USGS TM 6-D1; 128 HRUs, station-based
temperature and precipitation distribution). `inputs/` are the unmodified distribution files:
`control/sagehen.control` and the seven `input/` files it names (sagehen.data, sagehen.params,
gis.params, ncascade.params, ncascdgw.params, subbasin.params, strmflow_in_out.params).

| | |
|---|---|
| Engine | PRMS 6.0.0 (USGS), binary `prms` |
| Source | `prms_6.0.0.zip` (water.usgs.gov PRMS 6.0.0 distribution), member `prms_6.0.0/projects/sagehen/` |
| Licence | USGS software, public domain; the sample is "for illustrative and educational purposes only" (projects/README.txt) |
| KI | `PRMS` |

## Run
```
python run_reference.py    # finds prms (or $PRMS_BIN, --prms-bin); 0=PASS 2=FAIL 3=binary missing
# equivalently, in a dir with input/, control/ and an empty output/:
#   prms control/sagehen.control -set end_time 1983,9,30,0,0,0 -set aniOutON_OFF 0 -set nhruOutON_OFF 0 -set print_debug -1
```
The shipped control file runs 1980-10-01..1996-09-30 and writes a 25 MB animation file. The case
shortens the run to **1980-10-01..1983-09-30** and switches off the animation and per-HRU files
through PRMS's own command-line `-set` overrides (the mechanism the distribution's
`sagehen_restart/prms.bat` uses), so no input file is edited. The control file's `prms_warmup 2`
means `basinOut.csv` covers water year 1983 only.

PASS = `output/sagehen.out` ends with "Execution elapsed time", `statvar.dat` has 1095 daily rows
(44 variables), `basinOut.csv` has 365 rows 1982-10-01..1983-09-30 with basin_cfs 9.965 on the last
day, and the run totals are 168.491 in precipitation / 79.106 in ET (recorded 2026-12-03 with the
Windows x86_64 lock build; the Linux server has not run this case yet; deterministic). Missing binary
reported, never faked.

Note for the Linux server: the control file names its input files with Windows separators
(`.\input\sagehen.data`), as shipped by the USGS; the Linux PRMS build may need them as `./input/...`.
