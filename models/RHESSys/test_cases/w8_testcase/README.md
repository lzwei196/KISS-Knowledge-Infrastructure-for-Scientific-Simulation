# RHESSys foundation test case: W8 official test case

## What it is
RHESSys's own test case from its git repository (`Testing/` folder, `TestCase.Rmd`).
It is a small forest catchment, Watershed 8 (W8) in the HJ Andrews Experimental
Forest, Oregon, USA. The model runs from 1988-10-01 to 2000-10-01 with plant growth
on (`-g`) and writes daily basin output from 1989-10-01 (4018 days). The RHESSys
team uses this case to check that code changes do not break the model.

## Source
- Repository: https://github.com/RHESSys/RHESSys, commit `f9d1bbf8d161aa55b6a51061dc320188ead44962`
  (2024-03-05). Server copy: `KISSPATH_INTERNAL_NOT_SHIPPED/auto_dissect/_work/RHESSys/source/repo`.
- `inputs/` = the unmodified files from `Testing/` at that commit, taken with `git show HEAD:<path>`
  (the server folder has leftover run outputs, so files were taken from git, not the folder):
  worldfile + header, flow table, 6 parameter (def) files, climate base station + daily rain/tmax/tmin,
  tec file. Total about 2 MB.
- `reference/` = official files used for comparison only, also unmodified from git:
  `base_basin_daily.csv` (official base output), `testing_filter.yml` (the output filter that
  made it), `TestCase.Rmd` (the official test procedure), `rhessystest.py` (RHESSys's own water
  balance test, from `rhessys/test/`).
- Licence: the RHESSys repository has no licence file.

## Engine
`rhessys7.4` built in the server source tree (the binary the KI preflight finds). The makefile says
version 7.4; `rhessys7.4 -version` prints `RHESSys Version: 5.14.3`.
Note: the server source tree has one uncommitted edit, and the binary was built after it
(`rhessys/cycle/canopy_stratum_daily_F.c` line 1160 changed `rnet_evap_night = 0.0` to
`rnet_evap_day = 0.0` when the daytime net radiation is negative). This looks like a local bug fix.
It may change results slightly against an engine built from clean upstream code.

## How to run
```
KISSPATH_PYTHON_ENV/bin/python run_reference.py [--rhessys-bin PATH] [--keep]
```
Binary lookup: `--rhessys-bin` -> `$RHESSYS_BIN` -> `which rhessys7.4` -> server default path.
Expected file: `expected.<os>-<arch>.json` for the running platform when present (Windows x86_64:
`expected.windows-x86_64.json`), else `expected.json` (Linux recording); the run prints which one.
The script copies `inputs/` to a fresh temp dir, runs the official `TestCase.Rmd` command line
through the KI tool `tools/run_rhessys.py`, checks the expected file, and deletes the temp dir.
Exit 0 = PASS, 2 = checks failed, 3 = engine missing. A run takes about 10 seconds.

Official command (from `TestCase.Rmd`):
```
rhessys7.4 -t tecfiles/tec.test -w worldfiles/w8TC.world -whdr worldfiles/w8TC.hdr -r flowtables/w8TC.flow
  -pre out/test -s 0.355794 651.390265 -sv 0.355794 651.390265 -svalt 1.083102 1.193924
  -gw 0.116316 0.916922 -st 1988 10 1 1 -ed 2000 10 1 1 -b -g
```
(The Rmd writes `-svalt 1.083102 1.193924,` with a stray comma; the engine reads both forms the same.
The KI tool run and a direct run of the Rmd line gave byte-identical output files.)

## Expected results (Linux recording, `expected.json`)
Values come from our own clean runs (two runs, byte-identical output). Checks (tolerance 1e-5 relative):
- finished normally: return code 0 and RHESSys's end line `time cost = ... seconds`
- 4018 daily rows in basin and growth output, first day 1989-10-01, last day 2000-09-30
- precipitation total 13165.75 mm, streamflow total 6604.37 mm, peak daily streamflow 86.57 mm,
  evaporation + transpiration total 6588.35 mm
- mean saturation deficit 1348.86 mm, peak snowpack 219.09 mm, mean LAI 9.673
- last-day plant carbon 70.58, soil carbon 36.24, litter carbon 1.094 kgC/m2
- RHESSys's own water balance test (`rhessystest.py`, max 3-day mean |error| < 1e-5):
  2.33e-6, passes.

### Why the official base output is not the pass gate
The official base output `reference/base_basin_daily.csv` was made with the output filter
`testing_filter.yml`. This engine crashes (segfault inside the filter parser,
`add_to_output_filter_variable_list`) when given that filter with `-of`, so the same CSV cannot be
made. Comparing our legacy output with it (same units), the means differ: streamflow +0.40%,
saturation deficit -0.82%, root-zone storage -5.87%, LAI -4.32%, snowpack +0.20%; litter carbon
about -22%. `TestCase.Rmd` gives no pass limit for these. The likely cause is that the base was made
with a different code version and/or the local edit above; this was not checked further (no engine
rebuild). `run_reference.py` prints these differences on every run, for information.

## Windows (lock build): platform recording `expected.windows-x86_64.json`

The Windows lock (`kiss/locks/RHESSys/windows-x86_64.yaml`) builds the same commit `f9d1bbf`
with the engine edit above, using the pinned MSYS2 UCRT64 gcc 16.2 and MSYS2 netCDF.
`run_reference.py` picks the expected file by platform: `expected.<os>-<arch>.json`
(`expected.windows-x86_64.json` here, from `sys.platform` and `platform.machine()`) when it
exists, else `expected.json`, which stays the Linux server recording and is unchanged.

