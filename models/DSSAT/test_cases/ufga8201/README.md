# DSSAT — foundation test case: "ufga8201"

Authentic foundation case: the classic DSSAT maize experiment **UFGA8201** ("MZ NIT X IRR,
GAINESVILLE 2N*3I": Gainesville, Florida, 1982, cultivar McCurdy 84aa on Millhopper Fine Sand),
run with **CERES-Maize (MZCER048)** in batch mode for treatments 1-4 (rainfed / irrigated x low / high
nitrogen). `inputs/` reproduces the layout of a DSSAT48 installation with only what this experiment
needs:

* `Maize/UFGA8201.MZX`, `Maize/UFGA8201.MZA`, `Weather/UFGA8201.WTH`, `Soil/SOIL.SOL` — unmodified
  files of https://github.com/DSSAT/dssat-csm-data (commit 99c95b340acb9515c2d0a8ab582f5fbbf076f345);
* `Genotype/MZCER048.{CUL,ECO,SPE}`, `Pest/MZCER048.PST`, `StandardData/*`, `*.CDE`, `DSCSM048.CTR`,
  `MODEL.ERR`, `DSSATPRO.v48` — unmodified `Data/` files of the engine source at the lock's commit.

The runner writes two files into the run dir: `DSSATPRO.V48`/`.L48` (the upstream profile template with
every `C: \DSSAT48` entry pointed at the run dir) and `DSSBatch.v48` (one line per treatment), then
runs `dscsm048 MZCER048 B DSSBatch.v48`. DSSAT reads the profile from the current directory first, so
no installation under `C:\DSSAT48` is needed. (The `DSSATPRO` path fields are 80 characters wide:
the run dir must stay short, which `tempfile.mkdtemp()` honours.)

| | |
|---|---|
| Engine | DSSAT Cropping System Model 4.8.5.041, `dscsm048`, DSSAT/dssat-csm-os commit 40793f8d654ca033d027ec3a6cea53cf2f546602 (BSD-3-Clause, DSSAT Foundation) |
| Experiment data | DSSAT/dssat-csm-data commit 99c95b340acb9515c2d0a8ab582f5fbbf076f345 (`Maize/UFGA8201.*`, `Weather/UFGA8201.WTH`, `Soil/SOIL.SOL`); the DSSAT Foundation publishes this data with its model, the repository itself carries no licence file |
| KI | `DSSAT` |

## Run
```
python run_reference.py    # finds dscsm048 (or $DSSAT_BIN, --dssat-bin); 0=PASS 2=checks failed 3=binary missing
# equivalently, in the prepared dir:  dscsm048 MZCER048 B DSSBatch.v48
```
PASS = `Summary.OUT` with 4 runs: HWAM 2293 / 2293 / 8207 / 11854 kg/ha, CWAM 6556 / 7538 / 14578 /
22454 kg/ha, anthesis 1982133, maturity 1982185 for all, season precipitation 661 mm, ET 290 / 333 /
428 / 471 mm, irrigation 13 / 13 / 264 / 264 mm; `OVERVIEW.OUT`, `PlantGro.OUT`, `Evaluate.OUT`
written. Engine run time about 0.3 s.

Values recorded on 2026-12-03 with the Windows x86_64 lock build (`kiss/locks/DSSAT/windows-x86_64.yaml`);
the Linux server has not run this case yet. Missing binary is reported (exit 3), never faked.
