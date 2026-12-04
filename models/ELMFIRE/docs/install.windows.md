# ELMFIRE: Windows installation experience

This record is specific to Windows. Use the recipe for the current operating system; preserve macOS and Linux experience separately.

Latest recorded attempt: **installed** (2026-09-04T23:41:10+08:00; 336.4 seconds).
Provider: DeepSeek through GeoForge's installation-only HTTP/agent workflow; this was not a manual GUI click-through.

Independent installation check: runnable (pe) — Python 3.13.5

## Next installation

Read this KI's SKILL.md, diagnostics and upstream installation documentation. No reviewed Windows-specific recipe has been embedded yet. Reproduce the real software and record its source revision, local dependencies, executable path and independent check before promoting a new recipe to observed.

## Verification scope

The recorded classification covers software installation and its startup/import probe. It does not establish successful basin/site simulation, scientific validity, available forcing/observations, or calibration readiness. Installation files can be cleaned after testing; retain this record and the test logs.

## Windows (2026-12-02): declared unsupported

ELMFIRE is listed in `kiss/platform_support.yaml` as unsupported on Windows, so the
Desktop says "not available on Windows" instead of starting an agent. The reasons,
checked against upstream tag 2025.0717 (commit `168c8d41`): every source file uses the
Fortran 2008 MPI bindings unconditionally (`USE MPI_F08`, typed communicators,
`MPI_WIN_ALLOCATE_SHARED` shared-memory windows), and on Windows those bindings exist only
in Intel MPI with the Intel compilers (an installer, not a pinnable archive); MS-MPI with
MinGW gfortran offers the classic `mpi` module only. The upstream `build/visual_studio`
solution targets that Intel stack. Beyond the engine, this KI's preflight requires
`mpirun` and the GDAL command-line tools (`gdalinfo`, `gdalwarp`, `gdal_translate`,
`gdal_calc.py`) plus the `osgeo.gdal` binding, and its reference case
(`tutorial01_constant_wind`) is upstream's bash pipeline needing `bash` and `bc`. The
recorded attempt above is the Linux server's.
