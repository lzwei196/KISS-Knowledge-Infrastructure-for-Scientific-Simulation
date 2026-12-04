# ROMS: Windows installation experience

This record is specific to Windows. Use the recipe for the current operating system; preserve macOS and Linux experience separately.

Latest recorded attempt: **needs-user** (2026-09-05T02:52:14+08:00; 140.1 seconds).
Provider: DeepSeek through GeoForge's installation-only HTTP/agent workflow; this was not a manual GUI click-through.

Independent installation check: not found — nothing at <workspace>\binaries\ROMS\source\repo\build\romsS

This is an unresolved attempt, not proof that Windows cannot support the model. A missing dependency or executable path still needs diagnosis before assigning a user action.

Last agent request category: `permission`.



## Next installation

Read this KI's SKILL.md, diagnostics and upstream installation documentation. No reviewed Windows-specific recipe has been embedded yet. Reproduce the real software and record its source revision, local dependencies, executable path and independent check before promoting a new recipe to observed.

## Verification scope

The recorded classification covers software installation and its startup/import probe. It does not establish successful basin/site simulation, scientific validity, available forcing/observations, or calibration readiness. Installation files can be cleaned after testing; retain this record and the test logs.

## Lock (2026-12-02)

`kiss/locks/ROMS/windows-x86_64.yaml` is the installation now: it builds myroms/roms
commit `bf66be42` (2026-03-12, ROMS 4.3, the engine the UPWELLING reference case was
recorded with) for the UPWELLING application (`ROMS_APP=UPWELLING`,
`MY_HEADER_DIR=ROMS/Include`) with the pinned portable CMake 4.5.1 (MinGW Makefiles,
mingw32-make) and the pinned MSYS2 UCRT64 gfortran 16.2 at upstream's Release flags
(`-O3 -ffast-math`), serial (`romsS`, no MPI), the `.F` sources preprocessed with MSYS2's
`cpp`, against MSYS2's netCDF-Fortran (`NETCDF_LIBS`/`NETCDF_INCDIR`). The CMake files call
`perl` (`ROMS/Bin/cpp_clean`, `FixDependInfo.pl`) and `grep`, which the toolchain does not
carry: the lock writes Python stand-ins with the same effect and hands them to CMake as
`CPP_CLEAN`, `PERL` and `GREP`; one edit guards the `which gfortran` lookup in
`compiler_flags_GNU_Fortran.cmake` that would blank the compiler on Windows. Product
`binaries/ROMS/source/repo/build/romsS.exe` with the netCDF/HDF5/gfortran DLL closure
beside it. Started with no input it prints its banner (`Model Input Parameters: ROMS
version 4.3`, `Header file : upwelling.h`) and then aborts on the empty standard input;
the preflight and the lock probe read the banner. The preflight lists the lock's
`build/romsS.exe` on Windows. The UPWELLING case (`test_cases/upwelling`) reproduces the
recorded reference values with this build (16 checks, 44 s). A ROMS binary runs only the
application compiled into it; other applications need their own build.
