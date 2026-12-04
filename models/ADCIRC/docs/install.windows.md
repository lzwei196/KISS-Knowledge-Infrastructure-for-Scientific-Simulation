# ADCIRC: Windows installation experience

This record is specific to Windows. Use the recipe for the current operating system; preserve macOS and Linux experience separately.

Latest recorded attempt: **installed** (2026-09-04T21:20:14+08:00; 110.8 seconds).
Provider: DeepSeek through GeoForge's installation-only HTTP/agent workflow; this was not a manual GUI click-through.

Independent installation check: runnable (pe) — Python 3.13.5

## Next installation

Read this KI's SKILL.md, diagnostics and upstream installation documentation. No reviewed Windows-specific recipe has been embedded yet. Reproduce the real software and record its source revision, local dependencies, executable path and independent check before promoting a new recipe to observed.

## Verification scope

The recorded classification covers software installation and its startup/import probe. It does not establish successful basin/site simulation, scientific validity, available forcing/observations, or calibration readiness. Installation files can be cleaned after testing; retain this record and the test logs.

## Lock (2026-12-02)

`kiss/locks/ADCIRC/windows-x86_64.yaml` is the installation now: it builds tag v56.2.1
(commit `5d4dfad3a3`, the KI's engine version) with the pinned portable CMake 4.5.1
(MinGW Makefiles, mingw32-make) and the pinned MSYS2 UCRT64 gfortran/gcc 16.2, serial
target `adcirc` only, netCDF output off (upstream's default; the reference case reads the
ASCII fort.6x files). Upstream generates `version.F` from `git describe` with a Python
script that the CMake Windows branch does not run, so the lock writes the same module
with the pinned tag and commit first, and guards `cmake/version.cmake`'s dependency on
the `version_generate` target, which only the non-Windows branch defines (CMake 4
refuses the dangling dependency). Product `binaries/ADCIRC/source/repo/build/adcirc.exe`
with the gfortran DLLs beside it; `adcirc --version` prints `v56.2.1`. The preflight
reads the lock path on Windows and probes with `--version` there: upstream v56.2.1 knows
no `--help`, an unknown option starts the model, which fails on the missing fort.14 and
writes files into the current folder. The official quarter-annulus case
(`test_cases/quarterannular_2d`) reproduces the ADCIRC test-suite solution with this
build (12 checks, tolerance 1e-5). No padcirc/adcprep (MPI), no SWAN coupling.
