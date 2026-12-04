# SuperflexPy — foundation test case: "hymod_synthetic"

Foundation case on the model SuperflexPy itself ships: the Hymod unit defined in
`superflexpy/implementation/models/hymod.py` (UpperZone Smax 50 mm, m 0.01, beta 2;
splitter 0.6/0.4; three linear channel reservoirs and one linear lower zone, all k 0.1;
every store starts at S0 = 10 mm; implicit Euler with the Pegasus root finder). No
public forcing sample ships with the package, so `inputs/forcing.csv` holds one synthetic
year (365 days) of daily precipitation (40 % wet days, gamma-distributed, 778.7 mm) and
PET (seasonal sinusoid, 634.0 mm) from a seeded generator.

| | |
|---|---|
| Engine | superflexpy 1.3.2 (numba-accelerated), a Python package: the engine is the interpreter that runs the script |
| Source | model from the installed package (`superflexpy.implementation.models.hymod.model`); `inputs/forcing.csv` written for this case (synthetic, public domain); docs: https://superflexpy.readthedocs.io |
| Licence | inputs public domain; SuperflexPy LGPL-3.0 |
| KI | `SuperflexPy` |

## Run
```
python run_reference.py        # the python must carry superflexpy; 0=PASS 2=FAIL 3=superflexpy missing
```
The script copies `inputs/` to a fresh temp dir, sets the unit's timestep (1 day) and
inputs, resets the states, runs `get_output()`, saves the outflow to `streamflow_mm.csv`,
reads the five end states with `get_internal(..., "state_array")`, closes the water
balance (AET = P - Q - dS), compares with `expected.json`, and deletes the temp dir.
`--superflexpy-bin` / `SUPERFLEXPY_BIN` are accepted for the harness but only reported:
a package KI is run by its own interpreter.

## PASS criteria (recorded 2026-12-03 with the Windows x86_64 lock build; the Linux server has not run this case yet)
365 daily outflows; total outflow 361.39 mm (±0.4), peak 2.3773 mm/day (±0.0024) on
day 356 (exact), minimum 0.1912 mm/day (±2e-4); end storage 79.84 mm (±0.08); AET from
the water balance 387.51 mm (±0.4) and inside [0, PET sum]; P and PET totals read back
from the CSV (±0.001). Two clean runs gave identical numbers. Missing package is reported
(exit 3), never faked.
