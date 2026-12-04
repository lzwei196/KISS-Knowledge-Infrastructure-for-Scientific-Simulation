# PIHM - foundation test case: "shalehills"

Authentic foundation case: the official Flux-PIHM example **ShaleHills** of MM-PIHM v1.0.0
(`input/ShaleHills`: the Shale Hills Critical Zone Observatory, Pennsylvania; 535 triangular
elements, 20 river segments, Noah land-surface module, 60 s model step, hourly LSM step).

`inputs/` holds the twelve `ShaleHills.*` files Flux-PIHM reads (att, bc, calib, geol, lai, lsm,
mesh, meteo, para, rad, riv, soil) and `vegprmt.tbl`. All are the unmodified upstream bytes
**except `ShaleHills.para`**, whose `END` line is changed from `2010-01-01 00:00` to
`2008-10-27 00:00`: the shipped 14-month run needs about 1 s of wall time per model hour on this
build (hours), the 7-day run about 75 s. The BGC / RT / FBR input files of the folder (bgc, cdbs,
chem, cini, prep, bedrock) belong to other MM-PIHM builds and are not part of the case.

| | |
|---|---|
| Engine | MM-PIHM v1.0.0 Flux-PIHM, binary `flux-pihm` |
| Source | github.com/PSUmodeling/MM-PIHM tag v1.0.0, `input/ShaleHills/`, `input/vegprmt.tbl` |
| Licence | MIT (MM-PIHM LICENSE.md) |
| KI | `PIHM` |

## Run
```
python run_reference.py    # finds flux-pihm (or $PIHM_BIN, --pihm-bin); 0=PASS 2=FAIL 3=binary missing
# equivalently, in a dir with input/ShaleHills/, input/vegprmt.tbl and an empty output/:
#   flux-pihm -o run ShaleHills          (writes output/run/ShaleHills.*.txt|.dat)
```
PASS = exit code 0, `output/run/ShaleHills.river.flx1.txt` and `ShaleHills.gw.txt` with 7 daily rows
(2008-10-21..2008-10-27; 20 segments / 535 elements), outlet channel flux, day-1 peak segment flux
and day-7 groundwater storage within the recorded tolerances (see expected.json). The authors'
full-period reference run shipped in `output/ShaleHillsTestRun/ShaleHills.river.flx1.dat` gives
day-1..7 maxima that the Windows build reproduces within about 2 percent (informational).
Values recorded 2026-12-03 with the Windows x86_64 lock build (the Linux server has not run this
case yet). Missing binary reported, never faked.
