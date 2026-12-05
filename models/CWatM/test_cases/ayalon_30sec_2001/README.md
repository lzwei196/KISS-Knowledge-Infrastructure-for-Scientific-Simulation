# CWatM - reference case "ayalon_30sec_2001"

One year (2001) of CWatM on the Ayalon basin (Israel) at 30 arcsec (about 1 km), clipped from the
input set its authors published with the CWatM wastewater paper. It needs no server data and no
network access.

| | |
|---|---|
| Engine | CWatM (iiasa/CWatM develop, commit 5e5c4557 as pinned by the windows-x86_64 lock; its banner prints `develop 86066b1`), `run_cwatm.py`; a Python KI: the interpreter running the script is the engine |
| Inputs | "Input data for CWatM - Israel/Ayalon" (Fridman et al.), Zenodo 10.5281/zenodo.14929981, `data_ayalon.zip` (680,740,757 bytes, md5 068e101e9d045ffa9dc618839712938a, sha256 c727a4408a71752411b9b5ebf04be1cf80c3067be7391ca59d569d656f32fbbe) and `model_settings_Ayalon.zip` (option set of `ayalon_s0_calibrated.ini`) |
| Licence | inputs CC-BY-4.0 (Zenodo record licence; cite Fridman et al., Geosci. Model Dev. 18, 3735-, 2025, and the Zenodo record). The GSWP3-W5E5 forcing in it is the ISIMIP3a product, also CC-BY-4.0. Model code GPL-3.0 |
| Size | 14 MB in `inputs/` (65 files) |
| KI | `CWatM` |

## What is in inputs/
Every file was cut from `data_ayalon.zip` with a netCDF4 script. Values, variable names, dtypes and attributes are unchanged; only the extent is reduced. Each file's `history` attribute names its source member.
- `cwatm_input30sec/` (areamaps, groundwater, landcover/{forest,grassland,irrNonPaddy,irrPaddy},
  landsurface, routing, soil): the 120 x 120 cell window of the basin mask
  `areamaps/maskmap_ayalon1km.nc` (lon 34.504-35.495 E, lat 31.504-32.495 N; 1122 basin cells),
  cut from the 540 x 660 cell originals. `landsurface/fractionLandcover-0.nc` keeps only its
  2001 field.
- `climate/gswp3-w5e5_obsclim_<var>_daily_2001.nc` (pr, tas, tasmin, tasmax, ps, hurs, sfcWind,
  rsds, rlds): 2001 (365 days) of the 0.5 deg `..._daily_1991_2019.nc` files, on the 4 x 4 cells
  lon 34.25-35.75, lat 31.25-32.75.
- `metaNetcdf.xml`: unchanged.
- `settings_ayalon_2001.ini`: written for this case from `ayalon_s0_calibrated.ini`. It is a natural
  run: water demand, irrigation, lakes and reservoirs, MODFLOW, wastewater, desalination and meteo
  downscaling (worldClim) are off. It is a cold start running 01/01/2001 to 31/12/2001, with land cover
  fixed at 2001 and the s0 calibration parameters. The gauge is at 34.795 E 32.037 N.
  Outputs: daily discharge (gauge time series and map stack), monthly and annual precipitation
  and total ET, monthly groundwater recharge, and annual runoff. `PathRoot`/`PathOut` hold
  `@CASE_IN@`/`@CASE_OUT@`, which the runner fills.

## Run
```
<lock prefix>/env/python.exe run_reference.py   # 0 = reproduced, 2 = differs or model failed, 3 = engine missing
# launcher: --cwatm-dir / CWATM_DIR / the folder holding the imported cwatm package (run_cwatm.py)
```
The script copies `inputs/` into a fresh temp dir and fills the settings file. It runs
`run_cwatm.py settings_ayalon_2001.ini -l` with stdin closed (about 15 s), then reads
`discharge_daily.csv` and the netCDF outputs.

## Expected (recorded 2026-12-04 on Windows x86_64 with the lock environment; two clean runs gave identical values)
- 365 daily gauge values, 1122 basin cells
- gauge discharge: mean 2.6971 m3/s, maximum 69.711 m3/s on day 337 (0-based, 2001-12-04),
  60.952 m3/s on 2001-01-25, 156 days below 0.005 m3/s
- 2001 basin means (m/day): precipitation 1.3826e-3, total ET 3.1238e-4, runoff 2.9169e-4;
  total ET 5.7057e-4 in March and 2.5433e-5 in August
- discharge over all basin cells and days: mean 0.067373 m3/s, maximum 70.528 m3/s
- relative tolerance 1e-5, with small absolute floors (counts and day index exact)

This checks that the model reproduces itself on these inputs. It is a cold start without spin-up
and has water management switched off, so the discharge is not the calibrated s0 simulation of the
paper.
