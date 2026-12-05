# CaMa_Flood — foundation test case: "huaihe_15min_1991"

Regional case: CaMa-Flood v4.20 routes one year of daily runoff (1991, the year of the large
Huai River summer flood) through a regional **Huaihe 15-arcmin river map** (44 x 28 cells,
111–122E, 30–37N, 1110 river cells, 0.25-degree runoff input). The global map is
registration-only, so this case ships a small regional clip instead. It comes from a CaMa-Flood v4.20
package (`cmf_v420_pkg`) that a user prepared for the Huaihe and had run before. The map clip
and the runoff file are copied unmodified from that package. The namelist is the one the package's
`gosh/run_huaihe_1d.sh` writes for 1991.

| | |
|---|---|
| Engine | CaMa-Flood v4.20, `MAIN_cmf` (global-hydrodynamics/CaMa-Flood_v4 commit 8dd0ab62876e35edfe625629cdacd72e98fd7a44), Apache-2.0 |
| Map | regional clip `huaihe_15min` of the MERIT-Hydro-based CaMa-Flood `glb_15min` map (basic river map, CC BY 4.0; see Licence) |
| Forcing | daily total runoff 1991 from a VIC run for the Huaihe (`Runoff`, mm/day, 0.25 deg, 44 x 28, north-to-south) |
| KI | `CaMa_Flood` |

## What is in `inputs/` (2,164,023 bytes)
- `map/`: only the 12 files the namelist reads: `diminfo_huaihe_025deg.txt`, `inpmat_huaihe_025deg.bin`
  (0.25-deg input grid to river-cell matrix, 12 input cells per river cell), `nextxy.bin`, `ctmare.bin`,
  `elevtn.bin`, `nxtdst.bin`, `rivlen.bin`, `fldhgt.bin`, `rivwth_gwdlr.bin`, `rivhgt.bin`, `rivman.bin`,
  and `bifprm.txt` (329 bifurcation channels). The package's `1min/` high-resolution folder, the `.ctl`
  files and the other map products are not needed and are not shipped.
- `runoff/huaihe_runoff_1d_1991.nc`: the whole 1991 runoff file (365 days, 1.8 MB, NetCDF-4). One year
  fits the size target, so the file is not cut. Cells outside the VIC domain hold -9999. CaMa adds them like
  any other value and then clips the cell runoff at 0. This is how CaMa reads them, and the package's runs
  read them the same way.

sha256 and byte counts of every file are in `manifest.json`.
The hashes are for the LF bytes of the two text files (`diminfo_huaihe_025deg.txt`, `bifprm.txt`).
A Windows checkout with `core.autocrlf=true` turns them into CRLF. The engine reads both forms, and a run with
CRLF copies gave the same PASS.

## Run
```
python run_reference.py    # finds MAIN_cmf (or $CAMA_FLOOD_BIN, --cama_flood-bin); 0=PASS 2=checks failed 3=engine missing
```
It copies `inputs/` to a fresh temp dir. It writes `input_cmf.nam` there: the package's gosh namelist with
paths relative to the run dir (`./map/...`, `./runoff/...`). It then runs `MAIN_cmf` in that dir with
stdin closed and `OMP_NUM_THREADS` defaulting to 1. The namelist settings:
- Cold start 1991-01-01 to 1992-01-01, `DT = 86400`, adaptive time step (`LADPSTP`), bifurcation channels
  on (`LPTHOUT`, `CPTHOUT = bifprm.txt`).
- `PMANRIV = 0.03`, `PMANFLD = 0.26`, `PCADP = 0.7`, `PDSTMTH = 10000`.
- NetCDF runoff input (`LINPCDF`, `CVNROF = 'Runoff'`) with `LINTERP` through the inpmat.
- Output variables `outflw,rivdph,sfcelv,flddph,fldfrc`, daily.

The run differs from the gosh script in two ways, and neither changes the physics:
- `LOUTCDF = .FALSE.` writes the daily outputs as plain direct-access float32 maps (`outflw1991.bin`, ...,
  one 44 x 28 record per day). The runner can then read them with numpy alone. This is the KI's
  `configure_simulation.py --output_format binary` form.
- `LRESTCDF = .FALSE.` writes the end-of-year restart as binary.

The engine takes about 15 s with one thread. The Windows engine is the lock product
`src/MAIN_cmf.exe` with its DLL closure beside it. When the lock's MSYS2 runtime bin exists above the
engine, the runner puts it on PATH as well.

PASS means all of the following:
- `MAIN_cmf` returns 0 and `log_CaMa.txt` ends with `CALCULATION END`.
- All five output maps have 365 records with finite values on all 1110 river cells.
- All 30 numeric checks in `expected.json` are within tolerance.

