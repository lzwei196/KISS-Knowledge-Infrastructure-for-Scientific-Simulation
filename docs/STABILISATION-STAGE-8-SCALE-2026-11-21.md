# Stabilisation stage 8: scale

Date: 2026-11-21, Asia/Shanghai. Continues
[stage 7 part 2](STABILISATION-STAGE-7-HARDENING-2026-11-21.md) in
`D:/GFRelease0659/source`. Nothing was committed, pushed, built as an
executable or launched as the Desktop app; no AI provider ran; no user
workspace was touched and the pending RZWQM2 request is byte-identical.

Stage 8 of the assessment asks for two things: locks for the remaining
models in priority order, and that anything without a lock is shown as
unsupported, never "installing". This round delivers twelve more proven
Windows locks, a generator that makes package locks repeatable, and the
host-side rule that nothing is installed without a lock.

## Twelve more proven Windows locks

Priority was the models the September stress run recorded as runnable on
Windows but which no lock covered (`probe-only` in the matrix), taking first
the ones whose upstream ships a verifiable artifact. Every lock below was
proved from an empty prefix on this machine with `tools/lock_prove.py`
(`--record`), so the library now holds 21 proven Windows locks and one
manual lock (APEX), up from 9 and 1.

| Model | Kind | Pinned inputs | Product verification |
| --- | --- | --- | --- |
| Daisy | official binary archive | daisy-7.1.14 Windows zip (27.7 MB) | bytes of `daisy-bin.exe`; `-v` prints the 7.1.14 banner |
| Cell2Fire | official binary archive | fire2a/C2F-W v1.0.1 Windows zip | bytes of `Cell2Fire.exe` + four DLLs; `--help` prints `version: v1.0.1` |
| FSM2 | build from pinned commit | commit f0c86be archive, WinLibs 16.2 gfortran, the upstream `compil.sh` option set written to `src/OPTS.h` by a lock step | PE header, four gfortran DLLs beside `FSM2.exe`, stdin-EOF probe (`End of file`); not byte-reproducible, declared as such |
| WSIMOD | PyPI wheel | wsimod 0.8.1 + 9 pins | import probe prints `wsimod 0.8.1` |
| SimPEG | PyPI sdist | simpeg 0.25.2 built without isolation + 21 pins (setuptools, wheel, setuptools-scm, vcs-versioning among them) | `simpeg 0.25.2` with discretize and pymatsolver importable |
| Landlab | PyPI wheel | landlab 2.10.1 cp311 win_amd64 + 42 pins | `landlab 2.10.1`, `RasterModelGrid` importable |
| SuperflexPy | PyPI sdist | superflexpy 1.3.2 + 5 pins | `superflexpy 1.3.2`, framework unit and the HYMOD model importable |
| Pywr | PyPI wheel | pywr 1.30.0 cp311 win_amd64 + 35 pins | `pywr 1.30.0`, `pywr.core.Model` importable |
| WOFOST | PyPI wheel | pcse 6.0.12 + 18 pins | `pcse 6.0.12`, `pcse.models` importable |
| PyDeltaRCM | PyPI wheel | pyDeltaRCM 2.2.0 + 19 pins | `pyDeltaRCM 2.2.0`, `DeltaModel` importable |
| AquaCrop | PyPI wheel | aquacrop 3.0.12 + 15 pins | `aquacrop 3.0.12` |
| COSIPY | PyPI wheel | cosipymodel 2.0.2 + 66 pins | `cosipymodel 2.0.2` |

Package locks pin the distribution by URL and SHA-256 and every other member
of its resolved closure by version; the product is the importable package,
verified by a Python probe on every status read (software `lock-built`).
The three binary locks verify bytes or, for the compiled FSM2, the PE header,
runtime closure and startup probe, exactly as DSSAT does.

Attempted and not shipped: **pySTEPS** 1.20.0 has no cp311 Windows wheel and
its sdist needs Cython and a C compiler; **HydroCNHS** declares 1.2.1 but PyPI
stops at 1.2.0. LISFLOOD, pyGIMLi and SimFire need conda or SDK builds. The
build-from-source models (TRIGRS, SUMMA, CRHM, SWAT+, HexWatershed,
CAESAR-Lisflood, RHESSys, TELEMAC) are the next priority; FSM2 shows the
pattern (archive + pinned WinLibs + lock steps, no shell).

## `tools/lock_pip_package.py`: package locks from one resolver run

Most Python-only KIs are one distribution plus its closure. The new tool
turns a pip dry-run report (`pip install --dry-run --ignore-installed
--report X.json dist==ver`, made on the target interpreter and platform)
into a draft lock: a wheel becomes a `wheel` artifact; an sdist becomes an
`archive` built with `pip install --no-deps --no-build-isolation --no-index`
inside the prefix, and the tool then insists on `setuptools`/`wheel` pins
(`--extra-pins`); every other closure member becomes a `python.requirements`
pin; the product is the module, probed by printing the installed version.
The document is validated before it is written and the tool never downloads.
`tools/lock_prove.py --install-python-requirements --record` in a fresh venv
then proves and records it. Nine of this round's locks came from it.

## No lock means unsupported here

