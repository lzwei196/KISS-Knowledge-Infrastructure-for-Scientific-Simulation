# LPJmL: Windows installation experience

This record is specific to Windows. Use the recipe for the current operating system; preserve macOS and Linux experience separately.

Latest recorded attempt: **needs-user** (2026-09-05T01:09:55+08:00; 193.2 seconds).
Provider: DeepSeek through GeoForge's installation-only HTTP/agent workflow; this was not a manual GUI click-through.

Independent installation check: cannot verify — a c model must have a binary, but the KI declares none — nothing to verify

This is an unresolved attempt, not proof that Windows cannot support the model. A missing dependency or executable path still needs diagnosis before assigning a user action.

Last agent request category: `permission`.



## Next installation

Read this KI's SKILL.md, diagnostics and upstream installation documentation. No reviewed Windows-specific recipe has been embedded yet. Reproduce the real software and record its source revision, local dependencies, executable path and independent check before promoting a new recipe to observed.

## Verification scope

The recorded classification covers software installation and its startup/import probe. It does not establish successful basin/site simulation, scientific validity, available forcing/observations, or calibration readiness. Installation files can be cleaned after testing; retain this record and the test logs.

## Lock (2026-12-01)

`kiss/locks/LPJmL/windows-x86_64.yaml` is the installation now: it builds tag v6.1.9
(commit `4595764150`, the engine the `testcase_2cell` reference was recorded with) with
the pinned MSYS2 UCRT64 gcc 16.2 against MSYS2's json-c and netCDF. The per-library
object lists of the upstream Makefiles (`src/<lib>/Makefile` OBJS, in the order of the
`src/Makefile` `libs` target) plus `lpjml.c` and `getbuild.c` are compiled with the
flags of `config/Makefile.gcc` minus `USE_UDUNITS` (the library needs its XML database
at a path compiled into it; the model only consults it for NetCDF inputs with units)
and minus `WITH_FPE` (the Windows branch names MSVC's control-word masks; trapping
changes no result), and linked as `binaries/LPJmL/source/repo/bin/lpjml.exe` with
`ws2_32` for the coupler sockets. The source's own `_WIN32` branches (the MSVC port)
carry the Windows system calls; the lock makes three one-line edits: the MSVC
preprocessor command `cl /E /nologo` in `include/lpj.h` and `fprintincludes.c` becomes
GNU `cpp`, and `types.h`'s MSVC-only `snprintf`-to-`sprintf_s` mapping is dropped. A
compat object supplies POSIX `erand48`/`seed48` (the glibc 48-bit LCG), so
`USE_RAND48` reproduces the reference's random sequence. The json-c/netCDF/HDF5 DLL
closure is copied beside the executable.

At run time `lpjml.exe` reads its `.cjson` configuration through `cpp`, which the
lock's toolchain provides under `binaries/LPJmL/.toolchain/msys2/root/ucrt64/bin`:
`tools/run_lpjml.py` and the reference case put that folder on PATH on Windows, name
the executable `lpjml.exe`, copy the engine and its DLLs into the case's `bin/`
(no symlink privilege) and accept the `lpjml.exe C Version 6.1.9` banner. Serial
build only (no MPI, no IMAGE coupler).
