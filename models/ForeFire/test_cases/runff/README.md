# ForeFire - foundation test case: "runff"

Authentic foundation case: ForeFire's official command-line test **tests/runff** (the suite the
upstream CI gates on). `params.ff` sets the Rothermel propagation model and front resolution,
`data.nc` carries the Corsican landscape (fuel map, elevation, wind), `fuels.csv` the fuel table.
`real_case.ff` ignites three fires near Ajaccio, triggers a wind change at t = 1200 s, propagates to
t = 2400 s, prints the fronts and saves the simulation state (`to_reload.ff`, `ForeFire.0.nc`);
`reload_case.ff` reloads that state, propagates 1200 s more and exports the front as
`real_case.kml`. `inputs/` are the unmodified repository files. The runner executes `real_case.ff`
without its first line, `systemExec[bash check_data_nc.bash]` (a git-LFS integrity re-download
step that needs bash and the network; `data.nc` is pinned by sha256 in `manifest.json` instead).

| | |
|---|---|
| Engine | ForeFire v2.5.0 (commit 0c0fa267), binary `forefire` (netCDF/HDF5 DLLs beside it) |
| Source | github.com/forefireAPI/firefront commit 0c0fa267fa0e6c0041c5802d3a92a2c3ceaae27a, `tests/runff/` |
| Licence | GPL-2.0 (ForeFire repository) |
| KI | `ForeFire` |

## Run
```
python run_reference.py    # finds forefire (or $FOREFIRE_BIN, --forefire-bin); 0=PASS 2=FAIL 3=binary missing
# equivalently, in a dir with data.nc, fuels.csv, params.ff and the two scripts:
#   forefire -i real_case.ff ; forefire -i reload_case.ff
```
PASS = both runs exit 0, `ForeFire.0.nc` larger than 60 kB and `to_reload.ff` written (the upstream
run.bash checks), `real_case.kml` with 408 front vertices whose mean position and bounding box match
the recorded values (the upstream `real_case.kml.ref` has the same 408 points to the printed 1e-5
degree). Values recorded 2026-12-03 with the Windows x86_64 lock build (the Linux server has not run
this case yet); deterministic (two runs identical). Missing binary reported, never faked.
