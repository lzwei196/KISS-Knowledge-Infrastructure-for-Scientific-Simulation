# AquaCrop — foundation test case: "tunis_wheat"

Authentic foundation case: one wheat season on the **Tunis climate file that ships inside the
aquacrop package** (`aquacrop/data/tunis_climate.txt`, daily Tmin/Tmax/P/ET0 1979-2002, the
file AquaCrop-OSPy's own quick-start uses). `inputs/tunis_climate.txt` is the unmodified
copy (sha256 `5da8ee18...701ccd`, identical to the file in the aquacrop 3.0.12 wheel the lock pins).

Wheat planted 1979-10-01 on a SandyLoam profile at field capacity, soil-moisture-threshold
irrigation (70 % TAW in all stages), simulated 1979-10-01 .. 1980-05-31 (244 days, about 1 s).

| | |
|---|---|
| Engine | aquacrop 3.0.12 (AquaCrop-OSPy), package KI: the workspace interpreter imports `aquacrop` |
| Source | aquacrop 3.0.12 wheel, `aquacrop/data/tunis_climate.txt`; upstream https://github.com/aquacropos/aquacrop |
| Licence | MIT (aquacrop, including its bundled data) |
| KI | `AquaCrop` |

## Run
```
python run_reference.py    # the interpreter must import aquacrop; 0=PASS 2=FAIL 3=package missing
```
The script copies `inputs/` to a fresh temp dir, reads the weather with
`aquacrop.utils.prepare_weather`, builds `AquaCropModel(... Soil('SandyLoam'), Crop('Wheat',
planting_date='10/01'), InitialWaterContent(['FC']), IrrigationManagement(1, SMT=[70]*4))`,
runs it to termination and reads `get_simulation_results()`, `get_crop_growth()` and
`get_water_flux()`. The temp dir is deleted afterwards. No network, no downloads.

## PASS criteria (recorded 2026-12-03 with the Windows x86_64 lock build; the Linux server has not run this case yet)
- 8552 weather rows read, 244 simulated days, harvest on 1980-04-15 (season step 196)
- dry yield 8.940 t/ha, fresh yield 9.933 t/ha, yield potential 8.945 t/ha (0.1 % band)
- seasonal irrigation 30.95 mm on 2 days, peak biomass 1862.5, peak canopy cover 0.936,
  season transpiration 229.3 mm
Two clean runs gave identical values. A missing package is reported (exit 3), never faked.
