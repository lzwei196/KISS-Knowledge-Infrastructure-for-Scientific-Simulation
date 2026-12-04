# ForeFire: Windows installation experience

This record is specific to Windows. Use the recipe for the current operating system; preserve macOS and Linux experience separately.

Latest recorded attempt: **installed** (2026-09-04T23:57:54+08:00; 274.6 seconds).
Provider: DeepSeek through GeoForge's installation-only HTTP/agent workflow; this was not a manual GUI click-through.

Independent installation check: runnable (pe) — Python 3.13.5

## Lock (2026-12-01)

`kiss/locks/ForeFire/windows-x86_64.yaml` is the installation now: the pinned
firefront commit `0c0fa267` (ForeFire v2.5.0) is configured with the pinned portable
CMake (serial build: MPI off, tools off, LFS check off, no `-march=native`, static
core object library) and built with the pinned MSYS2 UCRT64 g++ 16.2 against MSYS2's
netCDF C and netcdf-cxx4 (`libnetcdf_c++4-1.dll`). Three shim headers written at
build time stand in for headers MinGW lacks (`termios.h`; `sys/socket.h`,
`netinet/in.h`, `arpa/inet.h` mapped onto Winsock), so no source is edited; the
interactive raw-mode editor and the HTTP listen mode (`-l`) compile but are not
functional on Windows. libgcc/libstdc++ link statically; the netCDF/HDF5/curl DLL
closure is copied beside `binaries/ForeFire/source/repo/bin/forefire.exe`.
`forefire -v` prints `v2.5.0`. The preflight reads the lock path on Windows and
treats the MERIT DEM / GLC_FCS30 rasters as user data there.

## Next installation

Read this KI's SKILL.md, diagnostics and upstream installation documentation. No reviewed Windows-specific recipe has been embedded yet. Reproduce the real software and record its source revision, local dependencies, executable path and independent check before promoting a new recipe to observed.

## Verification scope

The recorded classification covers software installation and its startup/import probe. It does not establish successful basin/site simulation, scientific validity, available forcing/observations, or calibration readiness. Installation files can be cleaned after testing; retain this record and the test logs.
