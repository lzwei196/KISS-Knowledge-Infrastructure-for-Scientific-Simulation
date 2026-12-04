# GEOtop: Windows installation experience

This record is specific to Windows. Use the recipe for the current operating system; preserve macOS and Linux experience separately.

Latest recorded attempt: **installed** (2026-09-05T21:04:58+08:00; 192.9 seconds).
Provider: DeepSeek through GeoForge's installation-only HTTP/agent workflow; this was not a manual GUI click-through.

Independent installation check: runnable (pe) — geotop:STATEMENT:

## Next installation

Read this KI's SKILL.md, diagnostics and upstream installation documentation. No reviewed Windows-specific recipe has been embedded yet. Reproduce the real software and record its source revision, local dependencies, executable path and independent check before promoting a new recipe to observed.

## Verification scope

The recorded classification covers software installation and its startup/import probe. It does not establish successful basin/site simulation, scientific validity, available forcing/observations, or calibration readiness. Installation files can be cleaned after testing; retain this record and the test logs.

## Lock (2026-12-01)

`kiss/locks/GEOtop/windows-x86_64.yaml` is the installation now: it builds the
geotopmodel/geotop branch `v3.0` (commit `1f1fc5afc7`, 2025-06-10; the KI's
"geotop-3.0" engine, there is no 3.0 release tag) with the pinned portable CMake 4.5.1
(MinGW Makefiles, mingw32-make) and the pinned MSYS2 UCRT64 g++ 16.2. MeteoIO and
OpenMP stay off, the project's defaults. A one-header shim force-included through
`CMAKE_CXX_FLAGS` (`geoforge_shim/mingw_compat.h`) maps the POSIX two-argument
`mkdir` and the group/other permission bits to Windows; the sources compile as
`-std=gnu++11 -fpermissive`. The archive is restricted to `src`, `cmake` and the
top-level CMake files: the repository's `tests` folder is 444 MB of case data the build
does not need. Product: `binaries/GEOtop/source/repo/build/geotop.exe` with
libgcc/libstdc++ linked statically. The preflight reads the lock path on Windows, treats
the GDAL Python binding as optional there (no PyPI wheel; the tools read rasters with
rasterio) and the server datasets (CMFD forcing, HWSD) as project inputs rather than
installation checks. The KI ships no reference case; "installed" means the engine
starts and prints its banner.
