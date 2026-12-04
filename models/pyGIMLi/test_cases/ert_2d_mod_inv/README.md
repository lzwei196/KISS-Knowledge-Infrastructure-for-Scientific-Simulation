# pyGIMLi foundation test case: 2D ERT modelling and inversion

## What it is
pyGIMLi's own documentation example "2D ERT modelling and inversion"
(`doc/examples/3_ert/plot_01_ert_2d_mod_inv.py`). The script:

1. builds a 2D earth: three layers (100, 75, 50 Ohm m) with two buried bodies
   (an ellipse of 150 Ohm m and a polygon of 25 Ohm m),
2. simulates a dipole-dipole survey on 21 electrodes (-15 to 15 m), adding fixed noise
   (1% + 1 uV, `seed=1337`), giving 171 readings and the file `simple.dat`,
3. inverts the data on an automatic mesh (lam=20) and on a regular grid (lam=20),
4. checks its own results with two upstream asserts: chi^2 about 0.7 and about 1.4.

The data are synthetic, but they are made by the official script itself with a fixed
seed, so this is the model's own official test, not local data.

## Source
- Repo: https://github.com/gimli-org/gimli
- File: `doc/examples/3_ert/plot_01_ert_2d_mod_inv.py` at tag `v1.5.5.post1`
  (commit d0ed6ed4), the same release as the installed engine. Copied unchanged into
  `inputs/` (sha256 in `manifest.json`). The newer git HEAD (e792d84b) differs only by
  one spelling fix in a comment.
- Licence: Apache-2.0 (pyGIMLi).

## Engine
- pygimli 1.5.5.post1 + pgcore 1.5.5 (pip wheels) in
  `KISSPATH_INTERNAL_NOT_SHIPPED/auto_dissect/_work/pyGIMLi/venv/bin/python`
  (Linux server, where the values were recorded; that venv also has scipy).
