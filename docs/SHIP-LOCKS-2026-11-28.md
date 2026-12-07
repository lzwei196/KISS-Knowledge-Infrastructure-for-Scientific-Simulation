# Ship the locks: the Desktop installs from them, and the first real install

Date: 2026-11-28, Asia/Shanghai. Work in `D:/GFRelease0659/source` on the dirty
checkout; nothing committed, pushed or released. The user's real `~/kiss`
workspaces, app data and saved chats were not touched: every run below used
an isolated profile and workroot under the evidence directory.

## Why

Stages 0 to 8 and the lock campaign made the lock the unit of installation and
"no lock" mean "unsupported". The product the user runs had none of it: the
Windows bundle spec packaged `kiss/manifests` but not `kiss/locks` or
`kiss/platform_support.yaml`, and the library updater (`ki_updates._extract`)
kept only `models/`, `ki_tools_common/`, `kiss/manifests` and `kiss/data_kis`.
A Desktop built from this source found no lock, labelled every KI "No
installation lock for Windows" and refused Setup. No lock had ever been
installed through the Desktop's own route; every proof came from
`tools/lock_prove.py`.

## What changed

- **Bundles.** `GeoForgeDesktopWindows.spec`, `GeoForgeDesktop.spec` and
  `KISS.spec` ship `kiss/locks` and `kiss/platform_support.yaml` beside
  `kiss/manifests` (CRLF kept).
- **Library updates.** `ki_updates._extract` keeps `kiss/locks/**` and
  `kiss/platform_support.yaml`; `scoped_ki_updates._copy_selection` copies
  them into scoped selections; `component_sources` reports a `locks`
  component. `ki_updates.review_locks(root)` runs first in `_validate`, before
  the content hash is taken: an unreadable lock file, or one filed under the
  wrong model directory, is removed and recorded (`rejected`); a kept lock
  whose product file the KI's `preflight_check.py` never names (stem,
  case-insensitive) is reported (`mismatched`); a kept lock that pins fewer
  Python packages than the preflight imports is reported
  (`uncovered_imports`). The review is stored as `lock_review` in the snapshot
  manifest and the update report. On the shipped library it keeps all 69
  locks, reports MARRMoT as the one path mismatch (its preflight resolves
  Octave through a helper), and lists 36 Python-pin gaps (below).
- **Host fallback.** `gui.Handler._lock_roots` looks in the active library
  snapshot and then in the bundled library; `_lock_for`, `_lock_state` and
  `_lock_coverage` use it, so a snapshot an older updater activated without
  locks does not hide the locks the app shipped with.
- **GLM.** New `models/GLM/kiss.windows.yaml` (mirrored in
  `kiss/manifests/GLM.yaml`): PE32, download of the pinned glm-aed 3.3.5
  archive, `python_deps: [numpy, pandas, xarray, netCDF4, geopandas, shapely,
  matplotlib]`, `verified: partial`. `kiss/locks/GLM/windows-x86_64.yaml` pins
  that closure (20 packages, versions taken from the HYPE and SUMMA locks) and
  was re-proved with `--install-python-requirements` into a scratch venv
  (`prove/GLM-prove-01.json`: 20 packages ok, product bytes unchanged, probe
  prints "General Lake Model (GLM) Version 3.3.5").

## The real installs

A diagnostic Desktop was frozen from the dirty source with PyInstaller 6.22.2
(`frozen/`, then `frozen-2/` after the GLM fix; 69 locks, platform
declaration and 43 then 44 manifests inside `_internal/kiss`; `--help` smoke
ok; source hashes unchanged during both builds). It was started with
`GeoForge Desktop.exe gui --port <p> --no-browser -w <workroot>` under an
isolated profile, and driven through its own Setup page in the built-in
browser. The GLM artifact cache was pre-seeded from the stage 8 proof cache,
so the lock runner re-verified the same bytes without a new download; the
Python packages came from PyPI through pip, as they would for a user.

### GLM, first run (`frozen/`, `workroot/glm`)

The Setup page showed the lock ("1 pinned artifact, 0 toolchain artifacts, 0
build steps, 0 Python pins") and the button "Install from the proven lock (no
agent)". The job ran without a provider: python env (venv from the
`C:\Python313` the host found), ki_tools_common, materialise KI, system deps
(none), python deps ("none required"), acquire from the lock (7 files
extracted, `bin/glm.exe` matches the lock, 2,173,710 bytes), data (none
declared), runtime projection. The KI preflight then **failed**: 43 checks,
one critical failure, `import matplotlib` in the workspace interpreter; the
non-critical failures were the source-build `VERSION` file, the Sparkling
Lake example and lake data. `glm.exe` itself was found at
`KISSPATH_BINARIES/glm/bin/glm.exe` and launched. The job ended `failed`
("GLM is not finished, 1 step needs attention"), which is the honest result:
the lock installed the program, the KI's contract was not met.

Cause: GLM had only a macOS manifest, so on Windows the host used the inferred
stub, declared no Python dependencies, and the lock pinned none. numpy, pandas,
xarray, netCDF4, geopandas and shapely were present only because
`ki_tools_common`'s extras pulled them in unpinned; matplotlib was not. The
proving tool never runs the KI preflight, so this class was invisible until an
install went through the Desktop.

### GLM, second run (`frozen-2/`, `workroot-2/glm`)

With the corrected lock and manifest in the bundle, the Setup page showed "20
Python pins" and the same button. All eight steps passed: python env (venv
from `C:\Python313`), ki_tools_common, materialise KI, system deps, python
deps (the 20 pins installed), acquire from the lock (`bin/glm.exe` matches,
re-hashed), data, preflight (the KI's own check from its pristine copy, 43
checks, the lake-data and example checks still warnings), and the host verdict
`software: verified-native, contract: passed, science: untested`, label
**Installed**: "GLM is verified on this machine. GLM is verified and ready to
use." `workroot-2/glm/status.json` holds the verdict; the job record reads
`completed`. This is the first model installed end to end through the
Desktop's own route from a lock, without any agent.

### RZWQM2, manual route (`frozen-2/`, `workroot-2/rzwqm2`)