### What differs on Windows and why
Against the Linux recording, 11 of the 15 anchors agree to 1e-5 relative (precipitation, ET,
snowpack, LAI, soil and litter carbon, dates and counts); four do not:

| anchor | Linux (`expected.json`) | Windows | relative |
|---|---|---|---|
| streamflow total, mm | 6604.366734 | 6604.184487 | -2.8e-5 |
| peak daily streamflow, mm | 86.573992 | 89.110940 | +2.9e-2 |
| mean saturation deficit, mm | 1348.855929 | 1349.007979 | +1.1e-4 |
| final plant carbon, kgC/m2 | 70.581598 | 70.580677 | -1.3e-5 |

- The Windows numbers are identical when the C sources are compiled at -O0, -O1 and -O2
  (2026-12-01), so compiler reassociation or contraction is not the cause: x86-64 SSE2 double
  arithmetic is IEEE-exact on both platforms. They are also bit-identical run to run (26 runs of
  the unfixed and fixed engines on 2026-12-04 gave the same sha256 for `test_basin.daily` and
  `test_grow_basin.daily`; `rand()` is not on the W8 path). The remaining platform difference, and
  the most likely cause, is the C math library: `exp`, `log` and `pow` in the Windows UCRT and in
  glibc are each accurate to about 1 ulp but are not bit-identical, and RHESSys calls them in every
  daily soil-moisture, drainage, snowmelt and photosynthesis step for 12 simulated years. (Not
  proven by swapping libraries; the Linux engine could not be rebuilt here.)
- The ulp-level differences accumulate in the slow states (saturation deficit +0.15 mm on 1349 mm,
  plant carbon -0.9 gC/m2 on 70.6 kgC/m2) and are amplified once by a threshold: the peak day is the
  1996-02-07 rain-on-snow flood (64 + 50 mm of rain, the snowpack falls from 159 to 57 to 6 mm in
  three days). How much of the pack melts on that day decides the peak, so the day gets +2.54 mm on
  Windows while the 11-year total changes by only -0.18 mm: water moves between neighbouring days, it
  is not created. The official base output (`reference/base_basin_daily.csv`) gives 88.20 mm for
  that day; the Linux recording's maximum is 86.57 mm.
- RHESSys's own WaterBalanceTest (max 3-day mean |error| < 1e-5 mm) passes on both platforms
  (Windows 2.0e-6, Linux 2.3e-6): both engines close the water balance, they are two self-consistent
  trajectories of the same model. The platform file therefore keeps the same 1e-5 relative
  tolerances as `expected.json` (nothing was widened) and records the Linux value beside each check
  (`linux_expected`, `windows_minus_linux_rel`) so the drift stays visible.

### Engine fix carried by the Windows lock (2026-12-04)
The unfixed Windows engine exited with `STATUS_HEAP_CORRUPTION` (0xC0000374) in 5 of 12 runs, at
teardown after the complete simulation or, rarely, right after `Beginning Simulation`; the output
files of the crashed runs were byte-identical to the others. Cause (an upstream bug in the pinned
commit `f9d1bbf`; upstream fixed the same three lines on develop in `de5694e`, 2026-11-20):
`rhessys/util/params.c`, `getStrParam` and `getStrWorldfile` allocate `malloc(strlen(value))` for the
returned string and `sscanf(value, "%s", outStr)` also stores the terminator, a one-byte heap overrun on
every string parameter read. glibc's chunk slack hides it on Linux; the Windows heap detects it when the
byte lands in the next block's header. Diagnosed with gdb's debug heap ("Heap block ... modified at ...
past requested size of 3") and a canary allocator (5 one-byte tail overruns per run, all from these two
functions, none elsewhere in 27.4 million allocations). The lock's build step 3 now applies
`malloc(sizeof(char) * (sLen + 1))` (3 places, the same edit as upstream `de5694e`); the fixed engine
exited 0 in 12 of 12 runs with output byte-identical to the unfixed engine's. The Linux server engine
was built from the unfixed source; the fix changes allocation sizes only and left the Windows output
unchanged, so the Linux recording stays valid.

### Recording
`expected.windows-x86_64.json` was recorded on 2026-12-04 from two `run_reference.py` runs of the fixed
lock engine from a copy of the case outside the library (identical anchors at full double precision;
12 direct runs of the same engine gave byte-identical output files). `manifest.json` lists both expected
files with sha256 and size of their repository (LF) bytes, like `inputs/` and `reference/`.

## KI gaps (status 2026-10-06)

No KI tool fix for RHESSys has landed in this checkout since the case was made (last RHESSys commit `ed82315`), so every item below is still open.

- **Still open:** `tools/run_rhessys.py` puts `-of <filter>` right after `-r <flowtable>`. RHESSys reads the next
  word after the flow table as an optional surface flow table unless it is a known option, and
  `-of` is not in RHESSys's known-option list, so the engine stops with
  `option #22 is invalid`. Also `-of` cannot be used together with `-b` (RHESSys: "Both legacy
  and output filter output were specified"). So the KI tool cannot run filter output with a flow
  table. This case uses legacy output, which the tool runs fine.
- **Still open:** `tools/parse_output.py` legacy mode uses a fixed column list that does not match the header of
  this engine's `basin.daily` (the file has its own header row). It was not used; output is read
  directly by header names.
- **Still open:** The engine's output filter crashes on the official `testing_filter.yml` (see above).
