# SUMMA — foundation test case: "celia1990"

Authentic foundation case: SUMMA's official **synthetic test case 1**, the Celia et al. (WRR 1990)
infiltration experiment: a 1-D soil column of 100 layers with prescribed-head upper and lower
boundaries, 1 GRU / 1 HRU, 120 half-hourly steps (2000-01-01 00:30 .. 2000-01-03 12:00).
It is the first case of the `summaTestCases_3.0` suite that the SUMMA team uses to validate builds.

| | |
|---|---|
| Engine | SUMMA 3.0.0 (CH-Earth/summa commit 2213bc5), binary `summa` (netCDF/HDF5 DLLs beside it) |
| Source | `summaTestCases_3.0.tar.gz` from the HydroShare resource "SUMMA v3.x Test Cases" https://www.hydroshare.org/resource/e4df3065264341a48017f6d2f4ad030c/ (sha256 `35a66bd3fadf3e4cd3a1ba4a1fcc328b8d69c06f1264a29068751da25e23d829`, 649 MB) |
| Licence | CC BY 4.0 (HydroShare resource rights); SUMMA itself GPL-3.0 |
| KI | `SUMMA` |

## What is shipped (inputs/, ~140 KB)
* `settings/celia1990/` — the nine celia1990 settings files (decisions, parameter info, local attributes,
  trial parameters, initial conditions, forcing list/info), unmodified.
* `settings/meta/Model_Output.txt` and `settings/*.TBL` (Noah-MP tables) — the shared settings, unmodified.
* `forcing/celia1990_forcing.nc` — the synthetic forcing, unmodified.
* `summa_fileManager_celia1990.txt` — the upstream file manager with its three `<BASEDIR>` paths made
  **relative** (`./settings/`, `./forcing/`, `./output/`) and the `syntheticTestCases/celia1990/` prefix of
  the settings entries shortened to `celia1990/` to match the shipped layout. Upstream fills `<BASEDIR>`
  with an absolute path via `installTestCases_local.sh`; everything else is byte-identical.

## Run
```
python run_reference.py    # finds summa (or $SUMMA_BIN, --summa-bin); 0=PASS 2=checks failed 3=binary/netCDF4 missing
# equivalently, in a dir with the file manager + settings/ + forcing/ + empty output/:
#   summa -p never -s _testSumma -m summa_fileManager_celia1990.txt
```
PASS = "finished simulation successfully" on stdout, `output/celia1990_testSumma_timestep.nc` with
120 time steps and 100 soil layers, final-step infiltration ~ 1.7503e-7 m/s, zero surface runoff,
top-layer matric head ~ -0.7489 m and volumetric liquid water ~ 0.2005, bottom-layer matric head and
column-total soil water as recorded in `expected.json`. The values equal the upstream
`output_benchmark` NetCDF to all printed digits (recorded 2026-12-03 with the Windows x86_64 lock
build, `kiss/locks/SUMMA/windows-x86_64.yaml`; the Linux server has not run this case yet).
Runtime < 1 s. Missing binary is reported (exit 3), never faked. Reading the output needs the
`netCDF4` Python package (pinned by the SUMMA lock).