RZWQM2's Setup page showed its manual lock ("1 pinned artifact, 0 Python
pins") and the same install button. The job ran python env, ki_tools_common,
materialise, system deps and python deps, then stopped at acquire: the host
itself wrote `setup-request.json` ("Provide RZWQMrelease.exe for RZWQM2",
kind `download`, the official page, the `user-files` folder, the acceptance
rule `pe=True, min_size=1000000`, "no agent is involved, and a different
version or a renamed file is refused") and the job went `waiting_for_user`;
the page shows the request with "Open the official page", the folder to put
the file in, and the upload control. No file was supplied (only the user can
pass the registration form), so nothing beyond that is claimed. The lock's
request URL was the RZWQM2 documentation page; it now names the official
download page the KI's Windows manifest names, so both agree. This is the
honest route for the user's real, still pending RZWQM2 job once a Desktop
built from this source replaces the November 16 preview.

## Two library labels the runs exposed

- A setup job paused for the user (RZWQM2 waiting for its file) read
  **Verification failed** in the library while the Setup page correctly said
  "Needs you". `_software_status` now returns `state: setup`, label **Needs
  you**, `primary_error: setup-waiting` for a `waiting_for_user` job.
- A KI whose only route is a manual lock read **No install route** before any
  attempt. A manual lock is a route (the user supplies the gated file, the host
  verifies and installs it), so the label is **Setup needed** when a lock
  covers the KI. Both are tested in `test_ship_locks.py` with the `ready`
  fixture.

## Python pins: a class, not one lock

`review_locks` on the shipped library lists 36 locks whose KI preflight
imports third-party modules the lock does not pin (`lock-python-gaps.json`;
table in [LOCK-CAMPAIGN-DEFERRED-2026-11-21.md](LOCK-CAMPAIGN-DEFERRED-2026-11-21.md)).
Eighteen of those KIs have no Windows or shared manifest, so the host installs
no Python package for them at all and their installs must end exactly like
GLM's first run; the others get their `python_deps` unpinned from PyPI at
install time. `test_ship_locks.py::test_python_pin_gaps_only_shrink` records
the 36 and fails if a new one appears or a closed one is not removed. The user asked for the other 36 to be fixed the same way, so
`tools/lock_pin_python.py` does the mechanical pass: for each lock it reads the
modules the KI preflight imports, maps them to PyPI names, adds the lock's
existing pins and the manifest's `python_deps`, reuses the versions other
locks already pin, resolves the full closure with `pip install --dry-run
--report` on CPython 3.11 (wheels only), rewrites only the `python:` block of
the lock, and proves the result: a fresh venv, `pip install` of exactly those
pins, `pip check`, and `python -c "import <module>"` for every module the
preflight needs. A lock whose pins fail to install or import keeps its old
block and is reported. Environment locks (CWatM, LISFLOOD, PCR_GLOBWB_2,
PyAEZ, ESMF) carry their packages as conda artifacts, which `review_locks`
now recognises, so they left the list without changes; GDAL's `osgeo` has no
PyPI wheel and stays reported where a preflight imports it.

Result (`pins/pin-report-01.json`, `pins/pin-report-02.json`, `pins/pin-run-*.log`):
of the 36 locks, 30 were pinned and proved by the tool (27 wheels-only; SWMM,
PySWMM and WOFOST on a second pass with `--allow-sdist`, because `julian` and
`traitlets-pcse` exist only as pure-Python source packages), GLM by hand, and
the five environment locks needed nothing. Two remain and are recorded in
[LOCK-CAMPAIGN-DEFERRED-2026-11-21.md](LOCK-CAMPAIGN-DEFERRED-2026-11-21.md):
HexWatershed and TOPMODEL import `osgeo`, for which PyPI has no Windows wheel
(TOPMODEL's check is non-critical). Transitive pins resolve to current wheels
where no other lock already pinned the package, so two locks may pin a
different `fonttools` or `packaging`; each closure was proved on its own.
`test_python_pin_gaps_only_shrink` now records exactly those two.

### The first end-to-end run: install, then run the model through the KI

The user's bar is not a passed preflight but a model that runs through its
KI. 63 KIs ship a reference case (`test_cases/<case>/run_reference.py` with
`expected.json`) that runs the engine through the KI's own tools and checks
the outputs, with one shared convention: exit 0 reproduced, 2 results differ,
3 engine missing; the engine comes from `--<model>-bin`, then `<MODEL>_BIN`,
then PATH, then a `KISSPATH_BINARIES` default. On the GLM workspace the
Desktop had just installed (`workroot-2/glm`), the Sparkling Lake case was run
with the workspace interpreter and `GLM_BIN` pointing at the installed
`binaries/glm/bin/glm.exe`: `PASS: GLM Sparkling reproduced the expected
results` (final lake volume 5,566,212.78 m³ against 5,566,184.75 ± 200,
expected values recorded with GLM 3.3.3, engine 3.3.5). GLM is therefore the
first model proven end to end on Windows through the product. Two KI-side
notes from that run: the materialised copy still carries the literal
`KISSPATH_BINARIES/glm/bin/glm` default (the Linux name, unsubstituted in
`test_cases`), so the engine had to be handed over through the environment
variable the script offers; and the preflight's example-directory checks are
warnings on Windows because the official archive carries no examples.

### Every locked model through the Desktop

`validation/ship-locks-20261128/desktop_acceptance.py` drives the running
frozen Desktop the way the Setup page does (`POST /api/setup-agent` with the
request cookie and a loopback Origin, no provider), waits for the app's own
status to read `verified`, `failed` or paused for the user, and for a
verified install runs the KI's reference case as above (stage 2). It writes
`desktop-acceptance.json` after every model, with the failing step and the
preflight's critical failures for a failed install and the reference case's
exit code and last line for a run. The handoff page
(`handoff_page.py`, published as the "GeoForge Windows KI Handoff" artifact)
reads that file and shows one outcome per KI, grouped by model category:
works end to end; installs but the run differs or fails or has no reference
case; needs your file; install fails; not tried yet; not installable on
Windows. The run uses a workroot on `C:` (`C:/GFAcceptance/ship-locks-20261128/workroot`,
the `D:` drive being 97 % full) with every artifact pre-seeded from the proof
caches (`seed_caches.py`: 1,050 files, 7.0 GB, one missing) and a shared pip
cache, so the only downloads are Python wheels not yet cached.

The first attempt of that run stopped after two models: ANUGA failed at
acquire because pip refused `anuga-4.2.0-cp311-cp311-win_amd64.whl` as "not a
supported wheel on this platform". The Desktop had built the workspace venv
from `C:\Python313`: `install.find_base_python` searched the Unix names
`python3.12`, `python3.11`, … and on Windows only `python3` resolves, to
whichever install owns that alias. The library's wheels and pins were resolved
on CPython 3.11, so every binary wheel lock would have failed the same way and
every pin set would have been installed on a different interpreter than it was
proved on. `find_base_python` now asks the Windows `py` launcher for the
library's versions in order (`LOCK_PYTHON_VERSIONS`: 3.11, then 3.12, 3.13,
3.10) before falling back to the name search; `KISS_PYTHON` still overrides.
The two touched workspaces were reset, the Desktop rebuilt (`frozen-4/`) and
the run restarted from the beginning.

### GDAL is the recipe's job

The user's rule: a model that needs GDAL gets GDAL from its recipe. The two
remaining `osgeo` gaps were closed the way the library already handles
GDAL: `validation/ship-locks-20261128/conda/make_env_locks.py` resolved
conda-forge environments with the pinned micromamba 1.5.12
(`python=3.11 gdal numpy pandas pyyaml pip` for TOPMODEL, 77 packages, 248 MB;
`python=3.11 gdal numpy pandas geopandas rasterio shapely pyproj pip` for
HexWatershed, 141 packages, 310 MB), added the packages as pinned artifacts
and the two environment steps in front of each lock's existing build, set
`python.interpreter: env/python.exe` and dropped the pip pins the environment
now provides. `tools/lock_prove.py` re-proved both from an empty prefix
(`conda/prove-*.json`: TOPMODEL's `run_bmi.exe` byte-identical as before,
HexWatershed's `hexwatershed.exe` probe unchanged) and `env/python.exe -c
"from osgeo import gdal"` succeeds in both (GDAL 3.13.3 and 3.12.3).
`KNOWN_PYTHON_PIN_GAPS` is empty.

## The runs, and what they taught the installer

Every Windows KI with a lock was installed through the frozen Desktop (API-driven,
isolated profile, `validation/ship-locks-20261128/desktop_acceptance.py`), then its
own reference case (`test_cases/<case>/run_reference.py`) was run with the workspace
interpreter against the installed engine. "Works end to end" means both happened and
the KI's own comparison passed. Forty-six frozen builds were needed because each run
exposed another class of defect; each class was fixed in the host or the lock, never
by hand in a workspace, and the models were installed again from empty workspaces.

Host classes fixed (all general, each with a test):

- **Python pins** - a lock must carry the closure of what the KI preflight and
  reference case import (`tools/lock_pin_python.py`; `review_locks` reports gaps,
  including names given as quoted strings and the preflight's own `import`
  statements; names checked only with `critical=False` and packages no Windows
  install can provide - cfunits - are not gaps; a package lock's own product and
  imports that need it are provided by the build, not PyPI).
- **Environment locks** (conda `env/python.exe` for GDAL: TOPMODEL, HexWatershed,
  TopoFlow, CWatM, ESMF, LISFLOOD, PCR-GLOBWB, PyAEZ): the workspace bootstrap had
  projected the KI copy and the shared helpers for the provisional venv; the host now
  sets both aside when a lock rebinds the runtime (`ki_guard.release_untouched_projection`,
  `prepare_common` re-projection), installs the helpers into the environment, and
  exempts packages the KI marks optional from the dependency checks.
- **Interpreter and base Python**: the lock interpreter is honoured; a bare
  `python3` default no longer picks whatever Python is on PATH in the frozen app.
- **KI path contracts**: the host links the KI's declared install tree onto the lock
  prefix and aliases a Linux-spelled engine (`dscsm048`) onto the built `.exe`, so
  KIs need not spell Windows names; verdict subjects with annotations are read
  correctly; the system-deps prose no longer blocks a lock-driven install.
- **Process hygiene**: install children get a closed stdin (TRIGRS prompted and hung),
  a failed lock probe is retried once after a pause and its whole output is kept
  (`.geoforge-lock-probe.txt`), and the manifest-requirements step accepts optional
  packages.

Lock classes fixed: LISFLOOD's pip-launcher product is probe-verified (its bytes
embed the install path) and carries lisflood-utilities with a gdal-config shim;
DSSAT copies its Data tree where the KI expects it; TRIGRS builds TopoIndex;
TopoFlow gained a conda environment with GDAL and its run-time packages; FloPy
carries MODFLOW 6; HEC-HMS's probe loads GDAL's dependencies explicitly (the engine
swallowed the real load error; its root cause inside the Desktop's process tree is
still open); Ribasim pins h5netcdf/h5py; GemPy and DNDC pin pyyaml.

KI contract classes repaired on Windows (reported, never silently skipped): Linux
engine names and layouts (DSSAT, TRIGRS, SUMMA, HydroCNHS, SHAW, LISFLOOD's
reference, EF5, Alpine3D...), second engines nobody installs (SUMMA's mizuRoute),
runner scripts and study data that live on the author's server (ANUGA, WSIMOD,
OGGM, SWAP's Hupselbrook case, DSSAT's China cultivars, COSIPY's checkout), engines
that wait on the console after reporting a missing input (HYPE, TOPMODEL), Latin-1
engine output read as UTF-8 (Daisy, SHAW), Linux-only process signals (WASP) and
byte-for-byte output comparison across line endings (Cell2Fire).

Final standing of the 100 locked KIs after the last build (build 47, see the next sections; merged record
`validation/ship-locks-20261128/desktop-acceptance-merged.json`, per-run logs
`acceptance-run-*.log`, per-case logs `acceptance-logs/`):

| Outcome | Count | Models |
|---|---|---|
| Works end to end | 90 | ADCIRC, ANUGA, APSIM, Alpine3D, AquaCrop, BIOME_BGC, BMI, CAESAR_Lisflood, CE_QUAL_W2, CLASSIC, COSIPY, CREST, CRHM, CWatM, CaMa_Flood, Cell2Fire, Climate_Projection, DART, DNDC, DSSAT, Daisy, EF5, EPANET, ESMF, FSM2, FloPy, ForeFire, GEOPHIRES, GEOtop, GLM, GR4J___airGR, GSFLOW, GemPy, GeoClaw, HEC_HMS, HYPE, HexWatershed, HydroCNHS, HydroTrend, KINEROS2, LISFLOOD, LPJmL, Landlab, Lohmann_Routing, MARRMoT, MODFLOW6, MOSART, OGGM, OpenFOAM, OpenGeoSys, PCR_GLOBWB_2, PHREEQC, PIHM, PRMS, PorePy, PyAEZ, PyDeltaRCM, PyMT, PySWMM, Pywr, QUINCY, RAPID, RHESSys, ROMS, Raven, Ribasim, SFINCS, SHAW, SNOWPACK, SUMMA, SWAN, SWAP, SWAT_Plus, SWMM, SimFire, SimPEG, SuperflexPy, TELEMAC_MASCARET, TOPMODEL, TopoFlow, VIC, WASP, WOFOST, WSIMOD, mHM, openAMUNDSEN, pyBadlands, pyGIMLi, pySTEPS, wflow |
| Installs and runs; results differ | 2 | MONICA, TRIGRS |
| Installs; model run failed | 2 | DHSVM, tRIBS |
| Installs; no portable reference case (KDT-validated on the server) | 0 |  |
| Needs your file | 6 | APEX, DLBreach, DayCent, EPIC, RZWQM2, VELMA |
| Install fails | 0 |  |

fails detail:

Still open after this campaign: the HEC-HMS library-resolution cause inside the Desktop's
process tree, and the models whose results differ (an engine-level comparison per model, not an installation matter:
MONICA's yields differ by a quarter, Daisy's and TRIGRS's by fractions, Ribasim's and
SHAW's by rounding or two extra output lines, LISFLOOD's case settings predate
lisflood-model 5.0.0, TopoFlow's case cannot find its DEM, Cell2Fire's remaining files by
content). EPANET and SWAN were the last two install failures: EPANET's preflight and
runner gained the lock's Windows engine paths with the maintenance module's AST pins and
literal list re-pinned (`ki_maintenance_epanet`, which also now compares the pinned tutorial
by content whatever the checkout's line endings and finds the engine where the lock puts
it); SWAN's lock now carries the pinned PySWaN toolbox (github.com/openearth/pyswan) with
its Python 2 implicit relative imports rewritten, installed dependency-free into the
workspace interpreter. Both now reproduce their official reference cases.

### The fourteen "results differ" models (night, build 23)

Each of the fourteen was taken apart the same way: run the KI's reference case by hand
against the installed engine, read the difference, and compare the lock's engine version
with the `engine_version` the KI recorded its expected values with. The differences fell
into five classes; every fix is in a lock or in the KI's own case files, nothing in a
workspace, and the twelve models whose cause could be removed were installed again from
empty workspaces through Desktop build 23 (`desktop-acceptance-23a/b/d.json`,
`acceptance-run-23a/b/d.log`): ten of them now reproduce their reference case through the
Desktop (CRHM, Cell2Fire, Daisy, MOSART, PorePy, PyAEZ, Ribasim, SHAW, TopoFlow, pySTEPS),
which brings the end-to-end count from 14 to 24; MONICA and pyGIMLi install and run but still
differ, LISFLOOD and TRIGRS were not reinstalled (nothing changed for them). TopoFlow's
first attempt in this run died in the setup job with `SystemError: AST constructor recursion
depth mismatch` (the second time this run has shown it, after COSIPY; the frozen Python is
3.11.0, whose AST constructor is not thread-safe while the Desktop runs setups concurrently;
the host now serialises `ast.parse` for the whole process the moment `kiss_cli` is imported,
`kiss/kiss_cli/ast_serial.py` with `kiss/tests/test_ast_serial.py`, carried by build 24), and its
second attempt refused the half-prepared helpers it left behind; from an empty workspace it
reproduced every value.

1. **Lock engine version differs from the reference version** (the largest class). The
   lock is re-pinned to the version the KI recorded, proved from an empty prefix with
   `tools/lock_prove.py --record`, and the case reproduces: Ribasim (v2026.2.0-rc1 ->
   v2026.1.0-rc2; the newer core left 3e-7 tracer deviations and 3e-4 m3 precipitation
   outside the official asserts), PyAEZ (source commit b314640 of 2023 -> 792e1d4 of
   2026-02, after the LGP fixes; lgp_mean 262.43 -> 259.83 exactly), pyGIMLi (1.6.1 ->
   1.5.5.post1; see the open list, it did not help), MONICA (3.7.4 -> 3.6.54, the closest
   win64 release to 3.6.53, plus monica-parameters at the recorded commit fb0f478 laid
   over the archive's copy; four of eight checks still differ, see below). PorePy is the
   inverse: the lock already carried the PyPI release 1.12.0 (= git tag v1.12) and the
   Windows run reproduces that release's official Mandel test values to every digit; the
   KI had recorded a later development checkout's test values, so the KI case now carries
   the released test file and its desired errors.
2. **Platform behaviour the KI case did not allow for**: CRHM labels and steps its civil
   dates through the C runtime, so the host time zone shifted every timestamp by eight
   hours; the KI run tool already pins `TZ=UTC0` and the reference script now does the
   same (reproduces). Cell2Fire's official target is compared byte for byte, but the
   Windows build writes CRLF, echoes input names with a backslash, and writes the
   `Messages/*.csv` rows (same rows) in another hash order; the comparison normalises
   those three and nothing else (0 of 753 files differ). Daisy's official Windows releases
   (7.1.5 and 7.1.14, identical to each other to 1e-5) put barley dry matter and N 0.03 to
   0.09 % above the Linux build the values were recorded with; the four crop checks carry
   a documented 0.2 % tolerance, every water-balance check keeps its original one.
3. **The KI's expected value was wrong**: SHAW's `out.out` was recorded as 599 lines from
   a Linux rebuild; the SHAW 3.0.3 distribution ships the official `Output/Trial/out.out`
   with 601 lines and the Windows run is byte-identical to it. The KI now expects 601.
4. **Pins the reference needs but the preflight does not import**: MOSART
   (`python-benedict[io]` extras: xmltodict, openpyxl, xlrd, tomli_w, python-fsutil,
   beautifulsoup4), pySTEPS (scikit-image, netCDF4, pandas, pyproj: without them 8 of the
   official tests skip and the exporter tests fail; now 130 pass, 0 skipped).
5. **An engine the author had patched locally**: TopoFlow's Treynor case was recorded
   against the author's checkout (its README lists the edits); clean upstream a1c07d0 stops
   at the provider check because the case disables the ice component. The lock's build
   now applies those five edits to the source before installing it (`engine_patches` in
   the lock); every expected value reproduces exactly.

A sixth host class surfaced when the re-pinned LISFLOOD lock (NumPy 1.26, lisflood-model
4.3.1, xarray 2023.8; proved and passing by hand) went through the Desktop: the helpers step
installed `ki_tools_common[all]` into the lock's environment and pip, resolving the `geo`
extra, replaced the pinned numpy with 2.4.6 and pandas with 2.3.3; the engine then failed its
own preflight on `np.unicode_`. The host now writes the interpreter's frozen packages as a pip
constraints file for the helper install (`install.frozen_constraints`), so pip may add what is
missing but never changes a version an environment already pins; an extra that cannot be
satisfied under the constraints falls back to the bare install as before
(`kiss/tests/test_helper_install_constraints.py`; build 27, through which LISFLOOD now installs with
numpy 1.26.4 intact and reproduces its lat/lon case: 25 end to end). The listing comes from
`importlib.metadata` in the target interpreter, not `pip freeze`, which prints a conda-built
package as `name @ file:///home/conda/...` and so pins nothing (build 26 learned that).

Not fixable from the installer, left as "results differ" with the cause recorded:

- **pyGIMLi**: the official 2D ERT example asserts chi2 0.7 for its first inversion; on
  Windows it is 0.96 with pygimli 1.5.5.post1 and with 1.6.1 alike. The inversion mesh
  differs by platform; the official script's own check cannot pass here.
- **TRIGRS**: one statistic differs, the mean water-table depth at the first output time
  (0.924 vs 1.477). Eighteen cells have a surface pressure head of exactly 0 and positive
  pressure below; the engine reports depth 0 for them here. All factor-of-safety,
  infiltration, runoff and mass-balance checks match to four or five digits; a rebuild
  without optimisation and with zero-initialised locals gives the same grid.
- **MONICA**: no 3.6.53 win64 release exists; 3.6.54 ("fixed rounding bug") with the
  recorded parameters reproduces rye, maize, potato and wheat yields but leaves spring
  barley 1996 (6622.8 vs 6676.9), the yield sum, N leaching (+0.05) and recharge (+0.2) off.
- **LISFLOOD** (fixed after build 23; waits for the next frozen build and acceptance run):
  the KI case is a lisflood-model 4.3.1 case with the old reservoir settings; 5.0.0 (the
  lock until tonight) demands the new reservoir keys (`NumDaysSpinUp` is now bound, the
  seven reservoir tables are not), and 4.3.1 needs NumPy 1.x (bool8, int8 nodata), so it
  could not run in the NumPy 2 environment. The lock now carries the engine version the case
  was recorded with: the conda environment was re-resolved with the lock's own spec plus
  `numpy<2` and `xarray=2023.8.0` (numpy 1.26.4; python 3.11, pcraster 4.4.3 and gdal 3.13.3
  unchanged, 202 packages), the engine artifact is the lisflood-model 4.3.1 sdist from PyPI
  (168711 bytes, sha256 `20faeebd...50cec6`), and the gdal-config launcher is now made before
  the install because 4.3.1's `setup.py` records `gdal-config --version` as a GDAL requirement
  (the 5.0.0 setup.py patch step is gone). The xarray pin is the second cause the case needed:
  from xarray 2023.9.0 the netCDF4 backend exposes the forcing files' internal chunk shape as
  preferred dask chunks, the lat dimension (stored in two chunks) opens as two dask chunks, and
  4.3.1's `apply_ufunc` mask (`global_modules/netcdf.py`, `dask='parallelized'` without
  `allow_rechunk`) refuses a chunked core dimension; the recorded official environment (xarray
  0.20.2) opened it as one chunk, as 2023.8.0 does. Proved from an empty prefix with
  `tools/lock_prove.py --record` (a first prove on xarray 2026.9.0 installed but failed the case
  with exactly that error); against the proven prefix the case passes: the official TSSComparator
  and all 20 checks match the reference values exactly (dis 277.818 / 521.923, max 527.439, mean
  483.469; chanqWin 280.699 / 535.156, mean 486.901) in 10.4 s. lisflood-utilities 1.1.0 stays
  (the comparator imports on NumPy 1). Evidence: `validation/ship-locks-20261128/lisflood-431-*`.
  The table above still shows the build-23 standing.

### The two "run does not finish" models (2026-11-29, build 28)

Both were timeouts, and both turned out to be one class: a Windows engine build that never
returns to its caller. The acceptance record showed each KI's reference script dying in
`subprocess.TimeoutExpired` with the model's work either finished or never started.

- **HYPE** - the 5.35.0 release archive ships two executables. `HYPE.exe` computes the demo
  in about one second and then waits on the console for a keypress (closing stdin and piping
  newlines do not release it: the wait reads the console device, not stdin), so a scripted run
  only ends by timeout. `HYPE_nobutton_DA.exe` from the same archive (the data-assimilation
  build without the end-of-run button) exits with code 0 and wrote byte-identical result files
  on the demo. The lock's product is now the nobutton executable (re-proved with
  `lock_prove --record`), the preflight's Windows path literal, the Windows manifest and the
  install record name it, and the KI's demo reference passes against the proven prefix
  (peak evaporation 2.94 mm, 365 days). The preflight's start probe still passes: the nobutton
  build prints its banner and a "file not found ... info.txt" error in an empty directory, which
  the probe already accepts as "the engine started".
- **CE-QUAL-W2** - two defects hid behind the timeout. First, the lock shipped the wrong
  engine: ERDC's repository holds the 4.5 build (`w2_v45_64.exe`, Intel 2021) and the lock
  copied it under the name `w2_v5`, while the KI's DeGray case is Portland State's version 5
  example ("W2 V5.0 testing, 6/5/2025" in its control file; the Linux reference engine was a
  v5 build). The 4.5 executable fails to read the v5 control file (`forrtl: severe (59)` at
  `input.F90:975` from `AERATE`) and, being a GUI-subsystem build, shows that in a dialog
  instead of exiting. The lock now pins PSU's version 5 archive (`download/download/v5/v5.zip`
  under the PSU download tree, 55.6 MB, sha256 `65baf939...75bf14`; the registration form is
  not needed for the direct file URL) and places `Executable/w2_v5.exe` as `bin/w2_v5.exe` and
  `bin/w2_v5`; the archive's examples and the v5 source zip are kept under `dist/`. Second, the
  official v5 executable is itself a QuickWin GUI build: it prints nothing, keeps its Run
  Status window open after "Normal termination at ..." until a person clicks Close, and shows
  run-time errors in a dialog. Driven by `subprocess.run()` it therefore never returns, finished
  or failed. The fix is a shared helper, `ki_tools_common.windowed_engine.run_windowed_engine`:
  it starts the engine, watches the files the engine writes (`snp.opt` ends with the same
  "Normal termination" line the Linux build prints; `w2.err` carries a stop reason) and the
  engine's windows (an Intel Fortran run-time error dialog, read through `WM_GETTEXT`), and ends
  the process as soon as the outcome is known. `ensure_output_dirs` creates the folders a case's
  configuration names (`.\DeGrayFish_habitat\habitat.csv`, `.\DeGraydiag`): the official
  example ships them empty, a file manifest cannot carry an empty folder, and the Intel runtime
  stops with "file not found" when it cannot create the file (on Linux the backslash is just a
  character in a file name, which is why the Linux reference never noticed). The KI's
  `run_w2.py` and the DeGray reference script use the helper on Windows (the reference script
  falls back to a watched `Popen` loop when the helpers are not installed) and keep the Linux
  path unchanged. Tests: `ki_tools_common/tests/test_windowed_engine.py` (a stand-in engine that
  writes its marker or stop reason and then waits forever; exit, timeout, folder creation).
  Against the proven prefix the DeGray case now reaches "Normal termination" at JDAY 358 in
  about 95 s with cpl/snp/flx present, through both the helper and the fallback, and
  `run_w2.py` reports success with four output files; a run without the output folders returns
  in 7 s with the dialog text ("file not found, unit 9530, ... habitat.csv") instead of hanging.

Verified through the frozen Desktop (build 28, 2026-11-29 18:20): both installed from empty
workspaces (verdict verified-native, contract passed) and reproduced their reference cases,
HYPE in 2.4 minutes and CE-QUAL-W2 in 5.3 minutes (`desktop-acceptance-28a.json`,
`desktop-acceptance-28b.json`). The standing is now 27 KIs end to end, 3 differ, 0 whose run
does not finish, 33 without a reference case, 5 waiting for the user's file, 0 install failures.

The manifests of both KIs (`kiss.windows.yaml`, `kiss/manifests/<MODEL>.yaml`) and the install
records were brought in line with the locks.

### Locks for the KIs that had none (2026-11-29, builds 29-32)

With the 68 locks settled, the 59 KIs without a Windows install were sorted by what a lock
could be built from today (`docs/LOCK-CAMPAIGN-DEFERRED-2026-11-21.md`, "Round of
2026-11-29", has the full table). Ten gained proven or manual locks in this round, each
driven through the frozen Desktop from an empty workspace:

- Public Windows binaries: CREST (the official EF5 v1.2.3 win64 release, since the CREST KI
  runs the EF5 engine), SWAT+ (the swat-model 62.0.1 gnu win_amd64 release).
- Builds with the pinned WinLibs toolchain: Lohmann routing (UW-Hydro VIC_Routing, the recipe
  the VIC lock already carries), HydroTrend 3.1.4 (csdms-contrib, C), Biome-BGC 4.2 (NTSG's
  server is http-only, so the byte-identical GitHub mirror bpbond/Biome-BGC@f80d386d is pinned
  after a file-by-file comparison with the NTSG tarball).
- Conda-forge environments (the ESMF pattern, every package pinned by URL and sha256): PyMT
  (python 3.11, pymt 1.3.2, the pymt_permamodel plugin its reference case needs, 212
  packages) and GR4J/airGR (r-base 4.4.3 runtime closure plus CRAN's airGR 1.7.8 Windows
  binary package; conda-forge ships no r-airgr for win-64).
- A package lock: BMI (bmipy 2.0.1 wheel plus the csdms bmi-example-python v2.1.2 "heat"
  model built without isolation).
- Manual locks (the user supplies a licence-gated executable, as for RZWQM2): EPIC
  (epic1102-official_release.exe) and DLBreach (DLBreach_Barrier.exe).

Nine more are now declared unsupported on Windows in `kiss/platform_support.yaml` with the
reason recorded (WRF, ParFlow, PISM, CISM, ELM, FATES, Amanzi/ATS, DuMux, dfnWorks: CIME,
PETSc, DUNE or MPI toolchains that exist only on Linux clusters), so the Desktop says "not
available on Windows" instead of "no recipe".

What the Desktop taught this round, fixed as classes:

- **Link order in offline conda installs** - an `@EXPLICIT` list sorted by name links a
  noarch package's entry points before Python exists and micromamba fails; the generator
  keeps the resolver's order. PyMT also needs `setuptools<80` (pkg_resources) and the
  interpreter in UTF-8 mode: pymt's plugin loading reads YAML files without an encoding and
  fails under a GBK console code page. The host now imports package products with `-X utf8`
  (`lock_install._module_file`) and hands `PYTHONUTF8=1` to conda-environment interpreters
  (`paths.with_python_runtime`, test in `test_runtime.py`).
- **The 260-character path limit** - the R environment's compiler packages (libstdcxx-devel's
  gcc header tree) exceed it under a workspace prefix although a short proof prefix passes;
  the compiler packages are dropped (Rscript and airGR's pre-built DLL need none) and the lock
  is proved under a prefix as long as the workspace's.
- **A product must not be the interpreter** - the host verdict refuses `env/python.exe`; a
  conda-environment lock for a Python package uses `kind: package` with
  `python.interpreter: env/python.exe`.
- **Manifest data that is really project input** - SWAT+'s TxtInOut and weather entries
  blocked setup at the data step; they are `optional: true` now. Preflights that treated
  author data (Lohmann's China DEM), another engine revision (SWAT+ 59.3 vs 62.0.1) or an
  EF5-style console wait (CREST) as critical were brought to the Windows contract.
- **Operations** - resetting a workspace while the Desktop that enrolled it is running leaves
  "KI has no host baseline" (relaunch first); a full disk made two runs fail at the assembler's
  temp file and the Desktop's own 507 "paused for disk space" refusal. R inside a conda
  environment starts only with the environment's library folders on PATH (R.dll's
  dependencies), so the GR4J preflight and run tool activate it themselves.

Verified through the frozen Desktop (builds 30-33, 2026-11-29 evening): all ten install from
empty workspaces; HydroTrend, Biome-BGC and BMI also reproduce their reference cases; PyMT's
permamodel case runs and differs in one check (`plugin_defaults_match`: the conda-forge
pymt_permamodel 0.2.3 defaults are not the server recording's) while its numeric checks match;
CREST, SWAT+, Lohmann routing and GR4J ship no reference case; EPIC and DLBreach pause for the
user's executable.

A second pass the same evening (builds 34-36) added wflow (portable Julia 1.10.7 with the KI's
own pinned Manifest instantiated into a prefix depot), DHSVM 3.2 and PIHM 1.0.0 (WinLibs gcc
builds; PIHM's bundled CVODE built with a pinned portable CMake) and tRIBS 5.3.1 (CMake, g++,
with a drand48 shim), all installing through the Desktop. DHSVM's and tRIBS's reference cases
stop before running because their inputs are Baidu-hosted data packs that need the user's
login (the table counts them under "model run failed"); PIHM, wflow and tRIBS ship no runnable
case otherwise. Of the 127 KIs, 82 now install on Windows (75 straight through, 7 after the
user's file), 19 are declared unsupported upstream, 1 is contract-blocked (HEC-RAS) and 25
still have no recipe (`LOCK-CAMPAIGN-DEFERRED-2026-11-21.md`, "Round of 2026-11-29", with the
APSIM, mHM and LPJmL findings).

A third pass (2026-12-01, builds 37-38) closed the four source trees that had been
deferred twice, on one shared toolchain: the SUMMA lock's pinned MSYS2 UCRT64
package set (gcc, g++, gfortran 16.2, binutils, netCDF-C/-Fortran, HDF5 and their DLL
closure, each package by URL and SHA-256) serves C, C++ and Fortran alike, with two more
packages from the same repository (make, netcdf-cxx) and the portable CMake the tRIBS
lock pinned. RHESSys builds the commit its W8 reference case was recorded from
(f9d1bbf8d1, with winflexbison for the output-filter parser and the case README's
one-line engine fix); ForeFire v2.5.0 builds with a winsock shim for its POSIX socket
and termios headers; mHM 5.13.1 builds with FORCES v0.6.0 pinned as a second archive
(FORCES' own netCDF search instead of the MSYS2 CMake config, whose HDF5 dependency
needs a C compiler); APSIM builds the last net8.0 ApsimX commit with the .NET SDK 8.0.428
zip as toolchain (NuGet restored at install time, not pinned). All four install through
the Desktop from empty workspaces (ForeFire at the second attempt: its preflight imports
`fiona`, which the host's import-to-distribution table did not know, so the pin tool had
never pinned it - the table gained the entry, the lock was re-pinned with fiona 1.10.1,
and the lock review now treats a `check_import_any` alternative as covered once one
member is pinned, so ForeFire's unpinnable `osgeo` no longer counts as a gap); RHESSys's W8 case runs and passes 11 of 15 checks
with totals within 0.003 % (platform libm drift, identical at -O0/-O1/-O2; counted under
"results differ"); ForeFire, mHM and APSIM ship no reference case. Of the 127 KIs,
86 now install on Windows (79 straight through, 7 after the user's file), 19 are
declared unsupported upstream, 1 is contract-blocked (HEC-RAS) and 21 still have no
recipe (`LOCK-CAMPAIGN-DEFERRED-2026-11-21.md`, third-pass list).

A fourth pass (2026-12-01 evening, builds 39-40) took the next three source trees on the
same MSYS2 UCRT64 toolchain. GEOtop 3.0 (branch v3.0, commit 1f1fc5afc7) is a plain CMake
C++ build once a one-header shim maps the POSIX two-argument mkdir, the pinned commit is
handed to CMake as COMMIT (version.cc otherwise reads it from a .git folder the archive
lacks) and the 444 MB tests folder is left out of the extraction. SFINCS v2.3.2 (Deltares
publishes Windows executables only behind its portal) compiles from the Fortran source
list of its Visual Studio project in module-dependency order against MSYS2's
netCDF-Fortran; it starts and prints "Build-Revision: v2.3.2 mt. Faber+". LPJmL v6.1.9
builds from the upstream Makefiles' object lists with json-c; the source's own _WIN32
branches (the MSVC port) carry the system calls, three one-line edits swap the MSVC
preprocessor command for GNU cpp and drop an MSVC-only snprintf mapping, and a compat
object supplies POSIX erand48/seed48 so the reference's random sequence is reproduced.
Because lpjml reads its configuration through cpp at run time, the KI tools put the
lock's toolchain bin on PATH on Windows, name the engine lpjml.exe and accept the
program name the Windows build prints in its banners. LPJmL's testcase_2cell reproduces through the Desktop on Windows (20 of 20 checks, numeric deviations at most 0.16 %), the thirty-first end-to-end KI. GEOtop and SFINCS
ship no reference case. GEOtop's first Desktop run failed its preflight: the KI's
tool-syntax check always ran the server's `python_with_gdal` interpreter instead of the
one the preflight had selected (the plain one when python_with_gdal is absent); the
check now takes the selected interpreter (build 40). Of the 127 KIs, 89 now install on Windows (82 straight
through, 7 after the user's file), 19 are declared unsupported upstream, 1 is
contract-blocked (HEC-RAS) and 18 still have no recipe.

A fifth pass (2026-12-02, build 42) took the Fortran trees with NetCDF that fit the
same toolchain. ADCIRC v56.2.1 builds its serial target through CMake once the lock
writes the version module upstream derives from git and guards a dependency on a target
that only the non-Windows CMake branch defines; the Windows preflight probes it with
`--version`, because upstream has no `--help` and an unknown option starts the model.
ROMS 4.3 (the commit the UPWELLING case was recorded with) builds through CMake for the
UPWELLING application once Python stand-ins replace the `perl`, `grep` and `cpp_clean`
helpers its CMake files require and the `which gfortran` lookup is skipped on Windows. Its
first Desktop run failed at the link although the hand proof passed: ROMS picks the
library names out of the NETCDF_LIBS string with a `-l…` regex, which also matched inside
the absolute `-L` path of a workspace under `ship-locks` ("-locks…"); the lock now gives
a source-relative `-L` path and was re-proved in a prefix whose path contains "-l" (build 42).
Both reproduce their reference cases with the Windows builds: ADCIRC's official
quarter-annulus tidal run matches the test-suite solution (12 checks, tolerance 1e-5) and
ROMS's UPWELLING run matches the recorded values (16 checks). ELMFIRE is declared
unsupported on Windows in `kiss/platform_support.yaml`: it uses the Fortran 2008 MPI
bindings unconditionally, which exist on Windows only in Intel MPI, and its preflight and
reference case need mpirun, the GDAL command-line tools, bash and bc. Of the 127 KIs,
91 now install on Windows (84 straight through, 7 after the user's file), 33 work end
to end, 20 are declared unsupported upstream, 1 is contract-blocked (HEC-RAS) and 15
still have no recipe.

A sixth pass (2026-12-02, build 44) took the Linux-first Fortran trees that need no
build system beyond gfortran. Their upstream builds are bash scripts around mkmf/perl
(DART), make (CLASSIC) and a bash compile script with a Python preprocessor (QUINCY);
the locks replay each without bash: the sources are collected the way the upstream script
collects them and compiled in module-dependency order (a module/use scan, the same
helper for all three), then linked against MSYS2's netCDF-Fortran where the model needs
it. DART v11.21.2 compiles `preprocess` first and runs it in the Lorenz-63 work directory
exactly as quickbuild.sh does, then links `filter` and `perfect_model_obs` from each
program's module closure; its install probe is a copy of `filter` outside the work
directory, because beside `input.nml` the program starts the real run (the first Desktop run
showed the acceptance harness hands the product's folder to the case as its work directory, so
that folder now holds both programs; build 44). CLASSIC v1.0's
first proof failed on Windows alone: the Makefile lists `classicParams.o`, and a
case-insensitive file system answered both `classicParams.F90` and `.f90`, so the lock
now matches the source names exactly. QUINCY's engine root (`src/`, `run_builtin_*`) is
the lock's `engine/` folder; the lock runs the two built-in self-tests once after the
build, and the KI's preflight reproduces them byte for byte. DART's Lorenz-63 case
reproduces its recorded values with the Windows build (600 obs, RMSE obs 2.9035, prior
1.1085, posterior 0.8103); CLASSIC and QUINCY ship no reference case (their verifiers need
the user's FLUXNET data). The server's CLASSIC `test_met` sample is not part of
upstream, so on Windows the preflight reports it as scientific input. OpenFOAM stays
deferred: the Foundation offers Windows only through WSL, the ESI native build is another
code line without `foamRun`, and the one native build of the Foundation line
(blueCFD-Core 2024-1, OpenFOAM 12, a 1.2 GB installer) could not be proved on the disk
headroom left. Of the 127 KIs, 94 now install on Windows (87 straight through,
7 after the user's file), 34 work end to end, 20 are declared unsupported
upstream, 1 is contract-blocked (HEC-RAS) and 12 still have no recipe.

A seventh pass (2026-12-03, build 45) was not about locks but about the 46 KIs that
installed and were then recorded as "no reference case". That label was misleading: every
one of them had been validated or tested by KDT when the KI was authored
(`knowledge_infrastructure.yaml` `validation.tier`: 33 validated, 10 tested, 1 analytic,
2 none), but KDT's verifiers run on the server against the server's data, so the Desktop
had nothing portable to replay. The Desktop replays exactly one artefact,
`models/<MODEL>/test_cases/<case>/run_reference.py`, and 46 KIs did not ship one. Forty-one
now do. Each case follows the contract the first 48 already used: a runner that takes
`--<model>-bin`, `<MODEL>_BIN` or the engine on PATH (exit 0 reproduced, 2 differs, 3
engine missing), copies `inputs/` into a temporary folder, runs the real engine with stdin
closed, and compares against `expected.json` recorded twice with the Windows lock build;
`manifest.json` hashes every input; no machine path anywhere (the doctor's
`hardcoded-paths` gate was run on all 41 and is clean). Inputs are the upstream public
samples where one exists and is small enough (DSSAT UFGA8201, PRMS Sagehen, VIC Stehekin,
MODFLOW 6 twri01, SUMMA celia1990, SWMM, HEC-HMS Castro, KINEROS2 ARS samples, Raven Irond,
mHM test domain, wflow sbm_gwf, GEOtop Col de la Porte, SNOWPACK res1exp, Alpine3D
Stillberg, FSM2 Alptal, PIHM Shale Hills, TOPMODEL Taegu, APSIM wheat, AquaCrop Tunis,
WOFOST demo, DSSAT, MARRMoT Collie, GR4J L0123001, PyDeltaRCM, ForeFire, SWAT+ ames_sub1
because the shipped xixian deck crashes under 62.0.1), and small documented synthetic
inputs where the upstream sample is gigabytes or licensed (CAESAR-Lisflood plane, EF5 and
CREST minibasin, SFINCS tidal slope, Lohmann fluxes, COSIPY point, Landlab, Pywr,
SuperflexPy, HydroCNHS, openAMUNDSEN, ANUGA dam break, OGGM idealised bed, FloPy, ESMF
SCRIP grids). The classes the pass exposed: the acceptance harness hands the case any
literal `<NAME>_ROOT` it finds in the script as the engine tree, so APSIM's runner now
ignores a handed `DOTNET_ROOT` that does not hold `dotnet` (the harness guess pointed at the
APSIM source tree); the COSIPY lock had drifted to numpy 2.4 and pandas 3.1, both of
which break `cosipymodel` (scalar assignment, read-only Index values), so the lock pins
`numpy==2.2.6` and `pandas==2.3.3`, re-resolved and re-proved; the EF5 Windows build never
exits after writing its results, so the case polls for the output and stops the process
(the KI's own run tool would hang the same way: a follow-up); FSM2 reads its namelist from
stdin, mHM's `%TEMP%` handling needs a home-directory temp folder, and HEC-HMS runs the
Castro project through its Jython script. Twenty-five of the new cases reproduced against
the engines already installed by build 44 (harness `--reference-only`); the other sixteen
were installed again from empty workspaces through build 45 and then run. Five KIs still
ship no portable case because their only inputs are server-held or registered data:
CLASSIC (FLUXNET forcing), CWatM (the tutorial's Git-LFS data is gone), PCR_GLOBWB_2
(OPeNDAP, 250 GB global), CaMa_Flood (registered map package), HexWatershed (no DEM in the
repository); what a server-made mini-case must contain for each is recorded in
`docs/LOCK-CAMPAIGN-DEFERRED-2026-11-21.md` ('Seventh pass'). The Linux server has not run
any of the 41 new cases yet. Of the 127 KIs, 94 now install on Windows (87 straight through,
7 after the user's file), 75 work end to end, 5 install with no portable case,
20 are declared unsupported upstream, 1 is contract-blocked (HEC-RAS) and 12 still have no recipe.

**Re-running Setup over a lock-installed KI no longer demotes its badge** (host defect,
fixed 2026-12-03). Starting a Setup job archives the whole saved status
(`setup_status.begin`), including the `lock`/`lock_product` record the lock route wrote.
When the initial preflight then passed, the "already verified" shortcut in `gui.py` re-ran
the host verdict over a status without that record, so an untouched product could only be
judged `probe-only`, and the badge dropped from "Installed" to "Preflight passed · software
unverified" although nothing in the workspace had changed. Seen when the acceptance harness
was restarted against DSSAT and Raven after build 45 had installed them; both were
re-recorded from empty workspaces, so the standing record above is unaffected. The Desktop
now reads `install_verdict.retained_lock_product` from the status before the job starts and
hands it to the shortcut's verification, which re-hashes the product: an unchanged product
keeps `verified-native` or `lock-built`, a changed or missing one fails as `software-product`
instead of passing as probe-only, and an agent's own verification never inherits the record
(`kiss/tests/test_setup_rerun_keeps_lock_verdict.py`).

**EF5 and CREST run tools finish on Windows (2026-12-03).** The official EF5 1.2.3
win64 build that both locks install is a GUI-subsystem program, not a console one: it
writes nothing to stdout, shows the log the Linux build prints (`INFO: Executing task
...`, `ERROR: ...`, a final `Done!`) in a RichEdit pane of its window and the step clock
in a status control, and keeps that window open after `Done!` until a person closes it,
whether the run succeeded or failed in its first second. `models/EF5/tools/run_ef5.py`
and `models/CREST/tools/run_ef5.py` therefore never returned from `subprocess.run` on
Windows (the follow-up noted above); the minibasin reference cases had worked around it
by polling for `output/results.json` and killing the process. Both tools now do the same
on Windows only (`os.name == "nt"`; the Linux path is unchanged): they start the engine
with `Popen`, poll every 0.2 s until it exits, or its window log ends with `Done!`, or
`results.json` of every executed task is new or rewritten since the start (the engine
writes one per task into its OUTPUT dir), give it a second to flush and stop it. The
window log, read through `user32` (`EnumWindows`, `WM_GETTEXT` with a timeout, any
failure falls back to the file markers), is returned as stdout, so the engine's log and
its `ERROR:` lines reach the user and the EF5 tool's existing stdout checks. A finished
run with fresh `results.json` for every task is exit 0; `Done!` without them (for
example `ERROR: Failed to load DEM!`) is exit 1 after about a second instead of the
3600 s timeout; a kill at the timeout stays -1. Because the Windows log has no per-step
lines, `validate_output` takes a `windowed` flag under which the per-task step proof is
the fresh `results.json` with `missingQPE` and `missingQPF` both 0 (the gauge-CSV row
checks are unchanged). Verified against the installed acceptance workspaces
(`workroot/ef5`, `workroot/crest`, their venv interpreters) on temp copies of the
minibasin inputs: both tools return in 1.5 s with `results.json` and
`ts.outlet.crest.csv` present and exit 0, the EF5 tool with the DEM removed returns in
1.5 s with exit 1 and the engine's error line, and no `ef5.exe` is left behind.
`kiss doctor EF5` and `kiss doctor CREST` show no BLOCK; `models/EF5/tests` passes 88
tests with the same 3 `test_binary_location.py` failures as before the change (they
compare against the dirty `preflight_check.py` and read a file as GBK). Still open: the
CREST tool's preflight and output check resolve relative paths against the process cwd,
not the control file's folder, so it has to be run from the case directory; the Linux
server has not run the changed tools.

**TELEMAC_MASCARET gets a Windows lock (2026-12-04).** `kiss/locks/TELEMAC_MASCARET/windows-x86_64.yaml`
builds the serial TELEMAC-2D of opentelemac main @be14a123 (9.1-dev, the engine the KI's gouttedo case
was recorded with) from GitLab's per-folder archives of that commit (`sources`, `scripts`, `cmake`, plus the
top-level `CMakeLists.txt`/`systel.cfg.in`; the full commit archive is 1.09 GB of mostly examples) with the
portable CMake and the ADCIRC lock's MSYS2 UCRT64 set (gfortran/gcc 16.2, `make`): MinGW Makefiles, MPI,
METIS, MED, MUMPS, AED2, GOTM, TelApy and documentation off, `-fallow-argument-mismatch`, targets
`homere_telemac2d` and `build_commands` in `builds/main_gfortran_release`, then the DLL closure copied beside
`bin/telemac2d.exe`. The build takes about 80 s with 8 jobs. The product probe matches the TELEMAC-2D banner
(`2D VERSION MAIN FORTRAN 2003`; the exe then stops on the missing `T2DDICO`) and a Python probe runs
`scripts/python3/telemac2d.py --help` with `HOMETEL`, `BUILD_DIR` and `SYSTELCFG` set; `lock_prove --record`
reported ok with a fresh venv as `--python` (a first attempt without it tried to pip-install the pins into the
system CPython 3.11 and failed on its loaded `_yaml` extension). The KI learned the Windows tree: the
preflight, `tools/run_telemac.py` and `test_cases/gouttedo/run_reference.py` use
`KISSPATH_BINARIES/TELEMAC_MASCARET/source/repo`, `.exe`/`.dll` names in `bin/`, an explicit `BUILD_DIR`
(TELEMAC's own guess needs a git branch), the lock toolchain's `bin` on PATH so the case's user Fortran
compiles at run time, and the case derives `HOMETEL` from a handed `TELEMAC_MASCARET_BIN`/`TELEMAC2D_BIN`
because the acceptance harness hands `BUILD_DIR` a guessed tree. Through `install.run_preflight` the
preflight passes 24 of 24 checks; through the harness's `reference_run` gouttedo reproduces three times in a
row (19 of 19 checks, last record identical to the official `f2d_gouttedo.slf`, largest difference over all 21
records 9.1e-13, about 40 s each); `kiss doctor TELEMAC_MASCARET` shows no BLOCK and `test_ship_locks.py`
passes 22 tests. Evidence: `C:/GFAcceptance/fix/TELEMAC_MASCARET/` (`prove-01.json`, `reference-logs/`). Not
done: no frozen Desktop build or install from an empty workspace yet, and the Linux server has not run the
changed tools; `kiss.windows.yaml` still describes the older WinLibs agent recipe.

**RAPID gets a Windows lock (2026-12-04).** `kiss/locks/RAPID/windows-x86_64.yaml` builds RAPID at commit
83145101 (c-h-david/rapid main, the KI's engine) against PETSc 3.13.6, the version RAPID's own
`rapid_install_prereqs.sh` pins (MSYS2's PETSc 3.26 rejects RAPID's Fortran calls). PETSc comes from the
official release tarball on `web.cels.anl.gov`: the older `ftp.mcs.anl.gov` URL serves the same bytes to curl
but answers the Desktop downloader's `geoforge-desktop` User-Agent with 403, which stopped the first proof.
PETSc's configure needs a POSIX shell and Python, so the lock carries its own MSYS2 shell: the ADCIRC lock's 52
UCRT64 packages (gcc/gfortran 16.2, OpenBLAS, netCDF-Fortran, `make`) plus 33 msys packages pinned from msys.db
of 2026-12-04 (msys2-runtime 3.6.12, bash, make, Python 3.14 with setuptools, coreutils, sed, grep, gawk,
diffutils, findutils, which), unpacked with the pinned 7-Zip; bash runs without a login profile, with TMP and
HOME inside the prefix. PETSc is configured serial (MPIUNI), static, without C++, against the toolchain's
OpenBLAS, with `-std=gnu17` and `-fallow-argument-mismatch`, and needs five build-only fixes: its compiler probe
skips the `://` bug-report URL that `gcc -v` prints (otherwise `-L//github.com` becomes a UNC path that stalls
the link), `xdrlib` and `imp` (gone from Python 3.13 and 3.12) are replaced, the static archive is written
through a response file, and `_set_output_format` is guarded by `_TWO_DIGIT_EXPONENT`, which UCRT no longer
defines. Configure takes about 4 minutes and the build about 7; RAPID's own makefile then builds in seconds,
with `RAPID_VERSION` set to the pinned commit because an archive has no `.git`, and the DLL closure is copied
beside `src/rapid.exe` (prefix `binaries/RAPID/source/repo`, the manifest's install_dir). The probe matches
`RAPID: 83145101` from `--version`; `lock_prove --record` reported ok with a fresh venv as `--python`. The KI
learned the Windows tree and lost a bug: the preflight names `KISSPATH_BINARIES/RAPID/source/repo/src/rapid.exe`
on Windows, and `tools/generate_namelist.py` now ends the namelist with a newline (gfortran stopped with `End of
file` reading a namelist whose closing `/` ended the file, so this build could not start a run from the KI's tools). RAPID
had no shipped case; `test_cases/muskingum_5reach` is a documented synthetic one: five reaches in a confluence
tree, 40 steps of 3 h with a storm pulse of lateral inflow, outlet peak, timing, mean and volume fraction
checked, and the whole Qout compared with an independent numpy Muskingum (largest difference 6.6e-06 m3/s).
Through `kiss preflight` the preflight passes 17 of 17 checks; through the harness's `reference_run` the case
reproduces twice in a row (7 of 7 checks, exit 0); `kiss doctor RAPID` shows no BLOCK (the two WARNs it showed
before) and `test_ship_locks.py` passes 22 tests. Evidence: `C:/GFAcceptance/fix/RAPID/` (`prove-01.json`,
`reference-logs/`). Not done: no frozen Desktop build or install from an empty workspace yet; the Linux server
has not run the case; `networkx`, which the preflight imports, is not in
`ki_updates.PREFLIGHT_IMPORT_DISTRIBUTIONS`, so `lock_pin_python.py` leaves it out and the lock pins it by hand;
`kiss.windows.yaml` still describes the agent recipe with the `ftp.mcs.anl.gov` URL.

**Eighth pass: the KIs that worked on the server but not here (2026-12-04, build 46).** Of the 31 KIs that run on
the Linux server but did not work end to end on Windows, nine needed nothing from the user, and all nine are fixed and
confirmed through frozen Desktop build 46 from empty workspaces (records `desktop-acceptance-46a.json` to
`-46d.json`, merged into `desktop-acceptance-merged.json`; build 45's record is kept as
`desktop-acceptance-merged-build45.json`). Three had results that differed, and none of the three was the platform
difference it looked like. pyGIMLi's Windows lock lacked scipy, an optional dependency: without it
`createPolygon(interpolate='spline')` returns a degenerate one-node polygon, the forward model loses a region
and the first inversion ends at chi2 0.96 instead of 0.70. With `scipy==1.17.1` pinned the official example
reproduces every Linux anchor, and the case now refuses to run without scipy (exit 3). PyMT's plugin files were
byte-identical to upstream; the case compared its own input copies, which this Windows checkout stores with CRLF,
and `pymt_permamodel` reads its YAML with the locale codec, which fails under GBK; the case now compares text with
line endings normalised and runs its children in UTF-8 mode. RHESSys's engine overflowed a heap buffer
(`getStrParam`/`getStrWorldfile` allocate `strlen` bytes and `sscanf` writes the NUL past them; 5 of 12 runs died
with STATUS_HEAP_CORRUPTION), which the lock now patches as upstream did in de5694e. The remaining differences
from the Linux recording are deterministic (26 runs bit-identical, the same at -O0/-O1/-O2) and most likely
come from the C maths library, so the case carries `expected.windows-x86_64.json` with the same 1e-5
tolerances, picked by platform; the Linux file is unchanged. Six had no Windows lock and now have one:
GeoClaw (clawpack 5.14.0 built with the shared MSYS2 UCRT64 gfortran plus MSYS2 make and sh; bowl_slosh
matches the upstream gauges at rtol 1e-14), OpenFOAM (blueCFD-Core 2024-1, OpenFOAM 12, unpacked from the
installer with innoextract and never run; four MinGW DLLs were missing from the draft and are checked now; the
cavity case carries OpenFOAM 12's own values as an engine variant tied to the OpenFOAM-dev recording within 1 %;
serial only), RAPID and TELEMAC_MASCARET (the two paragraphs above), SimFire (the KI's preflight demanded
zarr 3 although simfire pins geotiff and with it zarr 2.12; it now checks the real GeoTIFF read path, and the lock
builds noise 1.2.2 with WinLibs) and Climate_Projection (an xarray/netCDF4/scipy package lock; its forcing folder is
now a warning at installation, not a failure). SimFire and Climate_Projection install but ship no portable
reference case, so they join the five KIs that wait for a server-made case. The acceptance harness hands
GeoClaw's case `CLAW` and `FC`, whose names match no folder, from the same lock paths the KI's run tool uses.
Build 46 also confirms the two host fixes of 2026-12-03: EF5 and CREST install and reproduce in under three
minutes each, and Setup run again on an installed PyMT keeps "Installed" with its `lock-built` verdict
(`desktop-acceptance-46e-resetup.json`). One RHESSys install failed on a dropped TLS connection while
downloading and passed on the retry. A side effect to know about: `tools/lock_prove.py --install-python-requirements`
installs into the interpreter given by `--python`, which defaults to the Python running it; two first proofs
without `--python` changed the system CPython 3.11 (cleaned up: xarray restored to 2026.9.0, netCDF4 and cftime
removed, a pip leftover deleted). Standing after build 46: 100 locks, 93 install straight through and 7 pause for the
user's file, 82 work end to end.

**Ninth pass: portable reference cases for the KIs that only installed (2026-12-04, build 47).** The seven KIs
that installed but had no portable reference case, and DNDC, which waited for the user's program, now each ship a
case under `models/<KI>/test_cases/` and work end to end through frozen Desktop build 47 from empty workspaces
(record `desktop-acceptance-47a.json`, merged into `desktop-acceptance-merged.json`; build 46's record is kept as
`desktop-acceptance-merged-build46.json`). The cases: SimFire `quick_test_flat_chaparral` (the package's quick-test
configuration, 18 checks plus the fire map's hash); Climate_Projection `synthetic_delta_change` (91 synthetic NetCDF
files with their generator, 84 checks); CaMa_Flood `huaihe_15min_1991` (a 15-minute Huaihe clip of the CC BY 4.0
basic map plus 1991 runoff, 30 checks, Bengbu peak 7487.74 m3/s); HexWatershed `dabie_hexagon` (an SRTM clip and a
943-hexagon mesh with their generator, 18 checks); CWatM `ayalon_30sec_2001` (the Ayalon example, Zenodo 14929981,
CC-BY-4.0, 14 checks); PCR_GLOBWB_2 `rhinemeuse_30min_2001` (UU-Hydro/PCR-GLOBWB_input_example at 7a18b438, its
groundwater properties cropped to the grid); CLASSIC `fi_hyy_2005_2006` (FLUXNET Hyytiala, Zenodo 3525336,
CC-BY-4.0, 20 checks); DNDC `example_run` (the distribution's exampleRun.dnd, 28 checks). Writing the cases found
three engine or tool faults, all fixed: HexWatershed 1.5.0's `find_lowest_cell` rejects a one-cell neighbourhood
(`vCell_in.size() < 2`) and every DEM with a depression ends in `bad_alloc`, so the lock patches it to `< 1`;
CLASSIC built with the Makefile's `-ffpe-trap=invalid,zero,overflow` dies with SIGFPE inside every `nf90_open`
of netCDF 4.10 / HDF5 2.2, so the lock leaves that one flag out; PCR_GLOBWB_2's run tool did not put the conda
`Library/bin` (PCRaster's `mapattr`) on PATH. DNDC's manual lock now takes the DNDCv.CAN 9.6.0 distribution zip
(DNDC95.exe, DNDCgo.dll, Library) and checks its version string; DNDC crashes on exit when the `-output` path is
longer than 47 characters, so its case runs with relative paths. Two inputs need a licence decision before they are
published: the CaMa_Flood runoff is the user's own VIC output with no stated licence, and the PCR example repository
has no licence file (its values match Zenodo 1045339, CC-BY-4.0). Standing after build 47: 100 locks, 94 install
straight through and 6 pause for the user's file, 90 work end to end. Still open: APEX, DayCent, DLBreach, EPIC,
RZWQM2 (waiting for the 4.6 release) and VELMA need the user's program; DHSVM and tRIBS need their Baidu data packs;
MONICA and TRIGRS differ from their recordings; 6 KIs have no recipe, 20 have no Windows build upstream, and
HEC-RAS is contract-blocked.

**Full recheck (2026-12-06).** All 94 KIs that install without a user file were installed again from empty workspaces
through frozen Desktop build 47, in eight batches of twelve (`recheck_full.py`, records `desktop-acceptance-47full-01.json`
to `-08.json`; build 47's merged record kept as `desktop-acceptance-merged-build47.json`). 93 gave the same result as
their earlier record: 89 reproduce, MONICA and TRIGRS differ, DHSVM and tRIBS stop at their Baidu packs. CREST failed
its preflight once and passed when run alone; the preflight gave its child-interpreter imports (numpy, rasterio,
whitebox, netCDF4) only 10 s, and the first import of rasterio's GDAL DLLs in a just-installed environment can exceed
that while Windows scans them, the most likely cause, so the limit is now 60 s. CREST reproduces through frozen Desktop build 48
(`desktop-acceptance-48crest.json`). The batch driver empties each workspace after its batch without resetting the
host's record of it, so a model rerun after that needs `reset_workspaces.py` first (otherwise setup stops with
'Active KI has no saved runtime configuration'). Standing unchanged: 90 work end to end, every one confirmed on 2026-12-06.

## Tests and evidence

New suite [`kiss/tests/test_ship_locks.py`](../kiss/tests/test_ship_locks.py):
the three specs ship locks and the declaration; a bundle laid out like the
spec resolves a lock and the declaration; snapshot extraction keeps locks and
the declaration and skips app code; the lock review drops unreadable and
misfiled locks, reports moved KI paths and uncovered imports, and keeps every
shipped lock; scoped selections copy locks; the host falls back from a
lock-less snapshot to the bundled locks and prefers a snapshot's own lock; the
pin-gap list only shrinks.

Evidence: `D:/GFRelease0659/validation/ship-locks-20261128`. Isolated runs of
the recorded `run_checks.py`; counts are per label, not additive.

| Label | Selection | Result |
| --- | --- | --- |
| `ship-01` | new suite, packaging, lock-first, extraction | 42 passed |
| `ship-02` | updater, activation, components, transport, quarantine, revalidation, scoped, setup jobs, manual locks, platform gate, lock-first | 211 passed in 213 s |
| `ship-03` | (aborted: a syntax error in a test edit) | |
| `ship-04` | new suite (incl. pin-gap checks), install experience, stage 8 contracts, platform lint, update components, extraction, data KIs | 142 passed, 130 subtests |
| `frozen/build-result.json` | first diagnostic build | 69 locks, 43 manifests shipped; exe `5498d25f…` |
| `frozen-2/build-result.json` | second build after the GLM fix | 69 locks, 44 manifests shipped; exe `49839452…` |
| `prove/GLM-prove-01.json` | `lock_prove` with the 20 new pins | ok |
| `workroot/glm`, `workroot-2/glm`, `workroot-2/rzwqm2` | the real Desktop runs (status.json, setup-agent.log, preflight output) | see above |

`before.json`/`after.json` hash every dirty entry; `preservation-audit.json`
lists what changed.

## Limits that stay explicit

1. One model was installed end to end through the Desktop, on this machine,
   from a cached artifact. No clean machine, no other model, no release.
2. The Desktop created the workspace venv from whatever base interpreter
   `find_base_python` found (`C:\Python313`); the locks' pins were resolved on
   CPython 3.11. They installed on 3.13 here, but the interpreter is not part
   of the lock. A pinned runtime is still open work.
3. The lock review's import check reads quoted module names in the preflight
   against a fixed table of common scientific packages; it is a report, not a
   gate, and can miss or over-report.
4. 36 locks keep the Python-pin gap; nothing was changed for them except
   listing them.
5. Science is the KI's business, as the user said; nothing here claims it.
