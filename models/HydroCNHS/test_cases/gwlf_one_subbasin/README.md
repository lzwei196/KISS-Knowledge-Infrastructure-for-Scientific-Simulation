# HydroCNHS — foundation test case: "gwlf_one_subbasin"

Synthetic foundation case (the hydrocnhs 1.2.0 wheel ships code only, no example data).
The smallest documented HydroCNHS set-up: one subbasin `Sub1` (5000 ha, 45° N) with the
GWLF rainfall-runoff model and Lohmann routing at the gauged outlet (FlowLength 0, so
only the within-subbasin gamma unit hydrograph acts). `inputs/model.yaml` was written with
`hydrocnhs.ModelBuilder` (set_water_system, set_rainfall_runoff GWLF, set_routing_outlet)
and the parameters filled by hand (CN2 75, IS 0.05, Res 0.05, Sep 0.02, Alpha 0.9,
Beta 0.1, Ur 10 cm, Df 0.3, Kc 1.0; GShape 2, GScale 1); `Path.WD` is `.`.
`inputs/forcing.csv` holds 730 days (2001-01-01 to 2002-12-31) of synthetic daily mean
temperature [°C] and precipitation [cm] from a seeded generator (sinusoidal seasons,
35 % wet days, gamma-distributed depths). PET is computed by the engine (Hamon).

| | |
|---|---|
| Engine | hydrocnhs 1.2.0, a Python package: the engine is the interpreter that runs the script |
| Source | `inputs/model.yaml`, `inputs/forcing.csv` written for this case (synthetic, public domain); model format: https://hydrocnhs.readthedocs.io |
| Licence | inputs public domain; HydroCNHS BSD-3-Clause |
| KI | `HydroCNHS` |

## Run
```
python run_reference.py        # the python must carry hydrocnhs; 0=PASS 2=FAIL 3=hydrocnhs missing
```
The script copies `inputs/` to a fresh temp dir, builds `hydrocnhs.Model("model.yaml")`
there, runs it with the forcing dictionaries, saves the returned streamflow to
`streamflow_Sub1_cms.csv`, compares the anchors with `expected.json`, and deletes the temp
dir. `--hydrocnhs-bin` / `HYDROCNHS_BIN` are accepted for the harness but only reported:
a package KI is run by its own interpreter. The engine prints a tqdm progress bar to stderr.

## PASS criteria (recorded 2026-12-03 with the Windows x86_64 lock build; the Linux server has not run this case yet)
730 daily streamflow values for `Sub1`, all positive; sum 379.03 m³/s·day (±0.4), mean
0.5192 m³/s (±5e-4), peak 13.521 m³/s (±0.014) on day index 421 (exact), minimum
≥ 0 (6.8e-9, ±1e-6); total precipitation read back from the CSV 178.18 cm (±0.001).
Two clean runs gave identical numbers. Missing package is reported (exit 3), never faked.