- **Status reads.** A KI that is not installed and has no proven lock for
  this host (library or host-proved workspace lock) now reads
  `No installation lock for Windows` (`ki_lock.no_lock_label`) instead of
  "Setup needed" / "Ready to set up" / "No install route", with a
  `lock_coverage` block (`covered`, `platform`, `detail`) in the status. A
  contract-blocked KI keeps its stage 1 label; a covered KI keeps its ordinary
  one. The agent's machine-status block states the missing lock as well.
- **The Setup endpoint.** `/api/setup-agent` for a new installation without
  a lock answers 409 with the explanation and the lock state, before any
  provider or job, unless the request is repair mode (`agent_mode:
  "lock-author"`, the page's only route), a verification of software already
  verified here, discovery of an existing installation, a case repair, or the
  explicit lock bypass (`agent_after_lock`). A direct agent install is still
  possible as a recorded legacy choice, `agent_mode: "direct"`; the page never
  sends it, and the tests that exercise the legacy route now say so.
- **The Setup page.** The "untick to let the agent install directly" option
  is gone. Without a lock the page shows "No lock yet", explains that GeoForge
  installs nothing without a lock and that the agent can only author a
  candidate lock which GeoForge proves and installs, and the start button
  reads "Agent authors a lock (repair mode)". The library page's button
  becomes "Author a lock with the agent".
- **The matrix.** `tools/acceptance_matrix.py` gained a `desktop` column:
  `installable` only with a proven or manual lock, otherwise
  `unsupported (no lock)` or `unsupported (contract)`. The regenerated
  [ACCEPTANCE-MATRIX.md](ACCEPTANCE-MATRIX.md) counts 22 installable Windows
  rows out of 129 (91 unsupported for want of a lock, 16 by contract).

## Tests and evidence

New suite `kiss/tests/test_stage8_scale.py`: the 409 before any provider or
job (also for `installation_only`), the explicit direct mode running, repair
mode and discovery not gated, a verified installation never gated, the status
label and coverage block, the agent prompt line, portable wording, the
generator (wheel and sdist shapes, pins excluding the product, the backend
requirement, writing and refusing to overwrite the library lock, the
one-requested-distribution rule) and, per shipped stage 8 lock, that it loads
as proven, host-installable and free of machine paths. The lock-first UI
suite drops the legacy checkbox and adds the no-lock page in both languages;
the matrix test covers the desktop column. Thirty-nine direct-route requests
in sixteen existing test files now carry `agent_mode: "direct"`; five
assertions moved to the new label; the lock-first and lock-author legacy
tests assert the 409 first.

| Label | Selection | Result |
| --- | --- | --- |
| `consolidated-01` | the stage 7 selection (73 files) plus the stage 8 suite and four more setup-route files (78 files) | 2191 passed, 44 subtests, 1 skipped (the pySTEPS lock row, since removed from the list), 1 failed: `test_real_child_process_tree_ends_after_its_request`, the environmental `tasklist` decoding failure under the runner's UTF-8 mode recorded since stage 3; untouched by this round |
| `node-01` | all 10 UI suites under Node 22 | 80 passed |

Evidence directory: `D:/GFRelease0659/validation/stage8-scale-20261121`
(`pins/` holds the pip reports, `prove/` the proof reports and logs, `cache/`
the hash-named artifacts; proof venvs were deleted after a successful proof).

## The all-models campaign, batch 1: the remaining Python KIs

After stage 8 the user asked for locks for every model, batch by batch. The
inventory of the 107 Windows rows without a lock, by declared route: 8 pip
recipes, 11 Python KIs with no manifest at all, 11 build-from-source recipes,
61 with no route (mostly native models whose upstream ships an installer or
registration-gated download), and 16 blocked by their own contract.

Batch 1 took the 19 Python KIs through the generator and the proof. Nine
hold and ship: SWMM (pyswmm 2.2.0) and PySWMM (pyswmm 2.1.0, the version the
KI declares), GemPy (2026.0.3), FloPy (3.11.0), pyGIMLi (1.6.1), HydroCNHS
(1.2.0, the newest on PyPI; the KI says 1.2.1), OGGM (1.6.3), openAMUNDSEN
(1.2.1) and MOSART (mosartwmpy 0.6.2, 92 pins). Ten cannot be locked from
PyPI on this machine, each for a stated reason: ANUGA's 3.3.2 Windows wheel
imports with an undeclared `six` dependency and then dies with an illegal CPU
instruction here; CWatM, GEOPHIRES and PorePy are not on PyPI (GitHub source
only); pyBadlands and pySTEPS ship sdists that need Cython and a C compiler;
PyAEZ and LISFLOOD need GDAL or PCRaster builds; PCR-GLOBWB needs PCRaster;
SimFire is a git commit that needs a Windows SDK. The library therefore holds
30 proven Windows locks and one manual lock; 31 of 129 Windows rows are
installable.

| Label | Selection | Result |
| --- | --- | --- |
| `locks-01` | the lock, matrix, lock-first, runner and manual-lock suites after batch 1 (8 files) | 140 passed |

## Batch 2: native models with an official Windows asset

The 61 "no route" rows are native models with no manifest at all. Upstream
release listings (GitHub and GitLab APIs, the project download pages) found a
versioned Windows asset for twelve of them; nine are proven and ship, each
pinned by URL and SHA-256 and verified by bytes, with its DLL closure and,
where the program answers without input, a startup probe:

| Model | Asset | Product and probe |
| --- | --- | --- |
| EPANET | Open Water Analytics 2.3.5 `WIN_32_64.zip` | `64bit/runepanet.exe` + `epanet2.dll`; usage banner |
| PHREEQC | USGS 3.9.0 x64 MSI, unpacked with pinned 7-Zip (never executed) | `phreeqc/phreeqc.exe` with the thermodynamic databases; byte-pinned (the program prompts on stdin and loops on EOF, so no probe) |
| Raven | raven.uwaterloo.ca v4.1 Win64 zip | `Raven.exe`; prints its banner and `Version 4.1` |
| GLM | glm-aed repository Windows binary 3.3.5, pinned to the publishing commit | `bin/glm.exe` + six DLLs; `--help` prints `Version 3.3.5` |
| SNOWPACK | WSL/SLF 3.7.0 NSIS installer, unpacked with pinned 7-Zip (never executed) | `bin/snowpack.exe` + MeteoIO and runtime DLLs; `--version` |
| MONICA | ZALF 3.7.4 win64 zip (471 files) | `bin/monica-run.exe`; `--version` |
| EF5 | HyDROS Lab v1.2.3 win64 zip | `bin/ef5.exe` (placed from `ef5_64.exe`); byte-pinned, prints nothing without a control file |
| Ribasim | Deltares v2026.2.0-rc1 Windows CLI zip (539 MB, a bundled Julia application) | `bin/ribasim.exe` + `libjulia.dll`; `--version` prints `ribasim 2026.2.0-rc1` |
| OpenGeoSys | the `ogs` 6.5.9 cp311 Windows wheel on PyPI (a package lock via the generator) | `import ogs` prints `ogs 6.5.9` |
| SHAW | USDA-ARS `Shaw303.zip` (3.0.3; arrived late at ~10 KB/s) | `shaw303.exe` placed where the KI contract looks for it; prints the SHAW banner and `Version 3.0.3` |

Two more have assets but the USGS server would not deliver them at a usable
rate during this round (PRMS 6.0.0, 83 MB, and GSFLOW 2.2.1, 122 MB); their
locks follow when the downloads complete. Not lockable as downloads: SWAN 41.51 ships an Inno Setup installer
that pinned 7-Zip cannot unpack (its source is a batch 3 build candidate);
HEC-HMS ships a 500 MB installer; DNDC, DayCent, APSIM, Delft3D, WASP,
KINEROS2 and VELMA sit behind registration forms or unversioned pages. The
remaining no-route models are Linux-first source trees and belong to batch 3
or stay unsupported.

Most of these KIs' own preflights still look for Linux names (`bin/glm`,
`bin/snowpack`, a source-built `runepanet`), so after a lock installs them
the host verdict reads software `verified-native` while the contract fails
until batch 4 repairs it. That is the honest state: the bytes are right, the
contract is not yet.

