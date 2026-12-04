# RZWQM2: Windows installation experience

This record is specific to Windows. Use the recipe for the current operating system; preserve macOS and Linux experience separately.

Latest recorded attempt: **needs-user** (2026-09-05T02:53:12+08:00; 57.3 seconds).
Provider: DeepSeek through GeoForge's installation-only HTTP/agent workflow; this was not a manual GUI click-through.

Independent installation check: cannot verify — a fortran model must have a binary, but the KI declares none — nothing to verify

This is an unresolved attempt, not proof that Windows cannot support the model. A missing dependency or executable path still needs diagnosis before assigning a user action.

Last agent request category: `download`.



## Next installation

Read this KI's SKILL.md, diagnostics and upstream installation documentation. No reviewed Windows-specific recipe has been embedded yet. Reproduce the real software and record its source revision, local dependencies, executable path and independent check before promoting a new recipe to observed.

## Verification scope

The recorded classification covers software installation and its startup/import probe. It does not establish successful basin/site simulation, scientific validity, available forcing/observations, or calibration readiness. Installation files can be cleaned after testing; retain this record and the test logs.

## Declared Windows contract (2026-11-22)

`kiss.windows.yaml` beside this record declares the Windows acquisition instead of leaving it to inference. It is `acquire.strategy: manual`: the official page https://www.ars.usda.gov/research/software/download/?softwareid=412&modecode=30-12-30-25 is a registration form behind a CAPTCHA, and GeoForge does not download from it. The expected product is `RZWQMrelease.exe`, the console engine of the USDA-ARS Windows release, installed at `KISSPATH_BINARIES/rzwqm2/RZWQMrelease.exe`; `preflight_check.py` and `tools/s8_execution/run_rzwqm2.py` both use that one path on Windows, and the manual lock `kiss/locks/RZWQM2/windows-x86_64.yaml` verifies the supplied file by structure (PE header, size). The exact archive name, size and hash of the release download are not known to the library and are not claimed.

The Linux engine `main_ryzen_patched` is a separate runtime with its own path. Renaming one executable to the other is never a valid installation. The `template_bengbu/bengbu_wheat` scenario that the KI's s7/s10 tools copy is a user-supplied, author-local project, not part of the official release (its DATA example library holds other scenarios such as Corn-Akron). Downloading the release does not satisfy that requirement.

This declaration records the contract. It is not an installation: the attempt label above stands until a verified Windows installation is observed, and a passing preflight would still only be a software probe, not scientific validation.
