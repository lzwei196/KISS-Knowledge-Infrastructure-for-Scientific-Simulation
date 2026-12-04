# CAESAR_Lisflood - foundation test case: "plane"

Synthetic foundation case for **HAIL-CAESAR** (the C++ port of CAESAR-Lisflood the KI runs). The
upstream v1.0 archive ships parameter files only (`test/*.params` name DEMs and rain files that are
not in the repository), so the inputs were generated for this case from the documented formats:

* `plane.asc` - ESRI ASCII grid, 40 rows x 30 columns of 10 m cells: a plane sloping 2 percent
  towards the bottom edge with a 5 percent cross-slope V channel in the middle column, so the
  catchment drains through an outlet on the grid edge as the HAIL-CAESAR README requires.
* `rain.txt` - one rain rate per model hour in mm/h: 0, 40, 40, then 0 for nine hours (80 mm).
* `plane.params` - LSDCatchmentModel parameter file (the keys of `test/SwaleTest.params`):
  11 model hours, hydrology only (`hydro_model_only yes`), TOPMODEL m = 0.01, Manning n = 0.04,
  hourly time series (`plane_timeseries.dat`) and water-depth rasters every 180 minutes.

| | |
|---|---|
| Engine | HAIL-CAESAR v1.0 (D. Valters), binary `HAIL-CAESAR` (serial build) |
| Source | inputs synthetic (this case); engine from github.com/dvalters/HAIL-CAESAR tag v1.0 |
| Licence | inputs: part of this KI library; HAIL-CAESAR: GPL-3.0 |
| KI | `CAESAR_Lisflood` |

## Run
```
python run_reference.py    # finds HAIL-CAESAR (or $CAESAR_LISFLOOD_BIN, --caesar-lisflood-bin); 0=PASS 2=FAIL 3=binary missing
# equivalently, in a dir holding the three inputs:  HAIL-CAESAR ./ plane.params
```
PASS = "THE SIMULATION IS FINISHED", `plane_timeseries.dat` with 11 hourly rows, outlet discharge
peaking in hour 4 at the recorded value and receding to the recorded hour-11 value, zero sediment
flux, and water-depth rasters at 180 / 540 min with the recorded wet-cell counts and totals.
Values recorded 2026-12-03 with the Windows x86_64 lock build (the Linux server has not run this
case yet); deterministic (two runs identical). Missing binary reported, never faked.
