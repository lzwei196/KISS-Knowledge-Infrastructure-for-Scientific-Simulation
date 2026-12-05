# Request to the server side: five offline reference mini-cases (2026-12-03)

**Status 2026-12-04 (build 47): no longer needed from the server.** All seven KIs this request covers now ship a portable case made on Windows from public or local data (SimFire quick_test_flat_chaparral, Climate_Projection synthetic_delta_change, CaMa_Flood huaihe_15min_1991, HexWatershed dabie_hexagon, CWatM ayalon_30sec_2001, PCR_GLOBWB_2 rhinemeuse_30min_2001, CLASSIC fi_hyy_2005_2006), and all seven work end to end through frozen Desktop build 47 (docs/SHIP-LOCKS-2026-11-28.md, 'Ninth pass'). The second ask still stands: run the cases once on Linux and report any exit 2.

Who this is for: whoever runs the GeoForge Linux server that holds the KDT validation data.
What is asked: for each of the five KIs below, produce one small offline reference case in the
portable layout the Desktop replays, from the data the server already holds. Everything else in
the Windows campaign is done without the server (94 KIs install, 75 reproduce their reference
case offline; see docs/SHIP-LOCKS-2026-11-28.md, "seventh pass").

Second, smaller ask: run the 41 new cases under `models/<MODEL>/test_cases/<case>/run_reference.py`
once on Linux (`python run_reference.py --<model>-bin <engine>`; exit 0 reproduced, 2 differs,
3 engine missing) and report any exit 2, so platform float drift is known before release.

## Deliverable layout (same as the existing cases, e.g. models/DART/test_cases/lorenz63)

```
models/<MODEL>/test_cases/<case>/
  README.md          what the case is, where the inputs came from, licence, how it was recorded
  run_reference.py   --<model>-bin / <MODEL>_BIN / PATH lookup; copies inputs/ to a temp dir; stdin closed;
                     exit 0 reproduced, 2 differs, 3 engine missing; no machine paths
  expected.json      the values to reproduce, recorded twice (two runs, identical), with tolerances
  manifest.json      sha256 + bytes of every file under inputs/ and of expected.json
  inputs/            the data, 1-20 MB in all
```

Checks the case must pass: `kiss doctor <MODEL>` with no BLOCK and no `hardcoded-paths` finding;
CRLF or LF both fine; no user names, hostnames or absolute paths in the four text files.

Context: 46 Windows-locked KIs installed but shipped no `models/<MODEL>/test_cases/<case>/run_reference.py`.
41 got portable cases authored on 2026-12-03 (public inputs or documented synthetic inputs, hash-pinned,
recorded twice with the Windows lock build). The five below have no public input set small enough to ship,
so an offline case can only come from the server, which holds the data their KDT validation used.
Every one of them is KDT-validated/tested on the server (knowledge_infrastructure.yaml `validation.tier`:
CLASSIC tested, CWatM tested, PCR_GLOBWB_2 tested, CaMa_Flood validated, HexWatershed tested).

