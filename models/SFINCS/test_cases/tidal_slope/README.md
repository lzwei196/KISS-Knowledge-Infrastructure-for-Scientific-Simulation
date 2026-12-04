# SFINCS — foundation test case: "tidal_slope"

**Synthetic** foundation case (documented as such): SFINCS ships no small, redistributable sample
domain, so this case is a tiny idealised one built from the engine's documented ASCII input format.

* Grid: 20 x 20 cells, dx = dy = 100 m, x0 = y0 = 0, no rotation, EPSG 32631 (`sfincs.inp`).
* Bed (`sfincs.dep`, ASCII, nmax rows of mmax values): rises linearly from -5 m along the southern
  row (n = 1) to +3 m along the northern row (n = 20), i.e. zb = -5 + 8 (n-1)/19 m.
* Mask (`sfincs.msk`): all cells active (1); the southern row is a water-level boundary (2).
* Boundary (`sfincs.bnd`, three points along the southern edge; `sfincs.bzs`, 10-min values for
  6 h): the same tide at all points, zs = 0.5 + 1.5 sin(2 pi t / 12.42 h), rising from 0.5 m to the
  2.0 m high tide at t = 3.1 h and falling back to 0.66 m at t = 6 h.
* Initial level 0.5 m, Manning 0.03, alpha 0.5, dtmax 60 s, huthresh 0.05 m (engine defaults otherwise).
* Observation points (`sfincs.obs`): "south" (x 1050, y 250) and "middle" (x 1050, y 1050).
* `outputformat = bin`: `zsmax.dat` (float32, one value per active cell, -999 where never wet),
  `zs.dat` (float64, 13 map records every 1800 s), `zst.txt` (ASCII, levels at the observation points
  every 600 s). The binary files are plain Fortran unformatted records, so the runner needs only numpy.

What the anchors prove: the tide floods the slope exactly up to the 2.0 m contour (340 of 400 cells
wet, zsmax 2.002 m, flat high-tide surface), the observation points track the boundary tide with a
few minutes of lag (peaks 1.9996 / 2.0000 m), and the domain drains back to 0.658 m at t = 6 h.

| | |
|---|---|
| Engine | SFINCS v2.3.2 "mt. Faber+", Deltares/SFINCS commit fbdd23d618075833a67e9e40baf83872b74b3f7b, binary `sfincs` (GPL-3) |
| Source | inputs written for this case (no upstream sample) |
| KI | `SFINCS` |

## Run
```
python run_reference.py    # finds sfincs (or $SFINCS_BIN, --sfincs-bin); 0=PASS 2=checks failed 3=binary missing
# equivalently, in a dir with the six input files:  sfincs
```
PASS = "Simulation finished" on stdout, `zsmax.dat` with 400 values, maximum 2.002 m, 340 wet cells,
`zs.dat` with 13 records and a final wet-area level of 0.658 m, `zst.txt` with 37 rows and peaks of
1.9996 / 2.0000 m. Engine run time about 1 s (multithreaded; results stable to the 1e-3 m tolerances).

Values recorded on 2026-12-03 with the Windows x86_64 lock build (`kiss/locks/SFINCS/windows-x86_64.yaml`);
the Linux server has not run this case yet. Missing binary is reported (exit 3), never faked.
