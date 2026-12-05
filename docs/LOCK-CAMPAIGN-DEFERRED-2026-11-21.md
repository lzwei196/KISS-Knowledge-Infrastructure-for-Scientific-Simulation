# Lock campaign: deferred models

Started 2026-11-21 during the all-models lock campaign (see
[STABILISATION-STAGE-8-SCALE-2026-11-21.md](STABILISATION-STAGE-8-SCALE-2026-11-21.md)).
Every model that could not be given a proven Windows lock in its batch is
listed here with the reason observed on this machine and what would unblock
it. The list is reviewed together after the batches; nothing on it is
abandoned, and nothing on it is shown as installable until a lock is proven.

Reasons use a fixed vocabulary so the list can be sorted later:

- `no-pypi`: the KI is Python but its distribution is not on PyPI (source on
  GitHub only) — candidate for an archive + `pip install` lock.
- `needs-compiler`: only an sdist exists and it needs Cython or a C compiler —
  candidate for a build lock with the pinned WinLibs toolchain, or a wheel
  we forge ourselves.
- `needs-conda-stack`: depends on GDAL, PCRaster or similar that pip cannot
  provide on Windows — candidate for a conda-environment lock like ESMF.
- `broken-upstream-wheel`: the published Windows wheel does not run here.
- `installer-only`: upstream ships an installer our pinned 7-Zip cannot
  unpack (Inno Setup, InstallAnywhere) — candidate for a build lock from
  source or a manual lock that asks the user for the installed files.
- `registration`: the download sits behind a form, licence or unversioned
  page — candidate for a manual lock (stage 6 route, like APEX).
- `linux-first-source`: a source tree with no Windows build path yet —
  batch 3 if a WinLibs build is plausible, else stays unsupported.
- `slow-mirror`: the asset exists; the server did not deliver it in time.
- `needs-dependency-build`: the source builds with the pinned WinLibs
  toolchain but first needs libraries we have not pinned yet (NetCDF/HDF5,
  GDAL, Boost headers, PETSc) — a lock with several toolchain archives and
  build steps, done one model at a time.
- `needs-perl`: the upstream build preprocesses its sources with Perl
  scripts — candidate for pinning a portable Perl in the toolchain.
- `unversioned-data`: the KI contract needs data files upstream publishes only
  at an unversioned URL (no release asset to pin) — the lock installs the
  software; the data stays a user-supplied input until upstream versions it.
- `contract-conflict`: the KI's own preflight demands something the model's
  declared dependencies forbid; no lock that honours upstream's bounds can pass
  it, so the KI author has to resolve the contract first.
- `needs-interpreter-lock`: upstream pins a CPython minor version the
  HydroCraft runtime does not provide (or its closure has wheels only for
  such a version) — candidate for a lock that carries its own interpreter
  (`python.interpreter`, the ESMF pattern) and rebinds the workspace runtime.

| Model | Batch | Reason | Detail | Unblock |
| --- | --- | --- | --- | --- |
| SimFire | 1, 5, 7 | contract-conflict | tried on CPython 3.10 (NuGet 3.10.11 stages fine; closure resolves with only `noise` and `svglib` from source, and `noise` builds with the mingw32 recipe) and 3.11 (`scikit-image<0.20` needs pythran and a source build): in both the KI preflight's critical `zarr>=3` check (`zarr.core.chunk_grids.RegularChunkGrid`) is unsatisfiable, because simfire 2.0.1's dependency `geotiff<0.3` pins `zarr<2.13`; the Linux venv the KI was authored on must have overridden that pin | KI author: drop or relax the zarr 3 check, or replace geotiff; then a CPython 3.11 lock (noise built in-lock, the documented `sprites.py` patch step) is straightforward. Previous detail: upstream 2.0.1 pins `>=3.9,<3.10`; on CPython 3.11 (`--ignore-requires-python`) its closure needs `scikit-image<0.20` and `noise 1.2.2`, which have no cp311 wheels, and `pyproj` falls to an sdist; `noise` builds with the proven mingw32 recipe, scikit-image 0.19 does not; the preflight also hard-codes an unshipped venv, POSIX site-packages and a live LFPS network check | interpreter lock on NuGet CPython 3.10 (cp310 wheels exist for the whole closure except `noise`, which the lock builds with WinLibs GCC) plus the documented `sprites.py` wurlitzer patch as a lock step; preflight repair alongside |
| APSIM | 2, 8 | registration | registration.apsim.info gates the installer; the preflight expects a source build (`KISSPATH_KI_ROOT/APSIM/source/repo/bin/Release/net8.0/apsim`) and a `dotnet` runtime under `KISSPATH_HOME/.dotnet`; a from-source lock would need the whole NuGet closure pinned | manual lock accepting a zip of the installed APSIM directory (`accept.contains: [bin/Models.exe]`), `APSIM_BINARY` → `KISSPATH_BINARIES/APSIM/bin/Models.exe` on Windows, and the `dotnet --list-runtimes` check replaced by the bundled runtime check |
| Delft3D | 2, 8 | registration | Deltares' portal gates the Windows release; the preflight expects a Linux `d_hydro` built from the FLOW2D3D source | manual lock accepting a zip of the installed Delft3D 4 `x64` tree (`accept.contains: [dflow2d3d/bin/d_hydro.exe]`), `D_HYDRO` → `KISSPATH_BINARIES/Delft3D/x64/dflow2d3d/bin/d_hydro.exe` on Windows |
| RAPID | 3, 6, 7 | needs-dependency-build | MSYS2 UCRT64 does ship PETSc (3.26.1, with a serial `dso` flavour, 227 MB) and the source compiles up to the API: RAPID's `rapid_install_prereqs.sh` pins PETSc 3.13.6, and against 3.26 the Fortran interfaces reject it (`VecGetArrayF90`/`VecRestoreArrayF90` gone, rank mismatches in `MatSetValues` calls) | a pinned-source PETSc 3.13.6 build with the MSYS2 gfortran (configure needs Python, no MPI: `--with-mpi=0`), then the RAPID compile already scripted; or upstream RAPID on a current PETSc |
| mizuRoute | 6, 7 | needs-dependency-build | ESCOMP mizuRoute 3.1.1 (the KI's version) hard-requires ParallelIO 2 (`-DPIO2`, `pio_utils.f90`) and MPI; the release archive carries neither (they are git-fleximod externals under `libraries/`), PIO2's build runs its `genf90` Perl generator, and MSYS2's `msmpi` package provides only import libraries (the runtime `msmpi.dll` is in Microsoft's redistributable, which the pinned 7-Zip can unpack from `msmpisetup.exe`); it also stays declared unsupported; SUMMA's preflight requires it critically | pin NCAR ParallelIO + CIME mpi-serial sources, port `genf90` or pin a Perl, build PIO with the MSYS2 CMake, then the Makefile compile; undeclare mizuRoute; preflight `ldd` repair |
| SUMMA (contract) | 6 | unversioned-data | the lock is proven (bin/summa.exe), but the preflight also needs mizuRoute (above) and `case_study/base_settings` (Noah-MP TBL files and localParamInfo/basinParamInfo from the SUMMA test cases, distributed only at an unversioned ral.ucar.edu URL) | mizuRoute lock; pin the test-case settings once upstream versions them, or carry them as a manual artifact |
| TELEMAC_MASCARET | 3 | needs-dependency-build | large Fortran/CMake tree (homere_telemac2d) with METIS and MPI options; multi-hour build | forge candidate once a build has been observed on this toolchain |
| HEC_RAS (contract) | 4 | installer-only | the preflight is built around a Wine-staged Linux layout (`drive_c`, `WINEPREFIX`) and the 500 MB installer | redesign the preflight for a native Windows install together with a manual lock for the installed program directory |
| EPANET (contract) | 4 | linux-first-source | the preflight expects a source-built `runepanet` and `libepanet2.so`; its bytes are pinned by the host's `ki_maintenance_epanet` module, so the Windows path goes through that module | extend `ki_maintenance_epanet` with the official 2.3.5 `64bit/runepanet.exe` + `epanet2.dll` layout the lock installs |