After batch 2 the library holds 39 proven Windows locks and one manual lock;
40 of 129 Windows rows are installable. Every model that could not be locked
in its batch is recorded with its reason and unblock path in
[LOCK-CAMPAIGN-DEFERRED-2026-11-21.md](LOCK-CAMPAIGN-DEFERRED-2026-11-21.md),
to be reviewed together after the batches.

| Label | Selection | Result |
| --- | --- | --- |
| `locks-02` | the same eight lock suites after batch 2 | 149 passed |

## Batch 3: build-from-source locks

Eleven Windows rows declare a build recipe. Three build with nothing but the
pinned WinLibs UCRT toolchain the DSSAT and FSM2 locks already use, and
ship:

| Model | Source | Build and verification |
| --- | --- | --- |
| TRIGRS | USGS commit 969c409 through the code.usgs.gov GitLab API archive endpoint (the web archive sits behind a bot challenge) | the upstream Makefile's serial `trg` target with gfortran substituted for every compiler variable; four runtime DLLs copied beside `src/TRIGRS/trg.exe`; accepted by PE header, closure and its `TRIGRS: Transient Rainfall Infiltration … Version 2.1.00a` banner |
| CAESAR-Lisflood | HAIL-CAESAR v1.0 tag archive | the manifest's g++ command linked `-static`, so no DLL closure; accepted by its `HAIL-CAESAR … Version` banner |
| TOPMODEL | NOAA-OWP commit 7e193d3 | the Makefile's three C sources compiled directly with `-Wl,--no-insert-timestamp` and `-ffile-prefix-map`; the build was observed byte-identical across two directories, so the product is **byte-pinned** like a download (`run_bmi.exe`, which prints nothing without a run file) |

The GitLab API URL carries the commit as a query string, which exposed a
runner bug: artifact cache and staging names were derived from the whole URL
tail and would have been illegal on Windows. `lock_install.url_filename`
now takes the URL path's last segment only; a test pins it.

