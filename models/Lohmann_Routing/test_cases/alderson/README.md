# Lohmann_Routing — foundation test case: "alderson"

Foundation case for the Lohmann routing program (`rout`, UW-Hydro `VIC_Routing`): the **Ohio-basin
sample network** that the upstream package ships in `samp_inputs/` (`oh.flowd` flow directions,
`oh.fract` cell fractions, `oh.uh_all` grid-cell unit hydrograph; 1/8 degree) routed to the
**ALDERSON** station of the sample station file (column 76, row 30; 29 upstream cells on the
Greenbrier River, WV) for calendar year 1990.

**The runoff forcing is synthetic.** The upstream package contains no VIC flux files (and no xmask
file), so this case ships generated `inputs/flux/fluxes_<lat>_<lon>` files for the 29 upstream cells:
daily 1990 rows `year month day prec et runoff baseflow` with baseflow 1 mm/day, et 1 mm/day,
runoff 20 mm/day on 11-13 April 1990 and 0 otherwise, prec = runoff + 2. `inputs/rout.inp` uses the
sample's velocity (1.5 m/s) and diffusivity (800 m2/s), a constant 12 500 m cell size in place of the
missing xmask, and `stn.txt` asks the program to build the station unit hydrograph (`NONE`). The
anchors are therefore a routing test (mass conservation and timing of a known pulse), not a
hydrological validation.

| | |
|---|---|
| Engine | `rout` (Lohmann et al. 1996/1998 routing), UW-Hydro/VIC_Routing commit ee66188668154538b2605b001e78141d6b855deb |
| Source | https://github.com/UW-Hydro/VIC_Routing `samp_inputs/oh.flowd`, `oh.fract`, `oh.uh_all` (unmodified); the repository carries no licence file (UW Hydrology public sample data) |
| KI | `Lohmann_Routing` |

## Run
```
python run_reference.py    # finds rout (or $LOHMANN_ROUTING_BIN, --lohmann-routing-bin); 0=PASS 2=checks failed 3=binary missing
# equivalently, in a dir with the inputs and an empty out/:  rout rout.inp
```
PASS = "Routing station: ALDERSON" on stdout, `out/ALDER.day` with 365 rows, mean 1577.28 cfs,
peak 28 467.3 cfs on 12 April 1990 (day index 101), annual routed depth 424.69 mm in
`out/ALDER.day_mm`, April mean 4066.75 cfs in `out/ALDER.year`, and the generated `ALDER.uh_s`.
Engine run time about 0.1 s.

Values recorded on 2026-12-03 with the Windows x86_64 lock build (`kiss/locks/Lohmann_Routing/windows-x86_64.yaml`);
the Linux server has not run this case yet. Missing binary is reported (exit 3), never faked.
