# wflow — foundation test case: "sbm_gwf"

Authentic foundation case: Wflow.jl's own **sbm_gwf** test model (`test/sbm_gwf_config.toml`):
the SBM soil column coupled to unconfined groundwater flow with constant-head and drain
boundaries and kinematic-wave routing on a small synthetic catchment, 30 daily steps
(2000-05-31 .. 2000-06-30, cold start). It is the model Wflow.jl's test suite
(`test/run_sbm_gwf.jl`) checks on every CI run. `inputs/` are unmodified upstream files.

| | |
|---|---|
| Engine | Julia 1.10.7 running Wflow.jl 1.1.0-dev (`using Wflow; Wflow.run("sbm_gwf_config.toml")`) |
| Config | `sbm_gwf_config.toml` from the Wflow.jl repository (`Wflow/test/`), taken from the copy installed with the package in the lock's depot |
| Data | Wflow.jl test artifacts, release v1.0.0 of https://github.com/visr/wflow-artifacts : `staticmaps-sbm-groundwater.nc`, `forcing-sbm-groundwater-part1.nc`, `forcing-sbm-groundwater-part2.nc`, `instates-example-sbm-gwf.nc` (sha256 in `manifest.json`) |
| Licence | MIT (Wflow.jl and its test data, Deltares) |
| KI | `wflow` |

## Run
```
python run_reference.py    # finds julia (or $WFLOW_BIN / $JULIA_BIN, --wflow-bin); 0=PASS 2=checks failed 3=julia/Wflow missing
# equivalently, in a dir with sbm_gwf_config.toml + data/input/ + empty data/output/:
#   JULIA_DEPOT_PATH=<prefix>/depot julia --project=<prefix>/env -e 'using Wflow; Wflow.run("sbm_gwf_config.toml")'
```
The runner derives the Julia project (`<prefix>/env`) and depot (`<prefix>/depot`) from the julia
executable's location (the Windows lock layout); `WFLOW_JULIA_PROJECT` / `JULIA_PROJECT` /
`JULIA_DEPOT_PATH` override it (server layout: the KI's `julia/` project).

PASS = `data/output/output_example-sbm-gwf.csv` with 30 daily rows, first-day Q_av ~ 0.016197 m3/s
and head ~ 1.6466 m (the same values Wflow.jl's own test asserts), last-day Q_av ~ 0.0026456 m3/s
and head ~ 1.7479 m, plus the gridded output and output-state NetCDF files (recorded 2026-12-03
with the Windows x86_64 lock build, `kiss/locks/wflow/windows-x86_64.yaml`; the Linux server has
not run this case yet). Wall time ~ 40 s, most of it Julia package loading. Missing engine is
reported (exit 3), never faked.
