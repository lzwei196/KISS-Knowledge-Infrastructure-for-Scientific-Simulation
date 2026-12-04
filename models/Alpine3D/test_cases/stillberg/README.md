# Alpine3D — foundation test case: "stillberg"

Authentic foundation case: the **Stillberg example** of the Alpine3D distribution (`doc/examples/Stillberg`):
the 17 x 17 cell, 100 m Dischma/Stillberg domain above Davos (`dischma.dem`, `dischma.lus`, 13 initial
snow/soil profiles by land-use class, 10 SMET weather stations, one point of interest `9_13`). The
upstream `run.sh` simulates 2014-10-01 .. 2014-12-31; this case runs the **first 15 days**
(`--startdate=2014-10-01T01:00 --enddate=2014-10-16T00:00`), which includes the first snowfall on
14 October and finishes in about half a minute. `inputs/` are the unmodified upstream files
(`input/` and `setup/io.ini`).

| | |
|---|---|
| Engine | Alpine3D 3.2.0 (libsnowpack 3.6.0, MeteoIO 2.9.0), WSL Institute for Snow and Avalanche Research SLF, binary `alpine3d` |
| Source | `doc/examples/Stillberg/` of Alpine3d-3.2.0-x86_64.exe (gitlabext.wsl.ch alpine3d packages) |
| Licence | LGPL-3 (`doc/License.txt` of the distribution) |
| KI | `Alpine3D` |

## Run
```
python run_reference.py    # finds alpine3d (or $ALPINE3D_BIN, --alpine3d-bin); 0=PASS 2=checks failed 3=binary missing
# equivalently, from setup/ with ../output/grids and ../output/snowfiles created:
#   alpine3d --iofile=./io.ini --enable-eb --np-ebalance=1 --np-snowpack=1 --startdate=2014-10-01T01:00 --enddate=2014-10-16T00:00
```
PASS = 75 daily grid files in `output/grids/` (HS, SWE, ISWR, TA, soil temperature), the SWE grid of
2014-10-15 12:00 with 289 cells, maximum 13.19 kg/m2, domain sum 1681 kg/m2 and 181 snow-covered
cells (10.28 kg/m2 maximum one day earlier), snow depth maximum 0.134 m, and the 2-hourly POI series
`output/9_13_dischma.smet` with 180 records (TA max 12.19 degC, modelled surface temperature 1.47 degC
at the end). Engine run time about 25 s single-threaded.

Values recorded on 2026-12-03 with the Windows x86_64 lock build (`kiss/locks/Alpine3D/windows-x86_64.yaml`);
the Linux server has not run this case yet. Missing binary is reported (exit 3), never faked.