Resolved after the review (2026-11-21): PRMS (6.0.0) and GSFLOW (2.3.0, the
release closest to the KI's 2.3.x contract; the page also lists 2.2.1) now
have proven locks. The USGS server caps each connection at about 10 KB/s but
honours byte ranges, so the archives were fetched as 16 parallel ranges and
joined; both preflights resolve the locked `bin/*.exe` on Windows.

Batch 5 (2026-11-21, the review's "buildable" group) locked PorePy 1.12
and GEOPHIRES-X 3.11.25 from their tagged GitHub archives (the GEOPHIRES
repository moved to NatLabRockies/GEOPHIRES-X), and pySTEPS 1.20.0 and
badlands 2.3.1 as WinLibs build locks (Cython and f2py/meson extensions
compiled as mingw32 builds against the CPython 3.11 headers). CWatM and
SimFire were re-sorted above with what the attempt showed.

Batch 6 (2026-11-22, the review's "dependency stacks" group) locked ten models.
Conda-environment locks (ESMF pattern, every conda-forge package pinned):
LISFLOOD (lisflood-model 5.0.0 with PCRaster 4.4.3 and GDAL), PCR_GLOBWB_2
(PCRaster + the develop model source), PyAEZ (GDAL + the v2.2 source) and
CWatM (GDAL + the develop commit with its t5.dll). WinLibs build locks: SWAN
41.51 (Perl steps ported to Python) and CRHM (Boost 1.73 headers + spdlog).
A new pattern, the pinned MSYS2 UCRT64 package set (repo.msys2.org keeps
every version; gcc-fortran 16.2.0, netcdf-fortran 4.6.4, hdf5, lapack,
openblas; gdal 3.13.3 + netcdf-cxx for C++), gave SUMMA v3.0.0, VIC 5.1.0 (with
the Lohmann routing and CaMa-Flood v4.20 in one prefix), CaMa_Flood v4.20 and
HexWatershed 1.5.0. RAPID, TELEMAC and mizuRoute remain above with what the
new toolchain changes for them.

Pass 3 (2026-11-23): HEC_HMS and WASP are proven locks and leave this list.
Both have a public installer-free distribution that the earlier passes had
not found: the USACE HEC-HMS 4.14 portable zip (hec-downloads GitHub
release) and EPA's `wasp-version-8.5.0.zip`, which holds the installed
`USEPA-WASP8` tree. The lock writes HEC-HMS's `run_hms_headless.cmd`; the
WASP preflight and engine tools run `waspccli.exe`, `wasptool.exe` and
`BMD2_Extract.exe` natively on Windows from `KISSPATH_BINARIES/WASP/WASP8`
(no Wine). APSIM and Delft3D remain the registration-gated pair above.

Pass 2 (2026-11-22): KINEROS2 is a proven lock (the pinned ARS-SWRC/KINEROS2
repository ships the official Windows `x64/k2_x64.exe`, so no build and no
user file). RZWQM2 (`RZWQMrelease.exe`), DayCent (`DDcentEVI_rev491.exe` +
`DDlist100_rev491.exe`) and VELMA (`JVelma.jar` with a pinned Temurin 17 JRE
and a `.cmd` launcher) have manual locks and Windows preflight branches. The
four installer-gated models above now carry the exact manual-lock shape and
the contract change each needs.

One by one after batch 6 (2026-11-22, pass 1): ANUGA is locked (the 4.2.0
Windows wheel imports and builds a Domain here; the KI's 3.3.2 wheel dies
with an illegal instruction, and the preflight checks the import, not the
version). DNDC has a manual lock (DNDC95.exe supplied by the user, PE check,
native run instead of Wine). RAPID, mizuRoute and SimFire were re-examined
with the new toolchains and are re-sorted above with what was found.

Linux-first source trees among the no-route models, to be sorted into batch
3 or left unsupported after a look at each build system: ADCIRC, Amanzi_ATS,
BIOME_BGC, CISM, CLASSIC, CREST, CaMa_Flood, DART, DHSVM, DuMux,
DualSPHysics, ELM, ELMFIRE, FATES, ForeFire, GEOtop, GIFMod, GR4J (an R
package; needs R), GSFLOW/PRMS sources, GeoClaw, HydroTrend, LPJ_GUESS, LPJmL,
Lohmann_Routing, OpenFOAM, PIHM, PISM, ParFlow, QUINCY, ROMS, SFINCS, VELMA,
WRF, dfnWorks, mHM, tRIBS, wflow (Julia). Data KIs with no software to
install: Agrometeo_Quebec_Observations, HYDAT_Observations,
Climate_Projection, BMI, PyMT.

Batch 4 settled the 16 contract-blocked KIs: RZWQM2, APEX, EPIC, DLBreach,
LDNDC and OpenHydroQual had their preflights repaired for native Windows;
CLM5/CTSM, COAWST, Elmer_Ice, ISSM, MOM6, Noah_MP, PFLOTRAN, WRF_Hydro,
icepack and mizuRoute are declared unsupported on Windows in
`kiss/platform_support.yaml` (no Windows build exists upstream); HEC_RAS and
EPANET's contracts are deferred above.

## Python pins incomplete (found 2026-11-28, first real Desktop install)

The first installation run through the frozen Desktop itself (GLM, from its
proven lock, see [SHIP-LOCKS-2026-11-28.md](SHIP-LOCKS-2026-11-28.md))
installed the pinned `glm.exe` byte-exact and then failed the KI preflight on
`import matplotlib`: the lock pinned no Python packages because GLM had no
Windows manifest, so the host's python-deps step installed nothing.
`lock_prove` proves the product, not the KI's preflight, so this class went
unnoticed: 36 of the 68 Windows locks had it. The same day
`tools/lock_pin_python.py` pinned the closure the KI preflight imports into 30
of them and proved each closure in a fresh venv (pins install, `pip check`
ok, every import succeeds); GLM was fixed by hand; the five conda-environment
locks (CWatM, LISFLOOD, PCR_GLOBWB_2, PyAEZ, ESMF) carry their packages as
artifacts, which `ki_updates.review_locks` now recognises. Two remain:

Resolved later the same day: HexWatershed and TOPMODEL now carry a conda-forge
environment inside their existing locks (micromamba 1.5.12, `python=3.11 gdal
…`, 141 and 77 packages pinned by URL and SHA-256, `python.interpreter:
env/python.exe`), re-proved from an empty prefix with their products unchanged;
`from osgeo import gdal` succeeds in both environments (GDAL 3.12.3 and
3.13.3). No lock is left whose KI preflight imports a Python package the lock
does not provide.

`review_locks` reports the class at pull time (`uncovered_imports`) and
`kiss/tests/test_ship_locks.py::test_python_pin_gaps_only_shrink` keeps the
list from growing. Pins resolve on CPython 3.11; the Desktop creates its
workspace venv from whatever base Python it finds (3.13 on the dev machine),
which is a separate open item.

## Round of 2026-11-29: the 59 KIs without a Windows lock

After the 68 locks were through the Desktop (build 28: 27 end to end), the 59
KIs that still had no Windows install were sorted again, this time by what a
lock could be built from today. Ten gained locks, nine were declared
unsupported, and the rest are listed with their class and unblock.

Locks written and proved this round (`tools/lock_prove.py --record`, then the
frozen Desktop from empty workspaces; builds 29-31):

| Model | Route | Product | Notes |
| --- | --- | --- | --- |
| CREST | official EF5 v1.2.3 win64 release (CREST runs the EF5 engine) | bin/ef5.exe | preflight gained the `KISSPATH_BINARIES/CREST/...` candidate and accepts EF5's console wait on Windows like the EF5 KI |
| SWAT_Plus | official swat-model/swatplus release 62.0.1 (gnu win_amd64 zip) | swatplus.exe | the KI's Xixian case is a rev59 Linux recording and ships no run_reference; manifest project data marked optional |
| Lohmann_Routing | UW-Hydro VIC_Routing source, WinLibs gfortran static build (the VIC lock's recipe) | src/rout.exe | preflight's China DEM check non-critical on Windows |
| HydroTrend | csdms-contrib/hydrotrend v3.1.4 (C), WinLibs gcc build of the CMake source list | bin/hydrotrend.exe | preflight gained Windows paths; reference case reproduces |
| BIOME_BGC | Biome-BGC 4.2 final source from the byte-identical GitHub mirror bpbond/Biome-BGC@f80d386d (NTSG serves http only), WinLibs gcc build | bgc-src/bgc.exe | reference case reproduces |
| PyMT | conda-forge environment (python 3.11, pymt 1.3.2, 207 packages incl. udunits2; setuptools<80 for pkg_resources) | package pymt in env/python.exe | workspace runtime rebound to the environment |
| GR4J___airGR | conda-forge r-base 4.4.3 runtime closure (compiler packages dropped) + CRAN's airGR 1.7.8 Windows binary zip | env/Lib/R/bin/Rscript.exe | preflight resolves Rscript and airGR.dll in the environment |
| BMI | bmipy 2.0.1 wheel + csdms/bmi-example-python v2.1.2 (heat) built without isolation (wheel, PyYAML, scipy pinned) | package bmipy | preflight checks BmiHeat in the workspace interpreter on Windows; reference case reproduces |
| EPIC | manual lock: epic1102-official_release.exe supplied by the user (TAMU licence page) | epic1102-official_release.exe | tools/_common.py resolves it under the EPIC prefix |
| DLBreach | manual lock: DLBreach_Barrier.exe supplied by the user (USGS DLBreach page) | bin/DLBreach_Barrier.exe | preflight resolves the Windows prefix; runs natively, no Wine |

Declared unsupported on Windows this round (`kiss/platform_support.yaml`,
reasons recorded there): WRF, ParFlow, PISM, CISM, ELM, FATES, Amanzi_ATS,
DuMux, dfnWorks - HPC Fortran/C trees that build only through CIME, PETSc,
DUNE or MPI toolchains on Linux clusters.

Still without a Windows lock after this round, by class:

- `registration` / `installer-only` (manual-lock candidates once their
  preflights get a Windows branch): APSIM (locked in the third pass, below), Delft3D, HEC_RAS, LDNDC (the
  Windows zip's layout and the udunits/mdbtools checks need a Windows
  contract), LPJ_GUESS (source on request), DualSPHysics (the repository ships
  only the pre/post tools; the solver executables come from
  dual.sphysics.org), SFINCS (Deltares' portal; or an MSYS2 Fortran/NetCDF
  build of the public source).
- `needs-interpreter-lock` / other runtime: wflow (Julia 1.10.7 portable zip +
  the KI's Manifest.toml instantiated into a prefix depot; the KI's preflight
  and three tools must learn the Windows Julia path and `JULIA_DEPOT_PATH`),
  GeoClaw (clawpack needs gfortran at install and at run time), SimFire
  (contract conflict, above).
- `linux-first-source` with a plausible WinLibs/MSYS2 build (one model at a
  time): mHM, DHSVM, PIHM, ForeFire, tRIBS, DART, CLASSIC, QUINCY, LPJmL,
  RHESSys (mHM, ForeFire and RHESSys locked in the third pass, below), GEOtop, ROMS, ADCIRC, ELMFIRE, OpenFOAM (official Windows builds
  exist but are MSI installers), GIFMod and OpenHydroQual (Qt GUI
  applications without a command-line engine).
- `needs-dependency-build`: RAPID, TELEMAC_MASCARET, mizuRoute (above); mHM (v5.13.1 is a
  CMake Fortran tree that fetches the FORCES library from git.ufz.de at configure time and
  needs NetCDF-Fortran: the SUMMA MSYS2 package set plus the pinned portable CMake now used
  by the PIHM lock would cover it, with FORCES pinned as a second source archive).
- LPJmL (looked at 2026-11-29 evening): v6.0.0 ships configure.sh/Makefile for Unix, cygwin
  and MSVC project files, and its INSTALL names Cygwin or the Microsoft compiler for Windows;
  a MinGW build is untested upstream and the model needs json-c and NetCDF, so it stays a
  dependency build for a dedicated pass.
- APSIM (looked at 2026-11-29 evening): ApsimX master now targets net10.0 while the KI's
  contract is the net8.0 build (`bin/Release/net8.0/apsim`), the repository weighs about
  2 GB and GitHub carries no release assets; a lock would pin an older net8.0 commit plus the
  dotnet 8 SDK zip (builds.dotnet.microsoft.com publishes sha512) and restore NuGet packages
  at install time. Left for a dedicated pass.
- Data KI with no software: Climate_Projection.

Second pass of the round (2026-11-29 evening, builds 34-36): five more locks.

| Model | Route | Product | Notes |
| --- | --- | --- | --- |
| wflow | portable Julia 1.10.7 win64 zip + the KI's own julia/Project.toml and Manifest.toml (Wflow 1.1.0-dev at Deltares/Wflow.jl tree 2a5f2588) instantiated into a prefix-local depot | julia-1.10.7/bin/julia.exe (probe loads Wflow) | Pkg verifies every package's tree hash, so the install is pinned although it downloads at install time; preflight and three tools learned the Windows paths and JULIA_DEPOT_PATH |
| DHSVM | pnnl/DHSVM-PNNL v3.2, the CMake source lists compiled with WinLibs gcc (-fpermissive for the 1990s C), no NetCDF/X11 | source/repo/build/DHSVM/sourcecode/DHSVM.exe | pysheds/pyflwdir pinned by hand (the pin tool does not read the preflight's tuple table); the reference case needs a Baidu data pack |
| PIHM | PSUmodeling/MM-PIHM v1.0.0: bundled CVODE built with the pinned portable CMake 4.5.1 (MinGW Makefiles, policy minimum 3.5) and WinLibs, then flux-pihm linked statically (-Dtimegm=_mkgmtime) | source/repo/flux-pihm.exe | probe pins optparse's rejection line (no banner without arguments) |
| tRIBS | tRIBS-Model/tRIBS v5.3.1 serial CMake target, WinLibs g++, static, a one-header drand48/srand48 shim | source/repo/build/tRIBS.exe | banner says 5.3.0 (upstream stamp); pytRIBS 1.0.0 and its closure pinned for the preflight |

Looked at and left: APSIM, mHM, LPJmL (notes above); tRIBS/DHSVM/PIHM show the
pattern the remaining C/C++ trees can follow (RHESSys needs flex/bison, ForeFire
NetCDF-C++, GEOtop meteoio/Boost - the MSYS2 package-set route).

Third pass (2026-12-01, builds 37-38): the four source trees deferred twice, now on one
shared toolchain. The SUMMA lock's pinned MSYS2 UCRT64 package set (gcc 16.2,
gfortran, g++, binutils, netCDF-C/-Fortran, HDF5, their DLL closure; every package
by URL and SHA-256 from repo.msys2.org) is reused as the compiler for C, C++ and
Fortran alike, extended by two more packages from the same repository (`make`
4.4.1-7 and `netcdf-cxx` 4.3.1-7), unpacked by the pinned 7-Zip; CMake trees use the
portable Kitware CMake 4.5.1 zip the tRIBS lock pinned. The .NET tree uses the
Microsoft SDK zip instead.

| Model | Route | Product | Notes |
| --- | --- | --- | --- |
| RHESSys | RHESSys/RHESSys@f9d1bbf8d1 (the W8 reference engine's commit, 365 after the 7.4 tag), winflexbison 2.5.25 for the output-filter parser, upstream `bin/dynamic_field_lookup.py`, the makefile's OBJECTS list compiled with MSYS2 gcc (`-std=gnu99 -fpermissive`, netCDF reader defines) and linked against the MSYS2 netCDF import library; one object supplies POSIX `strndup` and `yywrap`; the case README's one-line `canopy_stratum_daily_F.c` fix applied | source/repo/rhessys/rhessys7.4.exe (`-version`: RHESSys Version 5.14.3) | W8 case runs: 11 of 15 checks, totals within 0.003 % (libm drift, identical at -O0/-O1/-O2); preflight, run_reference and the manifests read the lock path |
| ForeFire | forefireAPI/firefront@0c0fa267 (v2.5.0), CMake MinGW Makefiles with MSYS2 g++, static core, MPI/tools/Python bindings off, NetCDF-C++ from the MSYS2 package; a shim include tree maps `sys/socket.h`, `netinet/in.h`, `arpa/inet.h` to winsock2 (with a `setsockopt` const-char cast) and stubs `termios.h`; linked with `-lws2_32` | source/repo/bin/forefire.exe (`-v`: v2.5.0) | command-file mode works; the interactive editor and the HTTP listen mode compile but are not functional on Windows; preflight reads the lock path and the netCDF-C++ DLL name, MERIT/GLCFCS30 data non-critical; first Desktop run failed on `import fiona` (missing from the host's import table, so never pinned) - table entry added, lock re-pinned, build 38 |
| mHM | mhm-ufz/mHM@2aa1adc6 (v5.13.1) with FORCES v0.6.0 pinned as a second archive and handed to CPM (`CPM_forces_SOURCE`), CMake MinGW Makefiles with MSYS2 gfortran, `CMAKE_DISABLE_FIND_PACKAGE_netCDF=ON` so FORCES' own search finds the MSYS2 netCDF-Fortran (the package's CMake config pulls FindThreads, which needs a C compiler) | build/mhm.exe (`--version`: 5.13.1) | FORCES ships its fypp output, so no fypp; preflight and `tools/s7_execute/run_mhm.py` read the lock path; no reference case |
| APSIM | APSIMInitiative/ApsimX@9b1e6c5e (last net8.0 master commit, 2026-05-25) restricted to the CLI's projects, .NET SDK 8.0.428 win-x64 zip as toolchain, `dotnet build -c Release APSIM.Cli` with `-p:NuGetAudit=false -p:UseSharedCompilation=false`, NuGet restored at install time (not pinned), caches removed afterwards | source/repo/bin/Release/net8.0/apsim.exe (`--help`: apsim 1.0.0) | preflight and `tools/run_apsim.py` set `DOTNET_ROOT` to the lock's SDK; no reference case |

Still without a Windows lock after the third pass: Delft3D, HEC_RAS (contract),
LDNDC, LPJ_GUESS, DualSPHysics, SFINCS (registration / installer-only); GeoClaw,
SimFire (runtime or contract); DART, CLASSIC, QUINCY, LPJmL, GEOtop, ROMS, ADCIRC,
ELMFIRE, OpenFOAM, GIFMod, OpenHydroQual (Linux-first source; GEOtop's meteoio and
Boost are the next MSYS2 package-set candidates); RAPID, TELEMAC_MASCARET, mizuRoute
(dependency builds); Climate_Projection (data KI).

Fourth pass (2026-12-01 evening, builds 39-40): three more source trees on the same toolchain.

| Model | Route | Product | Notes |
| --- | --- | --- | --- |
| GEOtop | geotopmodel/geotop branch v3.0 @1f1fc5afc7 (no 3.0 tag), CMake MinGW Makefiles with MSYS2 g++, MeteoIO/OpenMP off (project defaults), a force-included shim for POSIX mkdir(path, mode) and permission bits, `-DCOMMIT=<sha>` for version.cc; archive restricted to src/cmake (tests are 444 MB) | source/repo/build/geotop.exe (banner `Geotop 3.0.0 - 2018`) | preflight reads the lock path, GDAL binding optional on Windows (rasterio covers it), CMFD/HWSD server data non-critical, tool-syntax check uses the selected interpreter (build 40); no reference case |
| SFINCS | Deltares/SFINCS v2.3.2 @fbdd23d618 (the KI's recorded engine); the Fortran sources of sfincs_lib.vfproj + sfincs.f90 compiled in module-dependency order with MSYS2 gfortran (-O2 -fopenmp) against MSYS2 netCDF-Fortran | source/repo/bin/sfincs.exe (`Build-Revision: $Rev: v2.3.2 mt. Faber+`, STOP 2 without sfincs.inp) | preflight, run_sfincs.py and the manifest (`binary.path_windows`) read the lock path; no reference case; no OpenACC build |
| LPJmL | PIK-LPJmL/LPJmL v6.1.9 @4595764150 (the testcase_2cell engine); upstream Makefile OBJS lists compiled with MSYS2 gcc against json-c/netCDF, `cl /E` -> `cpp` and the MSVC snprintf mapping patched, erand48/seed48 compat object, USE_UDUNITS and WITH_FPE off, linked with ws2_32 | source/repo/bin/lpjml.exe (`lpjml.exe C Version 6.1.9`) | lpjml reads .cjson through cpp at run time: run_lpjml.py and the case put the lock toolchain bin on PATH, copy the engine + DLLs instead of a symlink, accept the `.exe` program name; LPJmL's testcase_2cell reproduces through the Desktop on Windows (20 of 20 checks, numeric deviations at most 0.16 %), the thirty-first end-to-end KI. |

Still without a Windows lock after the fourth pass: Delft3D, HEC_RAS (contract),
LDNDC, LPJ_GUESS, DualSPHysics (registration / installer-only); GeoClaw, SimFire
(runtime or contract); DART, CLASSIC, QUINCY, ROMS, ADCIRC, ELMFIRE, OpenFOAM, GIFMod,
OpenHydroQual (Linux-first source); RAPID, TELEMAC_MASCARET, mizuRoute (dependency
builds); Climate_Projection (data KI).

Fifth pass (2026-12-02, build 42): the two Fortran+NetCDF trees; ELMFIRE declared unsupported.

| Model | Route | Product | Notes |
| --- | --- | --- | --- |
| ADCIRC | adcirc/adcirc v56.2.1 @5d4dfad3a3, CMake MinGW Makefiles with MSYS2 gfortran/gcc, serial `adcirc` target, netCDF output off; the lock writes version.F (upstream derives it from git) and guards version.cmake's `version_generate` dependency that only the non-Windows branch defines | source/repo/build/adcirc.exe (`--version`: v56.2.1) | preflight reads the lock path and probes `--version` on Windows (upstream has no `--help`); quarter-annulus case reproduces the official solution (12 checks) |
| ROMS | myroms/roms @bf66be42 (ROMS 4.3, the UPWELLING case's commit), CMake MinGW Makefiles with MSYS2 gfortran for ROMS_APP=UPWELLING, serial romsS, MSYS2 cpp for the .F sources, netCDF-Fortran via NETCDF_LIBS (source-relative -L path: ROMS's `-l` regex also matches inside an absolute path containing "-l") / NETCDF_INCDIR; Python stand-ins for perl/cpp_clean/grep handed to CMake, `which gfortran` lookup skipped on Windows | source/repo/build/romsS.exe (banner `ROMS version 4.3`, `Header file : upwelling.h`) | preflight lists the lock build on Windows; UPWELLING case reproduces the recorded values (16 checks); one application per binary |
| ELMFIRE | declared unsupported (`kiss/platform_support.yaml`): `USE MPI_F08` and MPI shared-memory windows everywhere (mpi_f08 exists on Windows only in Intel MPI), preflight needs mpirun + GDAL CLI, case is a bash/bc pipeline | - | upstream's build/visual_studio solution targets the Intel stack |

Still without a Windows lock after the fifth pass: Delft3D, HEC_RAS (contract), LDNDC,
LPJ_GUESS, DualSPHysics (registration / installer-only); GeoClaw, SimFire (runtime or
contract); DART, CLASSIC, QUINCY, OpenFOAM, GIFMod, OpenHydroQual (Linux-first source or
GUI-only); RAPID, TELEMAC_MASCARET, mizuRoute (dependency builds); Climate_Projection
(data KI).

Sixth pass (2026-12-02, build 44): the Linux-first Fortran trees built with gfortran alone.

| Model | Route | Product | Notes |
| --- | --- | --- | --- |
| DART | NCAR/DART v11.21.2 @56fee974 (the Lorenz-63 case's engine), quickbuild.sh replayed without bash/perl/mkmf: `preprocess` built from path_names_preprocess and run in models/lorenz_63/work, the nompi findsrc set compiled in module order with MSYS2 gfortran, `filter.exe`/`perfect_model_obs.exe` linked from their module closures against MSYS2 netCDF-Fortran, DLL closure beside them | source/repo/models/lorenz_63/work/filter.exe (+ perfect_model_obs.exe); bin/ holds copies of both programs: bin/filter.exe is the probe (`input.nml must exist`) and the acceptance harness hands bin/ to the case as DART_WORK_DIR | preflight, run tool and case use the `.exe` names on Windows, the case puts the toolchain `bin` (ncgen, DLLs) on PATH; Lorenz-63 case reproduces its recorded values (8 checks + error reduction) |
| CLASSIC | cccma/classic CLASSICv1.0 @c98fca77 (the macOS pin), Makefile serial mode replayed without make: the OBJ list compiled in module order at the serial flags with MSYS2 gfortran/netCDF-Fortran, `-ldl` dropped; source names matched exactly (Windows answered `.F90` and `.f90` alike) | source/repo/bin/CLASSIC_serial.exe (no args: `Usage is as follows`, exit 0) | preflight/run tool use the `.exe` name; `test_met` (server sample, not upstream) non-critical on Windows; no reference case |
| QUINCY | MPI-BGC qs-open-access qs-2026.04-public @2851ba31, compile_quincy.sh gs replayed without bash/make: dsl4jsb.py with the pinned Python, Makefile source folders compiled in module order (-O2, -march=native dropped), text-output build; engine root = the lock's `engine/` (src/, run_builtin_test_canopy, run_builtin_test_radiation written once after the build) | engine/src/x86_64-gfortran/bin/qs.bin (no namelist: `Start QUINCY model Init`) | KI tools default QUINCY_ENGINE_ROOT to binaries/QUINCY/engine on Windows; preflight reproduces both self-tests byte for byte (10 + 2 files); no reference case |
| OpenFOAM | deferred: openfoam.org ships Windows only via WSL; ESI's native MinGW MSI is another code line without `foamRun`; blueCFD-Core 2024-1 (OpenFOAM 12, 1.2 GB setup.exe + MSYS2 shell) is the only native Foundation build and the candidate recipe (unpack without running the installer) | - | not proved this pass (disk headroom); the KI needs `foamRun`, `blockMesh` and `bash -c 'source etc/bashrc'` |

Still without a Windows lock after the sixth pass (13, of which HEC_RAS is contract-blocked):
Delft3D, HEC_RAS (contract), LDNDC, LPJ_GUESS, DualSPHysics (registration / installer-only);
GeoClaw, SimFire (runtime or contract); OpenFOAM (native build is a 1.2 GB third-party
installer), GIFMod, OpenHydroQual (GUI-only); RAPID, TELEMAC_MASCARET (dependency builds);
Climate_Projection (data KI). mizuRoute is declared unsupported in platform_support.yaml.

Seventh pass (2026-12-03, build 45): not locks but portable reference cases. Of the 46
locked KIs that installed and shipped no `test_cases/<case>/run_reference.py`, 41 got one
(upstream public sample or documented synthetic inputs, recorded twice with the Windows lock
build, doctor clean) and 41 of them reproduce through the Desktop. The five below have no
public input small enough to ship; their KDT validation ran on the server against server
data, so an offline case must be made there.

| Model | KDT tier | Why nothing public ships | What a server-made mini-case must contain |
| --- | --- | --- | --- |
| CLASSIC | tested | upstream has no sample forcing; the server's `test_met` is not upstream; the verifier needs FLUXNET | one site, one year of half-hourly forcing in CLASSIC's netCDF layout (Fss, Fdl, Pre, Ta, Qa, Uv, Pres as 1-cell files), an init netCDF (soil layers, PFT fractions, carbon pools), a CO2 file, job-options and run-parameters namelists; engine `CLASSIC_serial.exe` from the lock |
| CWatM | tested | pinned archive holds only settings .ini; the tutorial's `cwatm_input30min.zip` / `climate_rhine.zip` were Git-LFS on a `version1.05` ref that no longer exists (404) | Rhine or Morava 30-arcmin static maps (ldd, cellarea, soil, landcover, topography, waterbody) and about one year of daily precip/tavg/ET0 clipped with the KI's `tools/build_cwatm_static.py` / `convert_forcing_to_cwatm.py`; 5-20 MB; needs IIASA's data download on the server |
| PCR_GLOBWB_2 | tested | only `setup_30min*.ini` and the RhineMeuse clone/landmask ship; all parameters and forcing are OPeNDAP (about 250 GB global) | the KI's `tools/fetch_pcrglobwb_inputs.py` bbox subset of global_30min on the RhineMeuse clone: one month of year-2000 forcing and the ~25 landSurface/groundwater/routing NetCDFs clipped; PCRaster in the lock env; 5-15 MB |
| CaMa_Flood | validated | `gosh/test1-glb_15min.sh` ships but `map/` holds only src/ and `inp/` is empty; the glb_15min map and test runoff come only from the registered package (`cmf_v420_pkg_20240430.tar.gz`, `glb_15min.tar.gz`) | one small basin cut with `map/src/src_region/cut_domain` (15-arcmin): its ~10 binary map files, diminfo, inpmat and one month of 1-degree runoff (`Roff____YYYYMMDD.one`); 1-5 MB; needs the registered package on the server |
| HexWatershed | tested | licence NOASSERTION; `example/` has only PNGs; `resource/data/input` is 66 MB; pyhexwatershed's susquehanna sample has no DEM | a ~50x50 km area with a 90 m DEM (about 1 MB), one pyflowline run producing the hexagon mesh JSON (~5 km) and a config JSON with relative paths and `iFlag_flowline=0`; 2-5 MB; the resource DEM's licence must be confirmed |

The Linux server has not run any of the 41 new cases; the recorded values are from the Windows
lock builds (RHESSys-style float drift is the known cross-platform risk).

Eighth pass (2026-12-04): TELEMAC_MASCARET and RAPID, the first of the dependency builds to get locks.

| Model | Route | Product | Notes |
| --- | --- | --- | --- |
| TELEMAC_MASCARET | opentelemac main @be14a123 (9.1-dev, 2026-03-26, the gouttedo case's engine), pinned as GitLab's per-folder archives of that commit (`sources`, `scripts`, `cmake`) plus the top-level CMake files (the whole commit archive is 1.09 GB, 950 MB of it `examples`); the official CMake tree with MinGW Makefiles, the MSYS2 gfortran/gcc 16.2 set with `make` (the ADCIRC lock's 52 packages) and `-fallow-argument-mismatch`, serial (MPI, METIS, MED, MUMPS, AED2, GOTM, TelApy, docs off), build directory `builds/main_gfortran_release`; targets `homere_telemac2d` and `build_commands` (upstream's `generate_build_commands.py` run with the workspace interpreter). The build takes about 80 s with 8 jobs, not the multi-hour build feared above | source/repo/builds/main_gfortran_release/bin/telemac2d.exe (banner `2D VERSION MAIN FORTRAN 2003`, then `Cannot open file 'T2DDICO'`, exit 2), module DLLs and the gfortran DLL closure beside it; Python probe `telemac2d.py --help` | preflight, run tool and case read the lock tree on Windows: DLLs in `bin/`, `BUILD_DIR` named because TELEMAC otherwise guesses `builds/<git branch>_gfortran_release` and an archive has no branch, the lock toolchain on PATH for the case's run-time user Fortran (loaded by upstream's `user_lib_injector`), `HOMETEL` derived from a handed engine path. Preflight 24 of 24 through `install.run_preflight`; gouttedo reproduces three times (19 of 19 checks, last record identical to `f2d_gouttedo.slf`, largest difference over all records 9.1e-13) |
| RAPID | c-h-david/rapid main @83145101 (the KI's engine; codeload archive) against PETSc 3.13.6, the version RAPID's `rapid_install_prereqs.sh` pins, from the official release tarball (`web.cels.anl.gov`; the `ftp.mcs.anl.gov` mirror answers the Desktop's `geoforge-desktop` User-Agent with 403). Built in the lock's own MSYS2 shell: the ADCIRC lock's 52 UCRT64 packages (gcc/gfortran 16.2, OpenBLAS, netCDF-Fortran, `make`) plus 33 pinned msys packages (msys2-runtime 3.6.12, bash, make, Python 3.14 with setuptools, coreutils/sed/grep/gawk/diffutils/findutils/which), bash run without a login profile. PETSc serial (MPIUNI), static, no C++, `-std=gnu17`, `-fallow-argument-mismatch`, with build-only fixes (gcc's `://` bug-URL token, `xdrlib`/`imp` gone from Python 3.13, a response-file `ar`, `_TWO_DIGIT_EXPONENT` guard); configure about 4 min, build about 7 min; then RAPID's own makefile | source/repo/src/rapid.exe (`--version` prints `RAPID: 83145101`, exit 0), the netCDF/OpenBLAS/gfortran DLL closure beside it | preflight points at the lock tree on Windows; `tools/generate_namelist.py` now ends the namelist with a newline (gfortran stopped with `End of file` on the closing `/`); new case `test_cases/muskingum_5reach` (5 reaches, 40 steps of 3 h, checked against a numpy Muskingum, largest difference 6.6e-06 m3/s). Preflight 17 of 17 through `kiss preflight`; the case reproduces twice through the harness's `reference_run` |

Also in the eighth pass, after the fix pass of 2026-12-04 (details in `docs/SHIP-LOCKS-2026-11-28.md`,
'Eighth pass'): GeoClaw (clawpack 5.14.0 built with the shared MSYS2 UCRT64 gfortran plus MSYS2 make and sh),
OpenFOAM (blueCFD-Core 2024-1 unpacked from its installer with innoextract), SimFire (simfire 2.0.1 with noise
built by WinLibs; the preflight's zarr-3 demand was the contract bug) and Climate_Projection (an xarray package
lock). All six eighth-pass locks were installed through frozen Desktop build 46 from empty workspaces; GeoClaw,
OpenFOAM, RAPID and TELEMAC_MASCARET reproduce their cases, while SimFire and Climate_Projection ship no portable
reference case and join the 'Seventh pass' list of KIs that wait for a server-made one.

Still without a Windows lock after the eighth pass (7, of which HEC_RAS is contract-blocked):
Delft3D, HEC_RAS (contract), LDNDC, LPJ_GUESS, DualSPHysics (registration / installer-only);
GIFMod, OpenHydroQual (GUI-only).

Ninth pass (2026-12-04, build 47; details in `docs/SHIP-LOCKS-2026-11-28.md`, 'Ninth pass'): the seven KIs of the 'Seventh pass' list that waited for a server-made case now ship portable cases made here (SimFire quick_test_flat_chaparral, Climate_Projection synthetic_delta_change, CaMa_Flood huaihe_15min_1991, HexWatershed dabie_hexagon, CWatM ayalon_30sec_2001, PCR_GLOBWB_2 rhinemeuse_30min_2001, CLASSIC fi_hyy_2005_2006) and DNDC's manual lock takes the DNDCv.CAN 9.6.0 distribution zip with a new example_run case; all eight work end to end through frozen Desktop build 47. Two locks changed on the way: HexWatershed patches the upstream `find_lowest_cell` size check (bad_alloc on any DEM with a depression), and CLASSIC leaves out `-ffpe-trap` (SIGFPE in every netCDF open). The list of KIs without a Windows lock is unchanged.
