# SimFire — foundation test case: "quick_test_flat_chaparral"

Procedural, offline foundation case: the fire of the KI tool's own quick test,
`tools/run_simfire.py --quick-test` (`generate_quick_test_config()`). `inputs/quick_test_config.yml`
is that config text: flat functional terrain, functional chaparral fuel with seed 42, fuel
moisture 0.03, simple wind 7 mph blowing toward 90 deg (east), a static ignition at pixel
(25, 25), a 50 x 50 grid of 50 ft pixels, 30 simulated minutes, headless. Nothing is downloaded
(no LandFire, no operational terrain). The run takes well under a second after import.

| | |
|---|---|
| Engine | simfire 2.0.1 (git 5d76a16), package KI: the workspace interpreter imports `simfire` |
| Source | config from the KI tool `tools/run_simfire.py`; engine upstream https://github.com/mitrefireline/simfire |
| Licence | Apache-2.0 (simfire); the inputs are synthetic |
| KI | `SimFire` |

## Run
```
python run_reference.py    # the interpreter must import simfire; 0=PASS 2=FAIL 3=package missing
```
`--simfire-bin` is accepted and ignored: the interpreter running the script is the engine.
The script finds the KI tool at `../../tools/run_simfire.py` relative to itself, i.e. the
layout `ki/tools` + `ki/test_cases/quick_test_flat_chaparral` (the Desktop's copy) or
`models/SimFire/tools` + `models/SimFire/test_cases/...` in the library.

It makes a fresh temp dir, writes the config there with the `{sf_home}` token replaced by a
folder inside that temp dir (what `run_simfire.py --quick-test` does at run time; forward
slashes, because a Windows path in a double-quoted YAML scalar is an escape error), runs
`run_simfire.py --config quick_test_config.yml --runtime 30m --headless --output-dir ...` with
the same interpreter, stdin closed and `SDL_VIDEODRIVER=dummy`, then reads the tool's
`simulation_stats.json` and `fire_map_final.npy`, checks `expected.json` and deletes the temp dir.

## PASS criteria (recorded 2026-12-04 with the Windows x86_64 lock build; the Linux server has not run this case yet)
- grid 50 x 50 = 2500 pixels of 50 ft; the saved fire map agrees with the tool's counts
- 792 burned, 105 burning, 1603 unburned pixels (bands of 5 / 5 / 8 pixels);
  burned fraction 0.3588, 51.48 acres = 20.83 ha
- fire extent rows 0..49, columns 21..49 (it reaches the north, south and east edges; the
  wind pushes it east from the ignition column 25), centroid row 24.94 / column 38.25

Two clean runs were bit-identical (same fire map sha256
`a9bc361b...224c47dc3`), and the tool's own `--quick-test` gives the same map. The case still
uses small bands rather than exact equality: the spread rate goes through numpy's
CPU-dispatched math, so another machine could move a last bit and tip one pixel without the
fire being different. The fire map sha256 is compared and reported; a mismatch on its own is
printed as a note, and the numeric bands decide PASS/FAIL. A missing package is reported
(exit 3), never faked.
