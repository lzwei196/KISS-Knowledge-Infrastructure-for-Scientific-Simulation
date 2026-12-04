# OGGM — foundation test case: "idealised_constant_bed"

Synthetic foundation case taken from **OGGM's own numerics tests**: the idealised
constant-slope glacier of `oggm/tests/funcs.py::dummy_constant_bed` run as in
`oggm/tests/test_numerics.py::test_constant_bed`. A rectangular bed falls linearly from 3000 m
to 1000 m over 200 grid points of 100 m (width 3 pixels = 300 m); a `LinearMassBalance` with the
ELA at 2600 m (3 mm w.e./m) feeds the `FluxBasedModel`, which runs from an ice-free bed for
500 years with a fixed 10-day time step (about 3 s including import). `inputs/idealised_bed.json`
carries these parameters. `cfg.initialize_minimal()` is used: nothing is downloaded and nothing
is written outside the temp dir.

| | |
|---|---|
| Engine | oggm 1.6.3, package KI: the workspace interpreter imports `oggm` |
| Source | set-up from the oggm 1.6.3 wheel's test suite (`oggm/tests/funcs.py`, `oggm/tests/test_numerics.py`); upstream https://github.com/OGGM/oggm |
| Licence | BSD-3-Clause (OGGM); the inputs are synthetic |
| KI | `OGGM` |

## Run
```
python run_reference.py    # the interpreter must import oggm; 0=PASS 2=FAIL 3=package missing
```
The script copies `inputs/` to a fresh temp dir, calls `cfg.initialize_minimal()`, builds the
`RectangularBedFlowline`, runs the `FluxBasedModel` to years 100, 300 and 500 and reads
length, area, volume, maximum thickness and the specific mass balance at year 500.

## PASS criteria (recorded 2026-12-03 with the Windows x86_64 lock build; the Linux server has not run this case yet)
- model year 500 reached, `glen_a` = 2.4e-24 from oggm's `params.cfg`
- length 10800 m (one grid cell band), area 3.24 km2, volume 0.55604 km3 (0.1 % band),
  maximum thickness 191.6 m, specific mass balance +101.8 mm w.e. (not yet in equilibrium, as
  the upstream test expects before year 700)
Two clean runs gave identical values. A missing package is reported (exit 3), never faked.
