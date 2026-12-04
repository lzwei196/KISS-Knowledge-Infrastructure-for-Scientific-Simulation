# CREST — foundation test case: "minibasin"

Synthetic foundation case for the EF5 engine in its CREST + kinematic-wave configuration
(the configuration the CREST KI drives). No public EF5 sample basin small enough to ship exists: the
manual's `EF5Demo/FF` folder is not published, HyDROSLab's `EF5-dockerized` Kentucky demo is ~1.2 GB
(900 two-minute MRMS grids) without a licence, and the AHWALab `EF5-builder-toolkit` example is Git-LFS
data without a licence. This case therefore uses a small basin **generated from EF5's documented input
format** (ESRI ASCII grids, time-named ASCII forcing, INI-style `control.txt`); it exercises grid
loading, basin delineation from the DDM/FAM, hourly forcing ingestion, the CREST water balance,
kinematic-wave hillslope + channel routing and the gauge time-series writer.

| | |
|---|---|
| Engine | EF5 1.2.3, official HyDROSLab win64 release `ef5_win64.zip` (binary `ef5`) |
| Inputs | synthetic (this folder), ~60 KB |
| Licence | EF5 is public domain (Unlicense); the synthetic inputs carry no third-party rights |
| KI | `CREST` (the `EF5` KI ships the same basin with a different storm) |

## The basin (inputs/)
* `basic/dem.asc`, `basic/ddm.asc`, `basic/fam.asc`: 12 columns x 10 rows of 0.01 deg cells, lower-left
  corner 100.0 E / 30.0 N (`PROJ=geographic`). Row 6 from the top is the channel, flowing east (ESRI
  direction 1); rows above flow south (4) and rows below flow north (64) into it. `dem = 50 + 2*(11-col) +
  4*|row-5|` m, so hillslopes drop 4 m per cell toward the channel and the channel drops 2 m per cell
  eastward. `fam` counts the cell itself (`SELFFAM=true`): hillslope cells 1..5, channel cells 10*(col+1),
  outlet 120 cells. The gauge `outlet` sits on the outlet cell (100.115 E, 30.045 N), `OUTPUTTS=TRUE`.
* `precip/precip_YYYYMMDDHH.asc` (48 hourly grids, mm/h): 12 mm/h for 6 h (06:00-12:00 on 2015-06-01) on the western, upstream half of the basin only, then 20 mm/h for 3 h (06:00-09:00 on 2015-06-02) over the whole basin (96 mm basin-average).
* `pet/pet_YYYYMMDD.asc` (5 daily grids, 4 mm/d; the extra days bracket the run because EF5's daily
  reader looks one file ahead/behind).
* `control.txt`: CREST parameters WM=120 mm, B=0.6, IM=2 %, KE=1.0, FC=8 mm/h, IWU=40 %; KW parameters
  UNDER=1.0, LEAKI=0.05, TH=8 (channel where FAM > 8), ISU=0, ALPHA=3.0, BETA=0.6, ALPHA0=1.5;
  `TIMESTEP=1h`, 2015-06-01 00:00 .. 2015-06-02 23:00, `OUTPUT=output`.

## Run
```
python run_reference.py    # finds ef5 (or $CREST_BIN, --crest-bin); 0=PASS 2=checks failed 3=binary missing
# equivalently, in a dir with control.txt + basic/ + precip/ + pet/ + empty output/:  ef5 control.txt
```
PASS = `output/results.json` (missingQPE = missingQPF = 0) and `output/ts.outlet.crest.csv` with 47 hourly
rows, peak discharge 14.28 m3/s at 2015-06-02 12:00, final discharge 11.5 m3/s, mean 5.2653 m3/s,
precipitation column summing to 96.0 mm, final soil moisture 84.07 % (recorded 2026-12-03 with the
Windows x86_64 lock build, `kiss/locks/CREST/windows-x86_64.yaml`; the Linux server has not run this case
yet). Runtime < 1 s of model time. Missing binary is reported (exit 3), never faked.

Note: the official EF5 1.2.3 **Windows** build writes `results.json` as its last action and then does not
return to the caller; `run_reference.py` waits for that marker (plus one second) and terminates the
lingering process. The Linux build exits normally.