The other eight build recipes need libraries or tools we have not pinned
yet and go on the deferred list with a plan each: CRHM (Boost headers and
the spdlog submodule), SWAN (Perl preprocessing of `.ftn` sources), SUMMA
(zlib/HDF5/netCDF-C/netCDF-Fortran/LAPACK first), HexWatershed (GDAL with the
MinGW C++ ABI), RAPID (PETSc), TELEMAC-MASCARET (multi-hour Fortran tree),
VIC (netCDF plus an ELF-expecting contract); WRF_Hydro is contract-blocked.

| Label | Selection | Result |
| --- | --- | --- |
| `locks-03` | the eight lock suites plus the forge and lock-author suites after batch 3 (10 files) | 188 passed |

After batch 3 (and SHAW's late arrival) the library holds 43 proven Windows
locks and one manual lock; 44 of 129 Windows rows are installable.

## Batch 4: contracts that read honestly on Windows

A lock makes the bytes right; the KI's own `preflight_check.py` still decides
the contract. Fifteen preflights were repaired at source (CRLF preserved,
Linux behaviour unchanged) in two groups:

- **The newly locked models.** GLM, SNOWPACK, TRIGRS, TOPMODEL, EF5, MONICA,
  PHREEQC, OpenGeoSys and Ribasim now resolve, on Windows, exactly the product
  their lock places (`bin/glm.exe`, `bin/snowpack.exe`, `src/TRIGRS/trg.exe`,
  `run_bmi.exe`, `bin/ef5.exe`, `bin/monica-run.exe` with `monica-parameters`
  beside it, `phreeqc/phreeqc.exe` with its databases, the `ogs.exe` console
  launcher in the environment's Scripts directory, `bin/ribasim.exe`). GLM's
  `VERSION` file, which only a source build produces, is no longer critical on
  Windows because `--version` answers for it; EF5's `ldd` library walk is
  skipped for the static Windows executable.
- **Windows programs whose contracts assumed Wine, `ldd` or ELF.** RZWQM2,
  APEX, EPIC and DLBreach run the Windows program natively on Windows and
  through Wine elsewhere; RZWQM2, LDNDC and OpenHydroQual record that a PE's
  imports are resolved by the loader instead of running `ldd`; LDNDC and
  OpenHydroQual look for `.exe` products. RZWQM2 no longer demands the Linux
  binary that ships inside its template directory. All six leave the
  contract-blocked set; the Windows products themselves still need locks
  (RZWQM2 and APEX are manual-lock candidates, see the deferred list).

Ten models have no Windows build upstream at all (CTSM, COAWST, Elmer/Ice,
ISSM, MOM6, Noah-MP, PFLOTRAN, WRF-Hydro, Icepack, mizuRoute). Repairing their
preflights to stop mentioning Linux would only pretend, so the library now
declares them: `kiss/platform_support.yaml` lists each with its reason,
`ki_platform_lint.declared_unsupported` turns it into a blocking
`declared-unsupported` finding that outranks recorded passes, and `explain()`
says so in one sentence. Removing an entry restores the ordinary reading.

HEC-RAS stays contract-blocked for now: its preflight is built around a
Wine-staged Linux layout and needs a redesign together with its lock
(deferred list). EPANET's preflight is pinned by the host's own maintenance
module (`ki_maintenance_epanet`), so its Windows path is a change to that
module, not to the KI, and is deferred with it.

A consequence to know: the Desktop binds its catalogue to the KI bytes it
first saw. On a machine that already enrolled these fifteen KIs, the next
start reports them as changed until the updated library is adopted through
the ordinary KI update (publication acceptance), exactly as any KI edit would.

| Label | Selection | Result |
| --- | --- | --- |
| `contracts-01` | contracts, lint, matrix, gate, portability, lock, verdict, guard and snapshot suites (19 files) | 459 passed, 4 subtests |

## After the review: PRMS and GSFLOW

The deferred list was reviewed with the user on 2026-11-21 (groups: still
arriving, buildable with the pinned toolchain, needs a dependency stack,
registration-gated, upstream defect, host-module contract work). The two
"still arriving" rows closed first.

- **PRMS 6.0.0** (`kiss/locks/PRMS/windows-x86_64.yaml`): the official USGS
  archive (`prms_6.0.0.zip`, 83 MB) extracted with one component stripped;
  product `bin/prms.exe`, byte-recorded, probed without arguments and expected
  to print `read_control: Couldn't open control`, which is the same start-up
  line the KI preflight accepts. The preflight now resolves
  `KISSPATH_BINARIES/PRMS/bin/prms.exe` on Windows and records the executable
  as a Windows PE instead of running `ldd` (Linux keeps the source-built
  `prms_hpc` and the `ldd` check).
- **GSFLOW 2.3.0** (`kiss/locks/GSFLOW/windows-x86_64.yaml`): the USGS page
  lists 2.2.1 and 2.3.0; 2.3.0 is the release closest to the KI's 2.3.x
  contract, so it replaced the 2.2.1 archive batch 2 had started to fetch.
  Product `bin/gsflow.exe` (the MODSIM coupling DLLs ship beside it), probed
  without arguments and expected to print `PRMS Control File must be specified
  on the command line`; the recorded probe output has the prefix redacted to
  `$PREFIX`. The preflight resolves `KISSPATH_BINARIES/GSFLOW/bin/gsflow.exe`
  on Windows and keeps the unshipped `autotest/gsflow` path for Linux.
- **The slow mirror.** `water.usgs.gov` serves about 10 KB/s per connection
  but answers byte-range requests (206), so each archive was fetched as 16
  parallel ranges and joined, then verified by SHA-256 and a full zip test.
  Two downloads writing the same file in batch 2 had corrupted the first
  GSFLOW copy (same size, different hash, one bad member); the lesson is one
  writer per file, and `zipfile.testzip()` before hashing anything into the
  cache.

Coverage: 45 proven + 1 manual Windows lock; 46 of 129 Windows rows
installable, 72 unsupported (no lock), 11 unsupported (contract). The matrix
was regenerated with the 2026-09-07 stress snapshot as before.

| Label | Selection | Result |
| --- | --- | --- |
| `locks-04` | the contracts-01 selection (19 files) with PRMS and GSFLOW in the contract tests and the two new locks in the shipped-lock sweep | 469 passed, 0 failed (73.7 s) |

## Batch 5: the buildable deferred models

The user chose the review's "buildable" group for batch 5: CWatM, GEOPHIRES,
PorePy, pySTEPS, pyBadlands and SimFire. Four are proven; two moved to other
groups with evidence.

- **PorePy 1.12** (`kiss/locks/PorePy/windows-x86_64.yaml`) and **GEOPHIRES-X
  3.11.25** (`kiss/locks/GEOPHIRES/windows-x86_64.yaml`): neither is on PyPI,
  so the pip dry-run report was taken from the tagged GitHub archive
  (`archive/<commit>.zip`; the GEOPHIRES repository now lives at
  NatLabRockies/GEOPHIRES-X and its tag is annotated, so the commit was read
  through the tag object). `tools/lock_pip_package.py` turned each report into
  an archive lock with a no-isolation `pip install` step and the full closure
  pinned (34 and 49 pins).
- **pySTEPS 1.20.0** (`kiss/locks/pySTEPS/windows-x86_64.yaml`): the sdist's
  two Cython extensions are compiled with the pinned WinLibs GCC as a
  `mingw32` setuptools build. A `$PYTHON -c` step writes `setup.cfg` (`[build]
  compiler = mingw32`) and adds `-DMS_WIN64` to the compile flags (without it
  the CPython headers describe 32-bit pointers under MinGW and Cython's
  size check fails) and `-static` to the link flags (OpenMP and the GCC
  runtimes are linked in, so no `libgomp-1.dll` has to travel). Cython,
  setuptools and wheel are pinned as build inputs.
- **pyBadlands** (`kiss/locks/pyBadlands/windows-x86_64.yaml`): badlands 2.3.1
  is a meson-python project with Fortran 90 and C kernels wrapped by f2py. Its
  `meson.build` shells out to `make`, which the lock provides by copying
  `mingw32-make.exe` to `make.exe` inside the unpacked toolchain; the build
  runs with `CC/FC/CXX` set, `CFLAGS=-DMS_WIN64` and `LDFLAGS=-static
  -lquadmath` (libgfortran's quadmath references resolve inside meson's link
  group). badlands imports `meshplex`; PyPI's meshplex 0.14+ is proprietary
  (a MeshPro licence check), so the open-source kinnala fork (commit 09f25dc1,
  meshplex 0.13.3) is a second pinned archive installed first. The closure is
  numpy 1.26 (the preflight demands numpy<2) plus the meson, meson-python,
  ninja, setuptools and wheel build backends.
- **Preflights**: PorePy and pyBadlands defaulted to an unshipped engine venv;
  on Windows they now default to `KISSPATH_PYTHON_ENV/Scripts/python.exe`
  (`$POREPY_PYTHON` / `$PYBADLANDS_PYTHON` still override). GEOPHIRES already
  falls back to the HydroCraft interpreter when the package imports there, and
  pySTEPS only mentions its POSIX site-packages path in a fix message, so both
  are unchanged.
- **CWatM** is not buildable with pip on Windows: its preflight imports
  `osgeo.gdal` as a critical check and GDAL still has no Windows wheel, and
  it loads the routing library as a `.so` through `LD_PRELOAD`. It moved to
  the conda group with a preflight repair noted.
- **SimFire** needs its own interpreter: upstream pins CPython `<3.10`, and on
  3.11 (`--ignore-requires-python`) the closure needs `scikit-image<0.20` and
  `noise`, which have no cp311 wheels (noise builds with the mingw32 recipe
  above, scikit-image 0.19 does not), while pyproj falls to an sdist. The
  deferred list carries the plan: a NuGet CPython 3.10 interpreter lock (the
  ESMF pattern), noise built by the lock, the documented `sprites.py`
  wurlitzer patch as a lock step, and a preflight repair.

Coverage: 49 proven + 1 manual Windows lock; 50 of 129 Windows rows
installable, 68 unsupported (no lock), 11 unsupported (contract).

| Label | Selection | Result |
| --- | --- | --- |
| `locks-05` | the contracts-01 selection (19 files) with PorePy and pyBadlands in the contract tests and the four new locks in the shipped-lock sweep | 477 passed, 0 failed (69.3 s) |

## Batch 6: dependency stacks

The review's third group: models whose Windows build needs a library stack
pip and the WinLibs toolchain alone do not provide. Ten locks are proven; the
user also asked that the remaining models be solved one by one afterwards.

- **Conda-environment locks** (`LISFLOOD`, `PCR_GLOBWB_2`, `PyAEZ`, `CWatM`):
  PCRaster and GDAL have no Windows wheels, so each runtime is a conda-forge
  environment resolved once with micromamba and pinned package by package (the
  ESMF pattern; `make_conda_lock.py` in the evidence directory generates them).
  Lessons that are now in the generator: the `@EXPLICIT` list must follow the
  resolver's link order (alphabetical order linked `bokeh` before `python` and
  micromamba failed on a missing `Scripts` directory); `pip install` into the
  environment must run `$PREFIX/env/python.exe`, not `$PYTHON`; probes run
  with `-I`, so a source tree run in place (CWatM) gets a `.pth` file instead of
  `PYTHONPATH`; lisflood-model's `setup.py` probes a POSIX `gdal-config` whose
  result it never uses (patched in the prefix), pip installs its plain
  `scripts=` entry without a launcher (wrapped with pip's own distlib
  `ScriptMaker` after rewriting the shebang to `#!python`), and its
  `__init__` looks for `VERSION` two directories up, which on Windows is
  `env/Lib` (copied there). PCR-GLOBWB's repository carries sample paths longer
  than Windows allows, so archive artifacts gained `only:` (`ki_lock`,
  `lock_install.extract`), a list of post-strip member paths to keep.
- **WinLibs build locks**: `SWAN` 41.51's `platform.pl`/`switch.pl` are plain
  text transforms, ported to `$PYTHON` steps (no Perl pinned); swan.exe prints
  nothing to the console, so the lock's Python probe runs it in a temporary
  directory and reads `PRINT`/`Errfile`. `CRHM` compiles exactly the Makefile's
  `*_OBJS` lists (the unlisted hype and `*_old` sources do not compile) against
  the Boost 1.73 headers and the spdlog submodule commit, both pinned as
  separate archives.
- **Pinned MSYS2 UCRT64 package sets** (`SUMMA`, `VIC`, `CaMa_Flood`,
  `HexWatershed`): repo.msys2.org keeps every package version, so a closure
  resolved from `ucrt64.db` (`msys2_closure.py`) is durable; the packages become
  lock artifacts unpacked by the pinned 7-Zip (zst → tar → files), and a
  pure-Python PE import walk copies each executable's DLL closure beside it.
  The Fortran set (51 packages, 134 MB: gcc-fortran 16.2.0, netcdf-fortran
  4.6.4, netcdf 4.10.1, hdf5 2.2.0, lapack, openblas) replaces the recorded
  multi-hour source build of zlib/HDF5/netCDF; the C++ set (168 packages,
  432 MB: gdal 3.13.3, netcdf-cxx) gives HexWatershed a GDAL with the same C++
  ABI as its compiler. SUMMA reproduces `build/Makefile`'s compile groups
  without make (`--version` prints v3.0.0). VIC's lock builds the three
  executables its preflight requires under one prefix: the classic driver
  (four POSIX facilities MinGW lacks are supplied by force-included shim
  headers: `getpwuid`, `backtrace`, `gethostname`, a `strptime` restricted to
  the `%Y-%m-%d` format VIC passes), the Lohmann routing program and
  CaMa-Flood v4.20; `CaMa_Flood` gets the same build in its own prefix.
  HexWatershed 1.5.0 calls `read_hexagon_polygon_netcdf`, which the source
  never declares or defines, so a force-included stub reports that input path
  unavailable, and `-fpermissive` accepts GDAL 3's const spatial reference.
- **Preflights** repaired for Windows (CRLF kept): LISFLOOD (lock product
  `env/Scripts/lisflood.exe`), PCR_GLOBWB_2 (interpreter and model directory),
  PyAEZ (the GDAL wrapper is the interpreter itself; source under the prefix),
  CWatM (repository under the prefix, `t5.dll`), VIC (routing and CaMa paths
  under the VIC prefix, plus a `kiss.windows.yaml` so the legacy ELF manifest no
  longer decides), HexWatershed (lock product first), CaMa_Flood (`MAIN_cmf.exe`,
  and the start-up probe no longer needs `/tmp`). SWAN's run tool defaults to
  the lock's `swan.exe`.
- **Still deferred, with what changed**: mizuRoute 3.1.1 needs ParallelIO and
  mpi-serial before its compile (SUMMA's preflight requires mizuRoute, so SUMMA
  is installable software whose contract is not yet satisfiable); SUMMA's
  `case_study/base_settings` comes from the unversioned test-case bundle;
  RAPID needs PETSc; TELEMAC stays a forge candidate.

Coverage: 59 proven + 1 manual Windows lock; 60 of 129 Windows rows
installable, 58 unsupported (no lock), 11 unsupported (contract).

| Label | Selection | Result |
| --- | --- | --- |
| `locks-06` | the contracts-01 selection (19 files) with the seven repaired preflights in the contract tests, the ten new locks in the shipped-lock sweep and the archive `only:` filter tests | 503 passed, 0 failed (86.5 s) |

## One by one after batch 6, pass 1

The user asked that the models still without a lock be solved one at a time.
This pass took the ones the batch-6 toolchains had just made approachable.

- **ANUGA** (`kiss/locks/ANUGA/windows-x86_64.yaml`, proven): the KI declares
  anuga 3.3.2, whose official cp311 Windows wheel dies with an illegal CPU
  instruction on this machine (batch 1). PyPI now carries 4.2.0 with cp311
  Windows wheels; it imports and constructs a `Domain` here, and the KI
  preflight checks the import rather than the version, so the lock pins 4.2.0
  (wheel + 8-package closure) and says why in its provenance.
- **DNDC** (`kiss/locks/DNDC/windows-x86_64.yaml`, manual): DNDC95.exe comes
  from an unversioned UNH download page, so the stage 6 manual route applies:
  the user supplies the file, the host checks it is a PE executable of
  plausible size and records its bytes. The preflight now resolves the lock's
  product on Windows and records a native runtime instead of requiring Wine.
- **RAPID**: MSYS2 does ship PETSc 3.26.1 (including a serial `dso` flavour),
  so the whole stack is pinnable and the 42 RAPID sources compile against it,
  but RAPID targets PETSc 3.13.6 and the 3.26 Fortran interfaces reject it
  (`VecGetArrayF90` is gone; `MatSetValues` rank mismatches). The remaining
  route is a pinned-source PETSc 3.13.6 build, recorded on the deferred list.
- **mizuRoute**: version 3.1.1 hard-requires ParallelIO 2 and MPI, which the
  release archive does not carry (git externals), and PIO's build runs a Perl
  generator. Microsoft's MS-MPI runtime turns out to be unpackable from
  `msmpisetup.exe` with the pinned 7-Zip, so an MPI route is possible later;
  the model stays deferred with that plan. SUMMA's contract keeps depending on
  it.
- **SimFire**: both interpreter routes were tried. CPython 3.10 (the official
  NuGet 3.10.11 package stages cleanly) resolves the closure with only `noise`
  and `svglib` from source, and `noise` builds with the mingw32 recipe;
  CPython 3.11 additionally needs scikit-image 0.19.3 from source (pythran).
  Neither can pass the KI preflight: its critical `zarr>=3` check is
  unsatisfiable because simfire's own dependency `geotiff<0.3` pins
  `zarr<2.13`. That is a contract conflict for the KI author (new reason
  vocabulary), not an installation problem.

Coverage: 60 proven + 2 manual Windows locks; 62 of 129 Windows rows
installable, 56 unsupported (no lock), 11 unsupported (contract).

| Label | Selection | Result |
| --- | --- | --- |
| `locks-07` | the contracts-01 selection (19 files) with DNDC in the contract tests and ANUGA/DNDC in the shipped-lock sweep | 507 passed, 0 failed (101.1 s) |

## One by one after batch 6, pass 2

- **KINEROS2** (`kiss/locks/KINEROS2/windows-x86_64.yaml`, proven): the KI's
  pinned ARS-SWRC/KINEROS2 commit carries the official USDA-ARS Windows build
  `x64/k2_x64.exe`, which the KI had already cross-checked against its Linux
  gfortran build. The lock installs the pinned archive and byte-pins that
  executable; `tools/_k2lib.py` resolves it on Windows and the preflight
  accepts a PE header there instead of an ELF one.
- **RZWQM2**, **DayCent**, **VELMA** (manual locks, stage 6 route): the user
  supplies `RZWQMrelease.exe`, the two DayCent programs (`DDcentEVI_rev491.exe`,
  `DDlist100_rev491.exe`) or `JVelma.jar`; the host checks each structurally
  and records its bytes. VELMA's lock also pins the Eclipse Temurin 17 JRE for
  Windows (GitHub release asset with its published checksum) and writes
  `run_velma_headless.cmd`, the Windows twin of the Linux launcher the KI's run
  tool calls. The three preflights resolve the lock products on Windows, and
  VELMA's run tool defaults to the new launcher.
- **APSIM, Delft3D, WASP, HEC_HMS**: each needs the user to supply a zip of an
  installed program directory (the installers are registration-gated or not
  unpackable), and each preflight is built around a Linux launcher, Wine or a
  Jython engine script. The deferred list now carries the exact manual-lock
  shape (`accept.contains` on the key executable) and the contract change for
  each; the WASP and HEC-HMS changes are redesigns of the engine run tools, so
  they are left for the KI author's decision rather than done as path swaps.

Coverage: 61 proven + 5 manual Windows locks; 66 of 129 Windows rows
installable, 52 unsupported (no lock), 11 unsupported (contract).

| Label | Selection | Result |
| --- | --- | --- |
| `locks-08` | the contracts-01 selection (19 files) with DayCent, KINEROS2 and VELMA in the contract tests and the four new locks in the shipped-lock sweep | 517 passed, 0 failed (256.2 s) |

The preservation audit after `locks-08` listed twelve entries outside this
session's intended set; the concurrent RZWQM2 Windows-contract session (same
checkout) then handed over and named them (`kiss/kiss_cli/manifest.py`,
`kiss/manifests/RZWQM2.yaml`, `models/RZWQM2/*`, its test and report), so the
audit now lists them as that session's files. That session also found a
pre-existing failure of this session's making: `test_install_experience`
requires a KI's `kiss.windows.yaml` to equal its copy in `kiss/manifests/`,
and batch 6 had added `models/VIC/kiss.windows.yaml` without mirroring it over
the old ELF `kiss/manifests/VIC.yaml`. The mirror is in place and the
install-experience suite is part of `locks-09` below. With RZWQM2's recipe the
Windows contract column reads 44 declared.