- Not importable from the server `python_env`.
- Windows: the Python 3.11 venv that `kiss/locks/pyGIMLi/windows-x86_64.yaml` fills with
  pygimli 1.5.5.post1 + pgcore 1.5.5.post1 (pip wheels), **plus scipy** (1.17.1 was proven
  with the lock's pins on 2026-12-04). The official example needs scipy; see
  "Windows lock build" below. Hand that interpreter to the case as `PYGIMLI_PYTHON`,
  `PYGIMLI_BIN` or `--pygimli-python`.
- The case needs a Python that imports **pygimli and scipy**; anything less is exit 3.

## How to run
```
OMP_NUM_THREADS=4 python run_reference.py [--pygimli-python /path/to/python]
```
Python lookup: `--pygimli-python` -> `$PYGIMLI_PYTHON` -> `$PYGIMLI_BIN` -> the Python
running the script (if it can import pygimli) -> `python3` on PATH -> the server venv above.
Exit 0 = PASS, 2 = checks failed, 3 = no Python with pygimli, or the pygimli Python lacks
scipy (both print `MISSING DEPENDENCY: ... NOT run.`). Takes about 4 seconds (Linux) to
15 seconds (Windows) and < 300 MB RAM.

The engine Python runs with `MPLBACKEND=Agg` and `PYTHONUTF8=1`: pygimli prints `chi²`
while inverting, which aborts the run with `UnicodeEncodeError` under a non-UTF-8 console
code page (GBK on Windows). Neither setting touches any number.

What `run_reference.py` does, in a fresh temp dir that is deleted at the end:
1. copies the official script and runs it with a small driver (`runpy`) under the
   non-GUI matplotlib backend `Agg` (set by env var; the script text is not changed),
   then reads the final objects (data, meshes, models, chi^2). The driver wraps
   `np.testing.assert_approx_equal` so it records the value each upstream assert saw
   (the first inversion's chi^2 is only visible there, `mgr.inv` is overwritten by the
   second inversion) and then runs the original assert unchanged;
2. inverts the script's `simple.dat` again through the KI tool `tools/run_pygimli.py`
   (`--lam 20 --max-iter 20`, the same call as the script's first inversion) and reads
   the result with the KI tool `tools/parse_gimli_output.py`;
3. compares with `expected.json`: `numeric_checks` (recorded anchors with tolerances),
   `official_checks` (the two upstream assert values, upstream tolerance) and
   `physics_checks` (case-owned ranges, see below).

## Expected results
- Official checks (values asserted inside the upstream script, upstream tolerance
  |chi^2 - value| < 0.1): first inversion chi^2 = 0.7 (we get 0.7038), regular-grid
  inversion chi^2 = 1.4 (we get 1.4163). The script also runs these asserts itself.
- Own-run checks (21 values): data count 171, 21 electrodes, mesh 3544 cells, simulated
  apparent resistivity 42.79-104.20 Ohm m, inverted model ranges, grid inversion chi^2
  1.4163 and RMS 1.196%, KI-tool inversion chi^2 0.70379 in 3 iterations on 287 cells,
  model 22.96-146.74 Ohm m (mean 80.46).
- Repeat runs: 12 clean runs of the script and 4 of the KI tool on Linux, 6 + 6 on the
  Windows lock build. Exactly the same every time and on both platforms: the simulated
  data (`simple.dat` byte-identical), the meshes, every count. Not bit-repeatable: the
  automatic-mesh inversion, whether run by the script (first inversion) or by the KI tool
  (the same call): chi^2 0.7038-0.7082 (Linux), 0.7047-0.7210 (Windows); min
  22.959-22.966, max 146.68-146.74 Ohm m. On Windows the regular-grid inversion is not
  bit-repeatable either: 4 of 6 runs took 6 iterations (chi^2 1.4161-1.4163, grid
  18.90-174.8 Ohm m) and 2 stopped after 5 (chi^2 1.4306, grid 18.89-174.1 Ohm m); on
  Linux all 12 runs gave 1.41626. The inversion anchors therefore carry tolerances that
  cover the observed spread (chi^2 0.02, resistivities 0.05-1.0 Ohm m); every run stays
  well inside the upstream asserts and the physics bands.
- Physics checks (case-owned, platform-independent ranges):
  - `inv_auto_chi2` in [0.5, 1.5]: chi^2 of the first inversion as the upstream assert
    saw it. The data carry 1% + 1 uV noise and the inversion weights by that error, so
    chi^2 = 1 means the data are fitted to the noise level; pyGIMLi stops at chi^2 <= 1
    (`stopAtChi1`), so a converged run ends a little below 1. Below 0.5 the KI tool
    itself warns of overfitting; above 1.5 the data are not fitted to their error (an
    unconverged run starts near 680). Linux 0.70 and Windows 0.71 are both inside.
  - `anomaly_high_mean` in [95, 150]: mean inverted resistivity of the first-inversion
    cells inside the 150 Ohm m ellipse (10 cells; got 110). `anomaly_low_mean` in
    [20, 50]: mean inside the 25 Ohm m polygon (8 cells; got 32). `layer1_mean` in
    [85, 115]: mean of the top layer, true 100 Ohm m (95 cells; got 98). Both bodies sit
    in the 75 Ohm m layer, so these prove the inverted model recovers the synthetic
    anomalies and the layering, not only a chi^2.
  - `ki_vs_script_chi2_diff` <= 0.02 and `ki_vs_script_ncells_diff` = 0: the KI tool
    reproduces the script's own first inversion (same mesh, same fit within the
    run-to-run spread).
  - `n_upstream_asserts` = 2: both upstream asserts ran (and passed, or the script would
    have aborted).

## Windows lock build (2026-12-04)
The Desktop acceptance of 2026-11-28 ran this case against the lock environment and the
official script failed its own first assert with chi^2 = 0.9624 instead of 0.7. The cause
is not the inversion: the lock's pinned requirements have **no scipy**, and
`mt.createPolygon(..., interpolate='spline')` falls back without it (pygimli prints only
`No module named 'scipy'. You need to install this optional dependency to Spline
interpolation`) to a degenerate one-node polygon whose region marker lands at (0, 0) on
the surface. The whole top layer then takes the polygon's 25 Ohm m, region marker 1
(100 Ohm m) vanishes from the mesh (3249 cells instead of 3544), the simulated data are
29.9-67.5 Ohm m instead of 42.8-104.2, and the inversion of those wrong data ends at
chi^2 0.96. With scipy added to the same venv every anchor is reproduced on Windows:
mesh 3544 cells, rhoa 42.7925-104.199, 287 inversion cells, grid inversion chi^2 1.41628,
RMS 1.19623 %, 18.9019-174.799 Ohm m (or 1.4306 / 1.2015 % / 18.888-174.12 when the
solver stops after 5 iterations), KI tool chi^2 0.7048-0.7087 in 3 iterations, model
22.960-146.74 Ohm m (mean 80.43-80.45). `run_reference.py` therefore refuses to run (exit 3,
`MISSING DEPENDENCY`) when the pygimli Python cannot import scipy, so an incomplete
engine shows as "not run", not as a model difference. The lock should pin scipy
(`scipy==1.17.1` resolves against the lock's numpy 2.4.6 on CPython 3.11 win-amd64 and
was proven with `tools/lock_prove.py` on 2026-12-04).

## KI gaps (status 2026-10-06)
- **Fixed in `585e484`:** the preflight checks `pygimli` in the pyGIMLi venv
  (`PYGIMLI_PYTHON` can point at another Python); `python_env` without pygimli is only a
  warning. `e368063` and `001e33a` make the run and parse tools re-launch with that venv.
  Before: the preflight checked only `python_env`, so 3 import checks failed, with no way to
  point at another Python.
- **Still open:** `tools/run_pygimli.py` cannot build a custom geometry or simulate data on a
  layered/anomaly model (its forward mode only does a uniform half-space). So the
  modelling half of the official example runs through the official script, and the KI
  tool is used for the inversion of the script's data file.
- **Still open:** `tools/run_pygimli.py` sets `--max-iter` default 10, while pyGIMLi's own default is 20;
  this case passes `--max-iter 20` to match the official call (it stops after 3 anyway).
- **Still open:** `pygimli.__version__` in this venv depends on the current folder (it asks git in the
  cwd), so it can print a wrong version; `run_reference.py` reads the package metadata
  instead.
