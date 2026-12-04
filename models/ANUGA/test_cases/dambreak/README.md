# ANUGA — foundation test case: "dambreak"

Synthetic foundation case after ANUGA's own dam-break examples
(`anuga_core/examples/...dam_break`, `validation_tests/analytical_exact/dam_break_*`),
reduced to a few seconds: a 20 m x 10 m flat basin (elevation 0, Manning n 0.01) meshed
with `anuga.rectangular_cross(20, 10)` = 800 triangles; stage 2.0 m for x < 5 m and 0.5 m
elsewhere (initial water volume 170 m³ after vertex interpolation); reflective walls on
all four sides; `domain.evolve(yieldstep=0.5, finaltime=5.0)`. Single process, no MPI
(the "Could not import mpi4py" warning on import is expected). The set-up numbers live in
`inputs/dambreak.json`.

| | |
|---|---|
| Engine | anuga 4.2.0 (compiled C extensions in the wheel), a Python package: the engine is the interpreter that runs the script |
| Source | `inputs/dambreak.json` written for this case (synthetic, public domain); examples: https://github.com/anuga-community/anuga_core |
| Licence | inputs public domain; ANUGA Apache-2.0 |
| KI | `ANUGA` |

## Run
```
python run_reference.py        # the python must carry anuga; 0=PASS 2=FAIL 3=anuga missing
```
The script copies `inputs/` to a fresh temp dir, builds and evolves the domain there with
`set_store(True)` so ANUGA writes `dambreak.sww`, takes water volume, centroid depths and
speeds from the final quantities, reads timestep and triangle counts and the final stage
from the `.sww` (netCDF4, an anuga dependency), compares with `expected.json`, and deletes
the temp dir. `--anuga-bin` / `ANUGA_BIN` are accepted for the harness but only reported:
a package KI is run by its own interpreter.

## PASS criteria (recorded 2026-12-03 with the Windows x86_64 lock build; the Linux server has not run this case yet)
800 triangles, 11 yield steps, final time 5.0 s (exact); water volume 170.0 m³ conserved
(±1e-6); max centroid depth 1.7859 m (±0.002), min 0.4714 m (±0.0005), max speed
1.4419 m/s (±0.0015); `dambreak.sww` with 11 timesteps and 800 volumes, max vertex stage in
the last frame 1.7805 m (±0.002). Two clean runs gave identical numbers. Missing package is
reported (exit 3), never faked.
