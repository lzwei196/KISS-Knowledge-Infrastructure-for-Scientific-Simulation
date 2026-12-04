# SFINCS: Windows installation experience

This record is specific to Windows. Use the recipe for the current operating system; preserve macOS and Linux experience separately.

Latest recorded attempt: **installed** (2026-09-05T02:58:44+08:00; 332.4 seconds).
Provider: DeepSeek through GeoForge's installation-only HTTP/agent workflow; this was not a manual GUI click-through.

Independent installation check: runnable (pe) — Python 3.13.5

## Next installation

Read this KI's SKILL.md, diagnostics and upstream installation documentation. No reviewed Windows-specific recipe has been embedded yet. Reproduce the real software and record its source revision, local dependencies, executable path and independent check before promoting a new recipe to observed.

## Verification scope

The recorded classification covers software installation and its startup/import probe. It does not establish successful basin/site simulation, scientific validity, available forcing/observations, or calibration readiness. Installation files can be cleaned after testing; retain this record and the test logs.

## Lock (2026-12-01)

`kiss/locks/SFINCS/windows-x86_64.yaml` is the installation now. Deltares publishes
Windows executables only behind its download portal and the GitHub releases carry no
assets, so the lock builds the public source of tag v2.3.2 (commit `fbdd23d618`, the
engine this KI's SKILL.md records as "v2.3.2 mt. Faber+"): the Fortran sources listed
in the Visual Studio project `source/sfincs_lib/sfincs_lib.vfproj` (the autotools
`Makefile.am` is stale) plus `sfincs.f90` are compiled in module-dependency order with
the pinned MSYS2 UCRT64 gfortran 16.2 (`-O2 -fopenmp -cpp -ffree-line-length-none`)
against MSYS2's netCDF-Fortran and linked as
`binaries/SFINCS/source/repo/bin/sfincs.exe`; the gfortran/gomp/netCDF/HDF5 DLL closure
is copied beside it. The archive is restricted to the solver sources (the repository
also ships 51 MB of docs). Run in an empty folder the executable prints its banner,
`Build-Revision: $Rev: v2.3.2 mt. Faber+`, and stops on the missing `sfincs.inp`
(`STOP 2`), which is what the preflight's start check expects. No OpenACC/GPU build and
no BMI shared library. The preflight, `tools/s7_execution/run_sfincs.py` and the
manifest (`binary.path_windows`) read the lock path on Windows. The KI ships no
reference case; "installed" means the solver starts.
