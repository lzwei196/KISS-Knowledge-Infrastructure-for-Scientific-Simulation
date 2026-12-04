# QUINCY: Windows installation experience

This record is specific to Windows. Use the recipe for the current operating system; preserve macOS and Linux experience separately.

Latest recorded attempt: **installed** (2026-09-05T02:41:43+08:00; 103.5 seconds).
Provider: DeepSeek through GeoForge's installation-only HTTP/agent workflow; this was not a manual GUI click-through.

Independent installation check: runnable (python package) — all declared imports resolve

## Next installation

Read this KI's SKILL.md, diagnostics and upstream installation documentation. No reviewed Windows-specific recipe has been embedded yet. Reproduce the real software and record its source revision, local dependencies, executable path and independent check before promoting a new recipe to observed.

## Verification scope

The recorded classification covers software installation and its startup/import probe. It does not establish successful basin/site simulation, scientific validity, available forcing/observations, or calibration readiness. Installation files can be cleaned after testing; retain this record and the test logs.

## Lock (2026-12-02)

`kiss/locks/QUINCY/windows-x86_64.yaml` is the installation now: it builds the public
release qs-2026.04-public (commit `2851ba31`, the KI's engine version) with the pinned
MSYS2 UCRT64 gfortran 16.2, replaying `compile_quincy.sh gs` without bash or make: the
`dsl4jsb.py` preprocessor (run with the pinned Python) expands the DSL sources into
`build/src_dsl4jsb`, the Makefile's source folders are compiled in module order at the
g-standard flags (`-O2 -cpp -ffree-line-length-0 -D__QUINCY_STANDALONE__`;
`-march=native` dropped so the product does not depend on the building CPU) and linked as
`qs.bin` (text-output build, no netCDF) with the gfortran DLLs beside it. The engine root
the KI's tools expect (`QUINCY_ENGINE_ROOT`: `src/data`, `src/src`,
`src/x86_64-gfortran/bin/qs.bin`, `run_builtin_*`) is `binaries/QUINCY/engine`; the lock
runs the two built-in self-tests once after the build into `run_builtin_test_canopy` and
`run_builtin_test_radiation`, and the preflight's reference check reproduces both byte
for byte through `tools/run_quincy_engine.py` (10 and 2 files). Started without a
namelist the engine prints `Start QUINCY model Init` and its error banner, which is the
install probe. No netCDF-output build; site runs need the user's FLUXNET data as before.