| Label | Selection | Result |
| --- | --- | --- |
| `locks-09` | the `locks-08` selection plus `test_install_experience.py` | 654 passed, 0 failed (417.4 s) |

## One by one after batch 6, pass 3: the engine-tool redesigns

The user asked for the WASP and HEC-HMS redesigns to be done rather than
left to the KI authors. Both turned out to have a public, installer-free
distribution, so neither needs a user-supplied zip.

- **HEC_HMS** (`kiss/locks/HEC_HMS/windows-x86_64.yaml`, proven): USACE
  publishes HEC-HMS 4.14 as a portable Windows zip (hec-downloads GitHub
  release 1.0.47, 254 MB, no installer, no registration). The lock extracts
  it as `HEC-HMS-4.14/` with its bundled JRE, `hms.jar` and native libraries,
  and a step writes `run_hms_headless.cmd` beside it: the Windows twin of the
  Linux `run_hms_headless.sh` (the package's own JVM arguments, class path and
  native paths, with the JRE by absolute path so the caller's working
  directory is kept; the package's `HEC-HMS.cmd` only runs from its own
  folder). The product is the package's `java.exe`, byte-pinned; the recorded
  probe runs the KI's Jython smoke (`from hms.model import Project`) through
  the launcher and saw `HMS_JYTHON_OK`. On Windows the preflight and
  `tools/run_hms_engine.py` default to
  `KISSPATH_BINARIES/HEC_HMS/run_hms_headless.cmd` and check
  `jre/bin/java.exe` and `bin/javaHeclib.dll`; against the proven prefix the
  preflight passes 29 of 29.
