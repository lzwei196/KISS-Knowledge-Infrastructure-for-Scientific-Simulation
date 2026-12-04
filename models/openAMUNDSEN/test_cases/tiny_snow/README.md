# openAMUNDSEN — foundation test case: "tiny_snow"

Synthetic foundation case (openAMUNDSEN ships no sample data; its documented input layout
is a directory of ESRI ASCII grids named `<kind>_<domain>_<resolution>.asc` plus a meteo
directory with `stations.csv` and one `<station_id>.csv` per station). The grid is a 5 x 5
DEM at 100 m (`inputs/grids/dem_tiny_100.asc`, 2000-2120 m, EPSG:32632; no ROI grid, so
all 25 cells are modelled). One station `st1` at the grid centre (2040 m,
`inputs/meteo/stations.csv`) provides hourly `temp` [K], `precip` [kg m-2 per hour],
`rel_hum` [%], `sw_in` [W m-2] and `wind_speed` [m s-1] for 2020-01-01 to 2020-01-10
(`inputs/meteo/st1.csv`): about -5 °C with a diurnal cycle, two 1 mm/h snowfall events
(day 2 and days 6-7, 60 kg m-2 in total), then a warm spell from day 8 (+2 to +6 °C) that
melts part of the pack. `inputs/config.yml` is the run configuration (`oa.read_config`):
hourly steps, daily gridded output of `snow.swe` (mean), `snow.runoff`, `snow.melt` and
`meteo.precip` (sums) kept in memory, point time series written as CSV to `results/`.

| | |
|---|---|
| Engine | openamundsen 1.2.1 (numba-accelerated), a Python package: the engine is the interpreter that runs the script |
| Source | all inputs written for this case (synthetic, public domain) in the documented layout: https://doc.openamundsen.org |
| Licence | inputs public domain; openAMUNDSEN MIT |
| KI | `openAMUNDSEN` |

## Run
```
python run_reference.py        # the python must carry openamundsen; 0=PASS 2=FAIL 3=openamundsen missing
```
The script copies `inputs/` to a fresh temp dir, runs `oa.OpenAmundsen(config)` there
(`initialize()`, `run()`), reads the final SWE and snow depth fields, the daily gridded
totals and the point CSV the engine wrote to `results/`, compares with `expected.json`,
and deletes the temp dir. `--openamundsen-bin` / `OPENAMUNDSEN_BIN` are accepted for the
harness but only reported: a package KI is run by its own interpreter.

## PASS criteria (recorded 2026-12-03 with the Windows x86_64 lock build; the Linux server has not run this case yet)
240 hourly steps on 25 ROI cells, 10 daily gridded records, 240 rows in the point CSV
(exact); precipitation summed over cells and days 1500 kg m-2 (±0.01); final grid-mean SWE
50.34 kg m-2 (±0.05), max 50.64 (±0.05), mean snow depth 0.2160 m (±3e-4); melt total
544.5 kg m-2 (±0.6) and snowpack runoff total 291.0 kg m-2 (±0.3) over all cells and
days; point SWE max 61.32 (±0.07) and final 50.26 kg m-2 (±0.05). Two clean runs gave
identical numbers; the 1e-3 tolerances absorb platform float noise. Missing package is
reported (exit 3), never faked.
