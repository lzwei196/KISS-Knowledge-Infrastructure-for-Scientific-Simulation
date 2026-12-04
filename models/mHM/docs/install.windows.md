# mHM: Windows installation experience

This record is specific to Windows. Use the recipe for the current operating system; preserve macOS and Linux experience separately.

Latest recorded attempt: **needs-user** (2026-09-05T01:16:48+08:00; 248.9 seconds).
Provider: DeepSeek through GeoForge's installation-only HTTP/agent workflow; this was not a manual GUI click-through.

Independent installation check: cannot verify — a fortran model must have a binary, but the KI declares none — nothing to verify

This is an unresolved attempt, not proof that Windows cannot support the model. A missing dependency or executable path still needs diagnosis before assigning a user action.

Last agent request category: `permission`.



## Lock (2026-12-01)

`kiss/locks/mHM/windows-x86_64.yaml` is the installation now: the pinned mHM
v5.13.1 commit `2aa1adc6` is configured with the pinned portable CMake and built
with the pinned MSYS2 UCRT64 gfortran 16.2 against MSYS2's netCDF-Fortran. The
FORCES library mHM fetches from git.ufz.de at configure time is pinned as a second
source archive (v0.6.0, the version in `version_forces.txt`) and handed to CPM
through `CPM_forces_SOURCE`, so the build downloads nothing; FORCES ships the
fypp-generated `.f90` files, so no preprocessor is needed. The netCDF/HDF5/gfortran
DLL closure is copied beside `binaries/mHM/build/mhm.exe`; `mhm --version` prints
5.13.1. The preflight and `tools/s7_execute/run_mhm.py` read the lock path on
Windows (`MHM_BINARY` overrides it).

## Next installation

Read this KI's SKILL.md, diagnostics and upstream installation documentation. No reviewed Windows-specific recipe has been embedded yet. Reproduce the real software and record its source revision, local dependencies, executable path and independent check before promoting a new recipe to observed.

## Verification scope

The recorded classification covers software installation and its startup/import probe. It does not establish successful basin/site simulation, scientific validity, available forcing/observations, or calibration readiness. Installation files can be cleaned after testing; retain this record and the test logs.
