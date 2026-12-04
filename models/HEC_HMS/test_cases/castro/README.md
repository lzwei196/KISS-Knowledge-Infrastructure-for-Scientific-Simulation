# HEC_HMS - foundation test case: "castro"

Authentic foundation case: the official HEC-HMS sample project **castro** (Castro Valley urban
study, storm of 16 January 1973), run **Current** (basin "Castro 1": subbasins 1-4, reaches 1-2,
junction Outlet with an observed-flow gage; Thiessen-weighted 10-min gage precipitation from
`castro.dss`; control Jan73, 03:00-12:55 at 5 min). `inputs/castro/` are the unmodified project
files from `HEC-HMS-4.14/samples.zip` (castro.hms/.run/.gage/.pdata/.dsc, castro.dss, the two
.basin files, GageWts.met, Jan73.control); the sample's previously computed outputs
(Current.*/Future.*, results/) and its map shapefiles are left out, so everything checked is
written by this compute.

| | |
|---|---|
| Engine | HEC-HMS 4.14 (USACE HEC), the package's bundled `jre/bin/java.exe` running `hms.jar` headlessly with a Jython script |
| Source | `HEC-HMS_414_Portable.zip` (github.com/HydrologicEngineeringCenter/hec-downloads release 1.0.47), member `HEC-HMS-4.14/samples.zip`, folder `samples/castro/` |
| Licence | US Army Corps of Engineers software and sample data, US Government work (public domain) |
| KI | `HEC_HMS` |

## Run
```
python run_reference.py    # finds the engine (or $HEC_HMS_BIN = .../HEC-HMS-4.14/jre/bin/java.exe, --hec-hms-bin); 0=PASS 2=FAIL 3=missing
# equivalently: run_hms_headless.cmd -script compute.py   with a Jython script doing
#   Project.open('castro/castro.hms').computeRun('Current') and reading //Outlet/FLOW//5Minute/RUN:Current/ from Current.dss
```
The runner rebuilds the JVM command of the package's `HEC-HMS.cmd` (class path `hms.jar;lib/*`,
`java.library.path` bin;bin/gdal;bin/hdf, PROJ_LIB/GDAL_DATA, headless) from the java.exe path, so
no launcher script is needed. PASS = `computeRun` returned, `Current.log` has
`Finished computing simulation run "Current"` and no `ERROR n:` line, `results/RUN_Current.results`
exists, and the Outlet FLOW series has 120 five-minute values peaking at 540.27 cfs (15.30 m3/s) at
06:55 with the recorded total. Values recorded 2026-12-03 with the Windows x86_64 lock (the Linux
server has not run this case yet; about 8 s); deterministic. Missing engine reported, never faked.