- **WASP** (`kiss/locks/WASP/windows-x86_64.yaml`, proven): EPA's public
  `wasp-version-8.5.0.zip` (594 MB, epa.gov) holds the installed
  `USEPA-WASP8` tree, with `waspccli.exe`, `wasptool.exe`, `BMD2_Extract.exe`,
  their Qt and Fortran runtime DLLs and `components.xml`, so the
  registration-gated installer is not needed. The lock extracts `wasp/` and
  `components.xml` to `WASP8/` under the prefix, the tree the Linux route
  keeps at `drive_c/WASP8` inside its Wine prefix. The redesign: on Windows
  the preflight, `tools/run_wasp_engine.py` and `tools/wasp_wif_api.py` take
  the engine root `KISSPATH_BINARIES/WASP/WASP8` (or `WASP_ENGINE_ROOT`) and
  start the three EPA programs directly, with no Wine, no `WINEPREFIX` and no
  `/proc` session clean-up (the process handle is enough); the Linux Wine
  route is unchanged. `waspccli.exe` is byte-pinned with its usage line as the
  probe, and `wasptool.exe` is probed the same way. Against the proven prefix
  the preflight's engine block passes: engine start, `BMD2_Extract` present,
  and the `wasptool` API probe (PLOADWIF on the KI's SteadyState template +
  GNUMSEG, 10 segments). No scientific run was made; the engine was started
  only as the preflight's probes start it.
