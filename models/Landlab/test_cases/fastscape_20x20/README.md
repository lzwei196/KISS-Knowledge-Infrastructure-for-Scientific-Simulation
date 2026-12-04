# Landlab — foundation test case: "fastscape_20x20"

Synthetic foundation case built from Landlab's standard landscape-evolution recipe
(the tutorials' FlowAccumulator + FastscapeEroder loop), small enough to run in about two
seconds. A `RasterModelGrid((20, 20), xy_spacing=100.0)` starts from the 400 elevations in
`inputs/initial_topography.txt` (uniform 0-10 m noise from `numpy.random.default_rng(12345)`
plus a 0.001·x tilt, stored so the case does not depend on the RNG stream). The perimeter
is closed except the middle node of the bottom edge (fixed value), so the whole 324-node
core must drain to that outlet. Each of the 50 steps of 1000 yr adds 1 mm/yr of uplift to
the core, routes flow with the D8 `FlowAccumulator` (`DepressionFinderAndRouter`), and
erodes with `FastscapeEroder(K_sp=1e-4, m_sp=0.5, n_sp=1.0)` (`inputs/params.json`).
The final surface is written by Landlab's own `landlab.io.esri_ascii.dump` and read back.

| | |
|---|---|
| Engine | landlab 2.10.1, a Python package: the engine is the interpreter that runs the script |
| Source | `inputs/initial_topography.txt`, `inputs/params.json` written for this case (synthetic, public domain); component docs: https://landlab.csdms.io |
| Licence | inputs public domain; Landlab MIT |
| KI | `Landlab` |

## Run
```
python run_reference.py        # the python must carry landlab; 0=PASS 2=FAIL 3=landlab missing
```
The script copies `inputs/` to a fresh temp dir, builds and runs the model there, writes
`final_topography.asc`, reads it back for the elevation anchors, takes drainage area and
flow receivers from the grid fields, compares with `expected.json`, and deletes the temp
dir. `--landlab-bin` / `LANDLAB_BIN` are accepted for the harness but only reported: a
package KI is run by its own interpreter. Landlab 2.10.1 prints a harmless numpy
`UserWarning` from `graph/sort/sort.py` on import.

## PASS criteria (recorded 2026-12-03 with the Windows x86_64 lock build; the Linux server has not run this case yet)
ESRI grid 20 x 20; 324 core nodes, all routed (no unresolved pits); drainage area at the
outlet 3 240 000 m² = all core cells (±1 m²), equal to the grid maximum; core elevation
after 50 steps: max 49.326 m (±0.05), mean 29.706 m (±0.03), min 4.334 m (±0.005); mean
erosion 26.104 m (±0.03). Two clean runs gave identical numbers. Missing package is
reported (exit 3), never faked.