Contract for what comes back: `models/<MODEL>/test_cases/<case>/{README.md, run_reference.py, expected.json,
manifest.json, inputs/}` as in the other 41 cases (runner takes `--<model>-bin` / `<MODEL>_BIN` / PATH, exits
0 reproduced, 2 differs, 3 engine missing; copies inputs to a temp dir; no machine paths; manifest holds
sha256+bytes of inputs/* and expected.json). Target size 1-20 MB per case.

| KI | Why nothing public ships | What the server mini-case must contain |
| --- | --- | --- |
| CLASSIC | upstream has no sample forcing; the server's `test_met` sample is not upstream; verifier needs FLUXNET | one site, one year of half-hourly forcing in CLASSIC's netCDF layout (Fss, Fdl, Pre, Ta, Qa, Uv, Pres as separate 1-cell lon/lat files with CLASSIC's time axis); an init netCDF (soil layers, PFT fractions, carbon pools for that cell); a CO2 (optionally CH4) concentration file; job-options + run-parameters namelists pointing at them. A boreal FLUXNET-style tower would do. Engine: the lock's `CLASSIC_serial.exe`. |
| CWatM | pinned archive holds only settings .ini (Rhine 30-arcmin tutorial, mostly PDF/pptx); the tutorial's `cwatm_input30min.zip` + `climate_rhine.zip` were Git-LFS on a `version1.05` ref that no longer exists (LFS URLs 404); main-branch Tutorials carry Danube/Morava settings + output CSVs but no forcing or static maps | Rhine (or a sub-basin such as Morava) 30-arcmin static maps (ldd, cellarea, soil, landcover, topography, waterbody) + ~1 year of daily precip/tavg/ET0 clipped to the basin bbox with the KI's own `tools/build_cwatm_static.py` / `convert_forcing_to_cwatm.py`; est. 5-20 MB. Needs IIASA's data download (cwatm.iiasa.ac.at) on the server first. |
| PCR_GLOBWB_2 | pinned archive has `config/setup_30min*.ini` and RhineMeuse 30-arcmin clone/landmask (477 B each); all parameters and forcing are remote OPeNDAP (`opendap.4tu.nl .../pcrglobwb2_input/`, ~250 GB global; Zenodo 1045339 ~45 GB); no small public subset | run the KI's `tools/fetch_pcrglobwb_inputs.py` for a bbox subset of global_30min on the RhineMeuse clone: 1 month of year-2000 daily forcing and the ~25 landSurface/groundwater/routing NetCDFs clipped; needs PCRaster in the lock env; est. 5-15 MB. |
| CaMa_Flood | pinned zip has `gosh/test1-glb_15min.sh` but `map/` holds only src/ and `inp/` is empty; glb_15min map (GBs) and test runoff come only from the registered Dropbox package (`cmf_v420_pkg_20240430.tar.gz`, `glb_15min.tar.gz`; registration form https://forms.gle/bhq1qWqybeAk157v9); `etc/levee_test` is post-processing only | regionalise one small basin with `map/src/src_region/cut_domain` (a 15-arcmin cut of one river): its ~10 binary map files + diminfo + inpmat + 1 month of 1-deg runoff (`Roff____YYYYMMDD.one`); est. 1-5 MB. Needs the registered package on the server first. |
| HexWatershed | licence NOASSERTION on both repos; pinned archive `example/` has only PNGs; `resource/data/input` is ~66 MB (dem.tif 4 MB, hexgrid30 shp 27 MB, ...); pyhexwatershed `data/susquehanna/input` (3 MB) has no DEM, its configs point outside the repo | a ~50x50 km area with a 90 m DEM (~1 MB GeoTIFF, e.g. the 4 MB resource dem.tif cropped), one pyflowline run to produce the mesh JSON (hexagon, ~5 km) and a config JSON with relative paths, `iFlag_flowline=0`; ship DEM + mesh JSON + config; est. 2-5 MB. Licence of the resource DEM must be confirmed (no SPDX licence in the repo). |

Also for the server: the Linux side has not run any of the 41 new cases; a Linux pass with the same
`run_reference.py` files would show whether the recorded Windows values hold across platforms (RHESSys-style float drift is the known risk).

## Added 2026-12-04: two more KIs without a portable case

The fix pass of 2026-12-04 (build 46) gave SimFire and Climate_Projection Windows locks; both install
through the Desktop but ship no `test_cases/*/run_reference.py`, so they join the five above. The
standing is now 100 locks and 82 KIs that reproduce offline (docs/SHIP-LOCKS-2026-11-28.md, 'Eighth pass').

| KI | Why nothing portable ships | What the mini-case must contain |
| --- | --- | --- |
| Climate_Projection | a data KI: its pipeline reads CMIP6 files (China local set or NEX-GDDP-CMIP6 over the network) and a baseline forcing folder the server holds | one small basin, two or three CMIP6 models, a short historical and SSP window clipped to the basin, a baseline forcing file, and the deltas and adjusted forcing the server pipeline (s1 extract, s2 deltas, s3 apply) produces from them as expected values |
| SimFire | its runs read LANDFIRE fuel and topography fetched at run time; the KI's own `--quick-test` is synthetic and runs offline | a clipped LANDFIRE fuel/topography extract for one small area plus the burned-area outcome the server records for a fixed seed; alternatively the synthetic quick test can become the case on this side, without the server |