- Two observations outside this pass: the WASP preflight's `DB launcher`
  warning (`run_wasp.sh` under the engine root) is a non-critical Linux
  artefact the KI's tools do not use, and two WASP tools
  (`build_wasp_weather_from_source.py`, `parse_wasp_engine_output.py`) fail
  their compile check here with `No module named 'ki_tools_common'`, a host
  environment matter shared by every KI that imports that package.
- Still deferred: APSIM and Delft3D (registration-gated; their manual-lock
  shape and contract changes stay in the deferred list), RAPID, mizuRoute,
  SUMMA (contract), SimFire, TELEMAC, the HEC_RAS and EPANET contracts, and
  the Linux-first trees.

Coverage: 63 proven + 5 manual Windows locks; 68 of 129 Windows rows
installable, 50 unsupported (no lock), 11 unsupported (contract).

| Label | Selection | Result |
| --- | --- | --- |
| `locks-10` | the `locks-09` selection with HEC_HMS and WASP in the contract tests and the two new locks in the shipped-lock sweep | 526 passed + 134 subtests, 0 failed (433.6 s) |

## Limits that stay explicit

1. `kiss init` (the CLI) still runs the manifest recipe when no lock exists;
   only the Desktop refuses. Gating the CLI touches twelve CLI test files and
   is a separate increment.
2. A package lock pins the distribution's bytes and every pin's version, not
   every pin's bytes; the host records what it imported (`lock-built`), not
   `verified-native`.
3. The matrix's `desktop` column reads lock files only; the Desktop also
   accepts a workspace lock the agent authored and the host proved, which the
   matrix cannot see.
4. Science stays `untested` everywhere; nothing is committed or built.
