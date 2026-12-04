# MARRMoT — foundation test case: "collie1_example"

Authentic foundation case: **model m_01 (Collie River 1, one store, one parameter)** of the Modular
Assessment of Rainfall-Runoff Models Toolbox run over the toolbox's own **example catchment data**
(`User manual/Examples/MARRMoT_example_data.mat`: 4 years = 1461 days of daily precipitation,
temperature, potential ET and observed streamflow), exactly as `workflow_example_1.m` does
(Smax = 1000 mm, S0 = 500 mm, default solver settings). The engine is GNU Octave running the
MARRMoT MATLAB/Octave source from the lock prefix. `inputs/` are the unmodified `.mat` file and
`driver.m`, a short script written for this case that mirrors workflow_example_1.m and prints the anchors.

| | |
|---|---|
| Engine | GNU Octave 11.3.0 (`octave-cli`) + MARRMoT, wknoben/MARRMoT commit a95b925669385e6c747637dec45c848601177ea4 |
| Source | https://github.com/wknoben/MARRMoT (`User manual/Examples/MARRMoT_example_data.mat`) |
| Licence | GPL-3 (MARRMoT; Octave is GPL-3 too) |
| KI | `MARRMoT` |

## Run
```
python run_reference.py    # finds octave-cli (or $MARRMOT_BIN, --marrmot-bin) and the MARRMoT tree ($MARRMOT_SRC, --marrmot-src,
                           # or source/repo/MARRMoT under the lock prefix); 0=PASS 2=checks failed 3=Octave or source missing
# equivalently, with MARRMOT_SRC pointing at the toolbox folder:  octave-cli --no-gui --norc --quiet driver.m
```
PASS = Octave exits 0 and prints 1461 steps, total streamflow 3152.98 mm, peak 87.67 mm/d, total
actual evaporation 3551.66 mm, KGE 0.5287 against the observed series, water-balance error ~0 mm.
Run time a few seconds (Octave start-up dominates). Octave's "Invalid UTF-8 byte sequences" warning
while loading the .mat file is harmless.

Values recorded on 2026-12-03 with the Windows x86_64 lock build (`kiss/locks/MARRMoT/windows-x86_64.yaml`);
the Linux server has not run this case yet. Missing Octave or source is reported (exit 3), never faked.
