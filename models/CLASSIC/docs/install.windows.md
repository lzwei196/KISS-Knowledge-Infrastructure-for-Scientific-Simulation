# CLASSIC: Windows installation experience

This record is specific to Windows. Use the recipe for the current operating system; preserve macOS and Linux experience separately.

Latest recorded attempt: **needs-user** (2026-09-04T22:16:20+08:00; 115 seconds).
Provider: DeepSeek through GeoForge's installation-only HTTP/agent workflow; this was not a manual GUI click-through.

Independent installation check: not found — nothing at <workspace>\binaries\CLASSIC\source\repo\bin\CLASSIC_serial

This is an unresolved attempt, not proof that Windows cannot support the model. A missing dependency or executable path still needs diagnosis before assigning a user action.

Last agent request category: `permission`.



## Next installation

Read this KI's SKILL.md, diagnostics and upstream installation documentation. No reviewed Windows-specific recipe has been embedded yet. Reproduce the real software and record its source revision, local dependencies, executable path and independent check before promoting a new recipe to observed.

## Verification scope

The recorded classification covers software installation and its startup/import probe. It does not establish successful basin/site simulation, scientific validity, available forcing/observations, or calibration readiness. Installation files can be cleaned after testing; retain this record and the test logs.

## Lock (2026-12-02)

`kiss/locks/CLASSIC/windows-x86_64.yaml` is the installation now: it builds tag
CLASSICv1.0 (commit `c98fca77`, the KI's v1.0.0 engine and the commit the macOS record
pins) with the pinned MSYS2 UCRT64 gfortran 16.2 and MSYS2's netCDF-Fortran, replaying the
Makefile's serial mode without make: the Makefile's OBJ list is compiled in module order
at the serial flags (`-O3 -g -fdefault-real-8 -ffree-line-length-none -fbacktrace
-ffpe-trap=invalid,zero,overflow -fbounds-check`) and linked as
`binaries/CLASSIC/source/repo/bin/CLASSIC_serial.exe` (`-ldl` dropped: Linux only) with
the netCDF/HDF5/gfortran DLLs beside it; started without arguments it prints `Usage is
as follows` and exits 0, which is the preflight's start check. The preflight and
`tools/run_classic.py` use the `.exe` name on Windows. The server's `test_met` forcing
sample is not part of upstream, so on Windows the preflight reports those files as
scientific input (non-critical); the FLUXNET verifiers need the user's site data as
before. Serial build only (no MPI `CLASSIC_parallel`); the KI ships no reference case.
