# APSIM - foundation test case: "wheat"

Authentic foundation case: the official APSIM Next Generation example **Examples/Wheat.apsimx**
(continuous wheat at Dalby, Queensland, 1900-2000: daily Clock, SoilWater and Nutrient, a
sow-on-rainfall manager, harvest on maturity, a Report written on `[Wheat].Harvesting`) with its
weather file **Examples/WeatherFiles/AU_Dalby.met**. `inputs/` are the unmodified repository files.

The example names its weather file as `%root%/Examples/WeatherFiles/Dalby.met`, a path inside an
APSIM installation tree (the lock installs only the build output, and this commit ships the file as
`AU_Dalby.met`). The runner therefore copies both files into the work dir and sets the Weather
model's `FileName` to `AU_Dalby.met` in the work copy of Wheat.apsimx; nothing else is changed.

| | |
|---|---|
| Engine | APSIM Next Generation (ApsimX commit 9b1e6c5e, .NET 8 build), binary `apsim` (`apsim run file.apsimx`; needs `DOTNET_ROOT`, which the runner derives from the lock's `.toolchain/dotnet`) |
| Source | github.com/APSIMInitiative/ApsimX commit 9b1e6c5eac8de2326c8d0ff7e79d7e2319e39454, `Examples/Wheat.apsimx`, `Examples/WeatherFiles/AU_Dalby.met` |
| Licence | APSIM General Use Licence Agreement (LICENSE.md of the public ApsimX repository, of which the examples are part) |
| KI | `APSIM` |

## Run
```
python run_reference.py    # finds apsim (or $APSIM_BIN, --apsim-bin); 0=PASS 2=FAIL 3=binary missing
# equivalently, in a dir with Wheat.apsimx (Weather FileName = AU_Dalby.met) and AU_Dalby.met:
#   DOTNET_ROOT=<.toolchain/dotnet> apsim run --single-threaded Wheat.apsimx     -> Wheat.db
```
PASS = exit code 0, `Wheat.db` with a `Report` table of 77 harvests (first 1900-11-13, last
2000-11-18), mean yield 3886 kg/ha, best 6472 kg/ha, worst 161 kg/ha, and the recorded first/last
yields, biomass and grain protein (stdlib sqlite3 reads the database). Values recorded 2026-12-03
with the Windows x86_64 lock build (the Linux server has not run this case yet; about 5 s);
deterministic (two runs identical). Missing binary reported, never faked.
