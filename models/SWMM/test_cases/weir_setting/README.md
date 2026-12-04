# SWMM — foundation test case: "weir_setting"

Official sample: the pyswmm test model `pyswmm/tests/data/model_weir_setting.inp`, shipped
inside the pyswmm 2.2.0 wheel that the SWMM lock installs (the KI's engine is pyswmm +
swmm-toolkit, EPA SWMM 5.2.4). A small sewer: three 100 % impervious subcatchments S1-S3
fed by one rain gage (1 in SCS 24 h Type I design storm), junctions J1 J2 J3 J5, conduits
C1, C1:C2, C2, a transverse weir C3 and the free outfall J4; dynamic-wave routing at 1 s,
2015-11-01 14:00 to 2015-11-04 00:00 (58 h, 208 800 routing steps, about 1 s to run).
`inputs/model_weir_setting.inp` is the unmodified file (sha256 in `manifest.json`).

| | |
|---|---|
| Engine | pyswmm 2.2.0 + swmm-toolkit 0.17.0 (SWMM 5.2.4), a Python package: the engine is the interpreter that runs the script |
| Source | pyswmm wheel `pyswmm-2.2.0-py3-none-any.whl`, member `pyswmm/tests/data/model_weir_setting.inp`; upstream https://github.com/pyswmm/pyswmm (tag v2.2.0, same path) |
| Licence | BSD-2-Clause (pyswmm); the SWMM engine is US EPA public domain |
| KI | `SWMM` |

## Run
```
python run_reference.py        # the python must carry pyswmm; 0=PASS 2=FAIL 3=pyswmm missing
```
The script copies `inputs/` to a fresh temp dir, runs `pyswmm.Simulation` there (writes
`.rpt` and `.out`), reads the outfall statistics, the system continuity errors and the
report file, compares with `expected.json`, and deletes the temp dir. `--swmm-bin` /
`SWMM_BIN` are accepted for the harness but only reported: a package KI is run by its own
interpreter.

## PASS criteria (recorded 2026-12-03 with the Windows x86_64 lock build; the Linux server has not run this case yet)
Report contains "Analysis begun on" and "Analysis ended on" and no ERROR, `.out` written,
and: 208 800 routing steps (exact); J4 peak flow 14.499 cfs (±0.015); J4 total inflow
2 317 131 ft³ (±2500); J4 mean flow 11.097 cfs (±0.012); total rainfall 1.0 in (±0.001);
flow-routing continuity error 0.004 % and runoff continuity error -0.116 % (both must stay
within ±0.5 %); report outfall volume 17.332 Mgal (±0.02). Two clean runs gave identical
numbers. Missing package is reported (exit 3), never faked.
