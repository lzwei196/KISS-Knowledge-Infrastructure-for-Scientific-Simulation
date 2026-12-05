# PCR_GLOBWB_2 - reference case "rhinemeuse_30min_2001"

One year (2001) of PCR-GLOBWB 2 on the Rhine-Meuse basin at 30 arcmin, from the small sample
input set the model's authors publish next to the model. It replaces the server mini-case asked
for in docs/SERVER-MINI-CASES-REQUEST-2026-12-03.md: no OPeNDAP access is needed.

| | |
|---|---|
| Engine | PCR-GLOBWB 2 (UU-Hydro/PCR-GLOBWB_model develop, commit e5ae4b24, `model/deterministic_runner.py`), PCRaster 4.4.3; a Python KI: the interpreter running the script is the engine |
| Inputs | https://github.com/UU-Hydro/PCR-GLOBWB_input_example, branch master (commit 7a18b438, 2018-02-05), folder `RhineMeuse30min/` (archive `master.zip`, sha256 cb60cec7077b9834d1d5402cacf86a8df4251ae864fda82e3171e58b8942cf52) |
| Licence | the input_example repository has no licence file (its README: sample data "taken from an old archive", contact E. H. Sutanudjaja). Its soil, forest-property and groundwater values are identical to the matching cells of the authors' published input set, "PCR-GLOBWB 2 input files version 2017_11_beta_1", Zenodo 10.5281/zenodo.1045339, CC-BY-4.0 (checked 2026-12-04; the topography file is an older version). The forcing is CRU TS 3.21 / ERA-40 / ERA-Interim based. Model code GPL-3.0 |
| Size | 9.2 MB in `inputs/` (27 files) |
| KI | `PCR_GLOBWB_2` |

## What is in inputs/
- `cloneMaps/`, `forcing/` (daily precipitation and temperature 2001-2010, 13 x 17 cells),
  `initialConditions/`, `landCover/`, `landSurface/`, `routing/`: unchanged from `RhineMeuse30min/`.
- `groundwater/groundwaterProperties.nc`: the example ships this file global (360 x 720). It is
  cropped here to the clone (lat 46-52.5, lon 3.5-12; values unchanged). Reason: for an input
  larger than the clone, `virtualOS.singleTryNetcdf2PCRobjCloneWithoutTime` does
  `int(np.where(...)[0])`, which numpy 2.4 (the Windows lock pins numpy 2.4.6) rejects with
  `TypeError: only 0-dimensional arrays can be converted to Python scalars`.
- `setup_rhinemeuse_30min.ini`: written for this case from the pinned commit's
  `config/setup_30min.ini` option set and the example's own file names: natural run (irrigation
  and water demand off), Hamon reference ET, all states start at 0 except the example's
  groundwater storage map, 2001-01-01 to 2001-12-31, no spin-up. Outputs: daily discharge,
  annual precipitation, evaporation, runoff, recharge and end-of-year groundwater storage.
  `inputDir`/`outputDir` hold `@INPUT_DIR@`/`@OUTPUT_DIR@`, which the runner fills.

## Run
```
<lock prefix>/env/python.exe run_reference.py   # 0 = reproduced, 2 = differs or model failed, 3 = engine missing
# model dir: --pcrglobwb-model-dir / PCRGLOBWB_MODEL_DIR / <prefix>/source/repo/model beside the interpreter
```
The script copies `inputs/` into a fresh temp dir, fills the ini, puts the environment's
executable folders on PATH (PCR-GLOBWB shells out to PCRaster's `mapattr`), runs
`deterministic_runner.py` with stdin closed (about 1 min 45 s), and reads the netCDF outputs.

## Expected (recorded 2026-12-04 on Windows x86_64 with the lock environment, two clean runs identical)
- 365 daily discharge fields, 103 land cells
- 2001 means over land cells: precipitation 1.24845 m, total evaporation 0.41337 m,
  total runoff 0.44458 m, groundwater recharge 0.32447 m; groundwater storage on 2001-12-31 0.11082 m
- highest-discharge cell (Rhine mouth, 52.25 N 4.75 E): mean 2391.3 m3/s, maximum 4486.6 m3/s on
  day 201 (0-based), 2471.1 m3/s on 2001-07-01
- relative tolerance 1e-5 (counts and the outlet location exact)

This checks that the model reproduces itself on the example; it is a cold start without
spin-up, so the discharge is not a calibrated or validated simulation.