## Expected (recorded 2026-12-04 with the Windows x86_64 lock build)
| check | value |
|---|---|
| river cells / days | 1110 / 365 |
| domain mean / max daily discharge | 61.93 / 15244 m3/s |
| domain mean river depth, max flood depth | 1.212 m, 12.49 m |
| Bengbu cell (26,17: 117.375E 32.875N, upstream area 123,920 km2): mean / peak discharge | 1426 / 7488 m3/s, peak on day 199 (18 July) |
| upper Huai cell (20,18) mean / peak | 582 / 5216 m3/s, day 193 |
| Huai below Hongze Lake (35,19) mean / peak | 2083 / 13188 m3/s, day 192 |
| domain mouth (41,21) mean / peak | 2357 / 15243 m3/s, day 193 |
| storage at year end (river / floodplain) | 11.634 / 0.030 x 1e9 m3 (start 11.413) |

Three clean runs (`OMP_NUM_THREADS` = 1, 1, 4) gave byte-identical output maps, so the build is deterministic.
The tolerances are 1e-3 relative on discharge and depth statistics, 1 day on peak timing, 0.01 m on
depths and elevations, and 0.005e9 m3 on storages. They leave room for other builds. The Linux server
and double-precision builds have not run this case yet. The simulated Bengbu peak of about 7,500 m3/s in mid-July
is a plausible size for the July 1991 flood. This is only a sanity remark: the case is a regression check
of the engine, not a calibration, and no gauge data were compared.

## Agreement with the package's earlier run
The package holds one earlier 1991 run made with the same namelist (`out/huaihe_1991`). It was made with a
Linux/WSL build of the same v4.20 source, in double precision. Its output folder holds no output maps,
only `log_CaMa.txt`. Its log shows why:
- That build's `adm/Mkinclude` set `-DUSE_NETCDF`. CaMa's switch is `-DUseCDF_CMF`, so netCDF was off.
- As a result, the earlier run never read the runoff file: its log has no `read runoff` lines, compared
  with 365 in this run. Global inflow stays 0 and storage stays at the initial 11.413e9 m3 all year.
- The `o_*.nc` outputs were never written.

The Windows lock build has netCDF on and reads all 365 days. Compared line by line:
- Both logs have 68,985 water-balance lines. The adaptive step count is identical on every day (NT = 189).
- Both start from the same initial storage (11.413e9 m3).
- The global river storage matches to all printed digits until 19 January. Until then the runoff is close
  to zero, and the earlier run had none.
- From 20 January the runs separate, because only this run receives runoff. In mid-July this run
  holds 33.8e9 m3 against the earlier run's 11.413e9 m3.
- The flooded-area column differs slightly from the first step. This build is single precision
  (`-DSinglePrec_CMF`), and cells sitting at bankfull flip differently.

There are no earlier discharge outputs to compare. The expected values therefore come from the
Windows lock build only.

## Licence
- **Code**: CaMa-Flood v4 is Apache-2.0 (upstream `LICENSE`). The upstream README notes that data is
  distributed under a different licence.
- **Map data**: the CaMa-Flood product page states two terms. The basic river map (without the 3" and 15"
  data) is distributed under **CC BY 4.0**. The advanced map with 3" data is shared only on request.
  Downloading the package requires registration through a Google Form "for registration and license
  agreement"; the text of that agreement is not public and was not seen.
  The map is derived from **MERIT Hydro**, which is dual-licensed CC BY-NC 4.0 or ODbL 1.0. MERIT Hydro's
  page asks users not to redistribute MERIT Hydro "in whole and in its original format" on other websites
  without written permission. It also asks that derived data be made publicly available.
- **This clip**: a 44 x 28 cell, 15-arcmin piece of the basic `glb_15min` map. It has no 3" or 15" data, and
  the `1min/` folder is left out. It is not MERIT Hydro in whole or in its original format. The inpmat,
  river width and depth, Manning and bifurcation files appear to have been generated with CaMa-Flood's own
  map tools (the package keeps their `src_param`/`src_region` folders).
  Under the stated CC BY 4.0 terms, redistribution with attribution looks allowed. Attribution:
  - CaMa-Flood: Yamazaki et al. (2011), Water Resources Research 47, W04501.
  - MERIT Hydro: Yamazaki et al. (2019), Water Resources Research 55, 5053–5073.
  - Map data: the CaMa-Flood developers (University of Tokyo).
- **Runoff file**: the package owner's own VIC simulation output. The package states no licence for it, or
  for the meteorological forcing behind it. Its redistribution rests on the owner's permission.

## Known KI gaps
- `tools/run_cama.py` runs a bash gosh script (`bash <script>`) with a fixed `KISSPATH_BINARIES/cmf_v420_pkg`
  root. That does not fit a portable temp-dir run on Windows, so this case runs `MAIN_cmf` directly with the
  gosh namelist. The namelist uses `./` paths, not `../`, so the tool's dt_cama_001 relative-path warning
  does not apply.
- `tools/configure_simulation.py` writes `LPTHOUT = .FALSE.` and `PMANFLD = 0.10`. The package's gosh script,
  which made the earlier run, uses bifurcation and `PMANFLD = 0.26`. This case follows the package.
