# DART: Windows installation experience

This record is specific to Windows. Use the recipe for the current operating system; preserve macOS and Linux experience separately.

Latest recorded attempt: **needs-user** (2026-09-04T22:48:42+08:00; 173.8 seconds).
Provider: DeepSeek through GeoForge's installation-only HTTP/agent workflow; this was not a manual GUI click-through.

Independent installation check: cannot verify — a fortran model must have a binary, but the KI declares none — nothing to verify

This is an unresolved attempt, not proof that Windows cannot support the model. A missing dependency or executable path still needs diagnosis before assigning a user action.

Last agent request category: `permission`.



## Next installation

Read this KI's SKILL.md, diagnostics and upstream installation documentation. No reviewed Windows-specific recipe has been embedded yet. Reproduce the real software and record its source revision, local dependencies, executable path and independent check before promoting a new recipe to observed.

## Verification scope

The recorded classification covers software installation and its startup/import probe. It does not establish successful basin/site simulation, scientific validity, available forcing/observations, or calibration readiness. Installation files can be cleaned after testing; retain this record and the test logs.

## Lock (2026-12-02)

`kiss/locks/DART/windows-x86_64.yaml` is the installation now: it builds tag v11.21.2
(commit `56fee974`, the engine the KI's Lorenz-63 case was recorded with) with the pinned
MSYS2 UCRT64 gfortran 16.2 and MSYS2's netCDF-Fortran, replaying the Lorenz-63 work
directory's `quickbuild.sh` without bash, perl or mkmf: `preprocess` is compiled from
`path_names_preprocess` and run in `models/lorenz_63/work` (it writes `obs_def_mod.f90`
and `obs_kind_mod.f90` from the work directory's `input.nml`), then the nompi source set
(`null_mpi_utilities_mod`, location `oned`) is compiled in module order and `filter.exe`
and `perfect_model_obs.exe` are linked from each program's module closure
(mkmf.template.gfortran flags, `DART_VERSION` set to the tag). The netCDF/HDF5/gfortran
DLLs are copied beside both programs in
`binaries/DART/source/repo/models/lorenz_63/work`; `bin/` holds copies of both programs
outside the work directory: `bin/filter.exe` is the install probe (beside `input.nml` it
would start the real run) and prints DART's `input.nml must exist` error there, and the
acceptance harness hands that folder to the case as its work directory. `ncgen`, which the
case needs, comes from the toolchain's netcdf package. The preflight, `tools/run_dart.py`
and the case look for the `.exe` names on Windows and the case puts the toolchain `bin`
on PATH. The official Lorenz-63 case (`test_cases/lorenz63`) reproduces its recorded
values with this build (600 obs, RMSE obs 2.9035 / prior 1.1085 / posterior 0.8103,
spreads 0.7847 / 0.6324). Serial Lorenz-63 programs only; no MPI builds, no other models.
