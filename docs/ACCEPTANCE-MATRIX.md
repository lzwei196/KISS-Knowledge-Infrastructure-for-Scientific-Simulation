# Acceptance matrix

Generated 2026-11-23 by `tools/acceptance_matrix.py`. Regenerate it; do not edit by hand.

Five separate columns per KI and platform. They are never added together:

- **desktop**: what the Desktop shows on that platform (stage 8): `installable` only with a proven or manual lock; otherwise `unsupported (no lock)` or `unsupported (contract)`. Nothing is installed without a lock.
- **route**: what the library declares (proven lock, recipe, manual, inferred stub, none).
- **lock**: a proven lock under `kiss/locks` installs without any agent; `proven-tool-only` is proven by `tools/lock_prove.py` but provides its own interpreter, which Setup cannot rebind to yet; a draft is not used by the host.
- **contract**: what `ki_platform_lint` reads from `preflight_check.py` and the manifest. `unsupported` means blocking findings for that platform; Setup refuses to start an agent there.
- **software**: `verified-native` only from `docs/acceptance-evidence.yaml`. `probe-only` is a passed preflight or a `--version` answer; `interpreter-only` is a Python interpreter starting; `label-only` is an install note with no probe; `stub` is a preflight that accepted a non-executable (the host now refuses these, see stage 3). None of these is an installation. `lock-built` is a product built on the machine from a lock's pinned inputs whose bytes are not pinned.
- **science**: `reproduced` only from `docs/acceptance-evidence.yaml`.

## Windows summary (129 KIs)

| Column | Counts |
| --- | --- |
| desktop | installable 68, unsupported (no lock) 50, unsupported (contract) 11 |
| route | lock 68, recipe 8, stub 51, none 2 |
| lock | proven 63, manual 5, none 61 |
| contract | declared 44, undeclared 74, unsupported 11 |
| software | verified-native 4, probe-only 63, interpreter-only 24, needs-user 33, failed 1, not-installed 2, untested 2 |
| science | not-reproduced 1, untested 128 |

Blocking contract findings: declared-unsupported 10, linux-linker-probe 6, posix-shared-library 6, posix-site-packages 2, wine-required 1, posix-interpreter-path 1, manifest-binary-type 1.

## macOS summary (129 KIs)

| Column | Counts |
| --- | --- |
| desktop | unsupported (no lock) 124, unsupported (contract) 5 |
| route | recipe 98, manual 2, stub 28, none 1 |
| lock | none 129 |
| contract | declared 97, undeclared 27, unsupported 5 |
| software | label-only 42, untested 87 |
| science | untested 129 |

Blocking contract findings: linux-linker-probe 4, linux-shared-library 1.

## Linux summary (129 KIs)

| Column | Counts |
| --- | --- |
| desktop | unsupported (no lock) 129 |
| route | recipe 43, manual 2, stub 79, none 5 |
| lock | none 129 |
| contract | declared 45, undeclared 84 |
| software | untested 129 |
| science | untested 129 |

## Windows rows

| KI | desktop | route | lock | contract | blocking | software | science | software evidence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ADCIRC | unsupported (no lock) | stub | none | undeclared | - | interpreter-only | untested | windows install stress snapshot 2026-09-04: installed, probe 'runnable (pe) — Python 3.13.5' |
| Agrometeo_Quebec_Observations | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| Alpine3D | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-06: installed, probe 'runnable (pe) — <workspace>\\binaries\\Alpine3D\\source\\repo\\So' |
| Amanzi_ATS | unsupported (no lock) | stub | none | undeclared | - | probe-only | untested | windows install stress snapshot 2026-09-04: installed, probe 'runnable (script) — usage: run_amanzi.py [-h] --xml_file XML' |
| ANUGA | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-04: installed, probe 'runnable (python package) — all declared imports resolve' |
| APEX | installable | lock | manual | declared | - | needs-user | untested | windows install stress snapshot 2026-09-06: needs-user, probe 'APEX runtime/py stack is installed and probe-verified, but t' |
| APSIM | unsupported (no lock) | stub | none | undeclared | - | interpreter-only | untested | windows install stress snapshot 2026-09-04: installed, probe 'runnable (pe) — Python 3.11.0' |
| AquaCrop | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-04: installed, probe 'runnable (python package) — all declared imports resolve' |
| BIOME_BGC | unsupported (no lock) | stub | none | undeclared | - | interpreter-only | untested | windows install stress snapshot 2026-09-04: installed, probe 'runnable (pe) — Python 3.13.5' |
| BMI | unsupported (no lock) | none | none | undeclared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (python package) — all declared imports resolve' |
| CAESAR_Lisflood | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-06: installed, probe 'runnable (pe) — ##################################' |
| CaMa_Flood | installable | lock | proven | undeclared | - | interpreter-only | untested | windows install stress snapshot 2026-09-04: installed, probe 'runnable (pe) — Python 3.13.5' |
| CE_QUAL_W2 | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-06: installed, probe 'runnable (pe) — ran — still working after 25s (--version)' |
| Cell2Fire | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-06: installed, probe 'runnable (pe) — version: v1.0.1' |
| CISM | unsupported (no lock) | stub | none | undeclared | - | needs-user | untested | windows install stress snapshot 2026-09-04: needs-user, probe 'not found — nothing at <workspace>\\models\\CISM\\source\\repo\\b' |
| CLASSIC | unsupported (no lock) | stub | none | undeclared | - | needs-user | untested | windows install stress snapshot 2026-09-04: needs-user, probe 'not found — nothing at <workspace>\\binaries\\CLASSIC\\source\\r' |
| Climate_Projection | unsupported (no lock) | stub | none | undeclared | - | probe-only | untested | windows install stress snapshot 2026-09-04: installed, probe 'runnable (python package) — all declared imports resolve' |
| CLM5___CTSM | unsupported (contract) | stub | none | unsupported | declared-unsupported, linux-linker-probe | needs-user | untested | windows install stress snapshot 2026-09-04: needs-user, probe 'not found — nothing at <workspace>\\cesm\\src\\cesm-2.2.2\\cime\\' |
| COAWST | unsupported (contract) | stub | none | unsupported | declared-unsupported, posix-shared-library, posix-site-packages | needs-user | untested | windows install stress snapshot 2026-09-04: needs-user, probe 'not found — nothing at <workspace>\\binaries\\COAWST\\source\\re' |
| COSIPY | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-04: installed, probe 'runnable (python package) — all declared imports resolve' |
| CREST | unsupported (no lock) | stub | none | undeclared | - | interpreter-only | untested | windows install stress snapshot 2026-09-04: installed, probe 'runnable (pe) — Python 3.13.5' |
| CRHM | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (pe) — Unrecognized option "--version" given. Use o' |
| CWatM | installable | lock | proven | undeclared | - | interpreter-only | untested | windows install stress snapshot 2026-09-04: installed, probe 'runnable (pe) — Python 3.13.5' |
| Daisy | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-06: installed, probe 'runnable (pe) — Daisy crop/soil simulation version 7.1.14. (' |
| DART | unsupported (no lock) | stub | none | undeclared | - | needs-user | untested | windows install stress snapshot 2026-09-04: needs-user, probe 'cannot verify — a fortran model must have a binary, but the ' |
| DayCent | installable | lock | manual | undeclared | - | needs-user | untested | windows install stress snapshot 2026-09-04: needs-user, probe 'not found — nothing at <workspace>\\binaries\\DayCent\\source\\r' |
| Delft3D | unsupported (no lock) | stub | none | undeclared | - | interpreter-only | untested | windows install stress snapshot 2026-09-04: installed, probe 'runnable (pe) — Python 3.13.5' |
| dfnWorks | unsupported (no lock) | stub | none | undeclared | - | needs-user | untested | windows install stress snapshot 2026-09-04: needs-user, probe 'cannot verify — a c++/c/python model must have a binary, but' |
| DHSVM | unsupported (no lock) | stub | none | undeclared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (pe) — <workspace>\\binaries\\DHSVM\\source\\repo\\build' |
| DLBreach | unsupported (no lock) | stub | none | undeclared | - | needs-user | untested | windows install stress snapshot 2026-09-04: needs-user, probe 'not found — nothing at <workspace>\\model\\dlbreach\\bin\\DLBrea' |
| DNDC | installable | lock | manual | undeclared | - | probe-only | untested | windows install stress snapshot 2026-09-06: installed, probe 'runnable (pe) — ran — still working after 25s (--version)' |
| DSSAT | installable | lock | proven | declared | - | not-installed | untested | docs/MULTIMODEL_WINDOWS_GUI_TEST_2026-10-17.md (2026-10-17) |
| DualSPHysics | unsupported (no lock) | stub | none | undeclared | - | interpreter-only | untested | windows install stress snapshot 2026-09-04: installed, probe 'runnable (pe) — Python 3.13.5' |
| DuMux | unsupported (no lock) | stub | none | undeclared | - | needs-user | untested | windows install stress snapshot 2026-09-04: needs-user, probe 'not found — nothing at <workspace>\\binaries\\DuMux\\dumux_real' |
| EF5 | installable | lock | proven | undeclared | - | interpreter-only | untested | windows install stress snapshot 2026-09-04: installed, probe 'runnable (pe) — Python 3.13.5' |
| ELM | unsupported (no lock) | stub | none | undeclared | - | needs-user | untested | windows install stress snapshot 2026-09-04: needs-user, probe 'cannot verify — a fortran model must have a binary, but the ' |
| Elmer_Ice | unsupported (contract) | stub | none | unsupported | declared-unsupported, posix-shared-library, posix-site-packages | needs-user | untested | windows install stress snapshot 2026-09-04: needs-user, probe 'not found — nothing at <workspace>\\bin\\bin\\ElmerSolver' |
| ELMFIRE | unsupported (no lock) | stub | none | undeclared | - | interpreter-only | untested | windows install stress snapshot 2026-09-04: installed, probe 'runnable (pe) — Python 3.13.5' |
| EPANET | installable | lock | proven | undeclared | - | verified-native | untested | docs/MULTIMODEL_WINDOWS_GUI_TEST_2026-10-17.md (2026-10-17) |
| EPIC | unsupported (no lock) | stub | none | undeclared | - | needs-user | untested | windows install stress snapshot 2026-09-04: needs-user, probe 'cannot verify — a fortran model must have a binary, but the ' |
| ESMF | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-06: installed, probe 'runnable (pe) — ESMF_VERSION_STRING:       8.4.0' |
| FATES | unsupported (no lock) | stub | none | undeclared | - | needs-user | untested | windows install stress snapshot 2026-09-04: needs-user, probe 'not found — nothing at <workspace>\\cesm\\scratch\\test_fates\\b' |
| FloPy | installable | lock | proven | undeclared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (python package) — all declared imports resolve' |
| ForeFire | unsupported (no lock) | stub | none | undeclared | - | interpreter-only | untested | windows install stress snapshot 2026-09-04: installed, probe 'runnable (pe) — Python 3.13.5' |
| FSM2 | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-07: installed, probe 'runnable (pe) — At line 128 of file FSM2_PARAMS.F90 (unit = ' |
| GemPy | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (python package) — all declared imports resolve' |
| GeoClaw | unsupported (no lock) | stub | none | undeclared | - | interpreter-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (pe) — Python 3.13.5' |
| GEOPHIRES | installable | lock | proven | undeclared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (python package) — all declared imports resolve' |
| GEOtop | unsupported (no lock) | stub | none | undeclared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (pe) — geotop:STATEMENT:' |
| GIFMod | unsupported (no lock) | stub | none | undeclared | - | needs-user | untested | windows install stress snapshot 2026-09-05: needs-user, probe 'cannot verify — a c++ model must have a binary, but the KI d' |
| GLM | installable | lock | proven | undeclared | - | interpreter-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (pe) — Python 3.13.5' |
| GR4J___airGR | unsupported (no lock) | stub | none | undeclared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (script) — During startup - Warning messages:' |
| GSFLOW | installable | lock | proven | undeclared | - | interpreter-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (pe) — Python 3.13.5' |
| HEC_HMS | installable | lock | proven | undeclared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (script) — usage: run_hec_hms.py [-h] --forcing_csv' |
| HEC_RAS | unsupported (contract) | stub | none | unsupported | posix-shared-library, wine-required | needs-user | untested | windows install stress snapshot 2026-09-05: needs-user, probe 'cannot verify — a fortran model must have a binary, but the ' |
| HexWatershed | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-06: installed, probe 'runnable (pe) — Start to run ecosystem model!' |
| HYDAT_Observations | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| HydroCNHS | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (python package) — all declared imports resolve' |
| HydroTrend | unsupported (no lock) | stub | none | undeclared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (pe) — HydroTrend version 3.0.5' |
| HYPE | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-06: installed, probe 'runnable (pe) — ran — still working after 25s (--version)' |
| icepack | unsupported (contract) | stub | none | unsupported | declared-unsupported, posix-interpreter-path | needs-user | untested | windows install stress snapshot 2026-09-05: needs-user, probe 'cannot verify — the KI declares nothing to run — no executab' |
| ISSM | unsupported (contract) | stub | none | unsupported | declared-unsupported, linux-linker-probe, posix-shared-library | needs-user | untested | windows install stress snapshot 2026-09-05: needs-user, probe 'cannot verify — a c++ model must have a binary, but the KI d' |
| KINEROS2 | installable | lock | proven | undeclared | - | interpreter-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (pe) — Python 3.11.0' |
| Landlab | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (python package) — all declared imports resolve' |
| LDNDC | unsupported (no lock) | stub | none | undeclared | - | needs-user | untested | windows install stress snapshot 2026-09-05: needs-user, probe 'not found — nothing at <workspace>\\model\\ldndc\\ldndc-1.37.li' |
| LISFLOOD | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-06: installed, probe 'runnable (python package) — all declared imports resolve' |
| Lohmann_Routing | unsupported (no lock) | stub | none | undeclared | - | needs-user | untested | windows install stress snapshot 2026-09-05: needs-user, probe 'not found — nothing at <workspace>\\binaries\\route_1.0\\src\\ro' |
| LPJ_GUESS | unsupported (no lock) | stub | none | undeclared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (python package) — all declared imports resolve' |
| LPJmL | unsupported (no lock) | stub | none | undeclared | - | needs-user | untested | windows install stress snapshot 2026-09-05: needs-user, probe 'cannot verify — a c model must have a binary, but the KI dec' |
| MARRMoT | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-07: installed, probe 'runnable (pe) — GNU Octave (x86_64-w64-mingw32) version 11.3' |
| mHM | unsupported (no lock) | stub | none | undeclared | - | needs-user | untested | windows install stress snapshot 2026-09-05: needs-user, probe 'cannot verify — a fortran model must have a binary, but the ' |
| mizuRoute | unsupported (contract) | stub | none | unsupported | declared-unsupported, linux-linker-probe | needs-user | untested | windows install stress snapshot 2026-09-05: needs-user, probe 'cannot verify — a fortran model must have a binary, but the ' |
| MODFLOW6 | installable | lock | proven | declared | - | verified-native | untested | models/MODFLOW6/kiss.windows.x86_64.yaml (2026-11-14) |
| MOM6 | unsupported (contract) | stub | none | unsupported | declared-unsupported, linux-linker-probe, posix-shared-library | needs-user | untested | windows install stress snapshot 2026-09-05: needs-user, probe 'not found — nothing at <workspace>\\binaries\\MOM6\\source\\repo' |
| MONICA | installable | lock | proven | undeclared | - | needs-user | untested | windows install stress snapshot 2026-09-05: needs-user, probe 'cannot verify — a c++ model must have a binary, but the KI d' |
| MOSART | installable | lock | proven | undeclared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (python package) — all declared imports resolve' |
| Noah_MP | unsupported (contract) | stub | none | unsupported | declared-unsupported, linux-linker-probe | needs-user | untested | windows install stress snapshot 2026-09-05: needs-user, probe 'not found — nothing at <workspace>\\binaries\\Noah_MP\\source\\h' |
| OGGM | installable | lock | proven | undeclared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (python package) — all declared imports resolve' |
| openAMUNDSEN | installable | lock | proven | undeclared | - | interpreter-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (pe) — Python 3.13.5' |
| OpenFOAM | unsupported (no lock) | stub | none | undeclared | - | needs-user | untested | windows install stress snapshot 2026-09-05: needs-user, probe " of the attempt. I'll leave a note but not fight for deletio" |
| OpenGeoSys | installable | lock | proven | undeclared | - | interpreter-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (pe) — Python 3.11.0' |
| OpenHydroQual | unsupported (no lock) | stub | none | undeclared | - | needs-user | untested | windows install stress snapshot 2026-09-06: needs-user, probe 'OpenHydroQual cannot be compiled on this machine yet because' |
| ParFlow | unsupported (no lock) | stub | none | undeclared | - | needs-user | untested | windows install stress snapshot 2026-09-05: needs-user, probe 'not found — nothing at <workspace>\\binaries\\parflow\\install\\' |
| PCR_GLOBWB_2 | installable | lock | proven | undeclared | - | interpreter-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (pe) — Python 3.13.5' |
| PFLOTRAN | unsupported (contract) | stub | none | unsupported | declared-unsupported, linux-linker-probe, posix-shared-library | needs-user | untested | windows install stress snapshot 2026-09-05: needs-user, probe 'not found — nothing at <workspace>\\models\\PFLOTRAN\\source\\re' |
| PHREEQC | installable | lock | proven | undeclared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (pe) — ran — still working after 25s (--version)' |
| PIHM | unsupported (no lock) | stub | none | undeclared | - | probe-only | untested | windows install stress snapshot 2026-09-06: installed, probe 'runnable (pe) — MM-PIHM Version 1.0.0' |
| PISM | unsupported (no lock) | stub | none | undeclared | - | interpreter-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (pe) — Python 3.13.5' |
| PorePy | installable | lock | proven | undeclared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (python package) — all declared imports resolve' |
| PRMS | installable | lock | proven | undeclared | - | interpreter-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (pe) — Python 3.13.5' |
| PyAEZ | installable | lock | proven | undeclared | - | probe-only | untested | windows install stress snapshot 2026-09-06: installed, probe 'runnable (python package) — all declared imports resolve' |
| pyBadlands | installable | lock | proven | undeclared | - | probe-only | untested | windows install stress snapshot 2026-09-06: installed, probe 'runnable (python package) — all declared imports resolve' |
| PyDeltaRCM | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (python package) — all declared imports resolve' |
| pyGIMLi | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (python package) — all declared imports resolve' |
| PyMT | unsupported (no lock) | none | none | undeclared | - | probe-only | untested | windows install stress snapshot 2026-09-06: installed, probe 'runnable (python package) — all declared imports resolve' |
| pySTEPS | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (python package) — all declared imports resolve' |
| PySWMM | installable | lock | proven | undeclared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (python package) — all declared imports resolve' |
| Pywr | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (python package) — all declared imports resolve' |
| QUINCY | unsupported (no lock) | stub | none | undeclared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (python package) — all declared imports resolve' |
| RAPID | unsupported (no lock) | recipe | none | declared | - | failed | untested | windows install stress snapshot 2026-09-06: failed, probe 'not found — nothing at <workspace>\\binaries\\RAPID\\source\\rep' |
| Raven | installable | lock | proven | undeclared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (pe) — ============================================' |
| RHESSys | unsupported (no lock) | recipe | none | declared | - | probe-only | untested | windows install stress snapshot 2026-09-06: installed, probe 'runnable (pe) — FATAL ERROR: in construct_command_line optio' |
| Ribasim | installable | lock | proven | undeclared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (script) — usage: run_ribasim.py [-h] [--toml_path ' |
| ROMS | unsupported (no lock) | stub | none | undeclared | - | needs-user | untested | windows install stress snapshot 2026-09-05: needs-user, probe 'not found — nothing at <workspace>\\binaries\\ROMS\\source\\repo' |
| RZWQM2 | installable | lock | manual | declared | - | needs-user | untested | windows install stress snapshot 2026-09-05: needs-user, probe 'cannot verify — a fortran model must have a binary, but the ' |
| SFINCS | unsupported (no lock) | stub | none | undeclared | - | interpreter-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (pe) — Python 3.13.5' |
| SHAW | installable | lock | proven | undeclared | - | verified-native | not-reproduced | docs/MULTIMODEL_WINDOWS_GUI_TEST_2026-10-17.md (2026-10-18) |
| SimFire | unsupported (no lock) | recipe | none | declared | - | probe-only | untested | windows install stress snapshot 2026-09-06: installed, probe 'runnable (python package) — all declared imports resolve' |
| SimPEG | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (python package) — all declared imports resolve' |
| SNOWPACK | installable | lock | proven | undeclared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (pe) — Snowpack version 20260905.b324cbd compiled o' |
| SUMMA | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-06: installed, probe 'runnable (pe) — --------------------------------------------' |
| SuperflexPy | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (python package) — all declared imports resolve' |
| SWAN | installable | lock | proven | undeclared | - | interpreter-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (pe) — Python 3.13.5' |
| SWAP | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-06: installed, probe 'runnable (pe) — running swap ....' |
| SWAT_Plus | unsupported (no lock) | recipe | none | declared | - | probe-only | untested | windows install stress snapshot 2026-09-06: installed, probe 'runnable (pe) — SWAT+' |
| SWMM | installable | lock | proven | declared | - | interpreter-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (pe) — Python 3.13.5' |
| TELEMAC_MASCARET | unsupported (no lock) | recipe | none | declared | - | probe-only | untested | windows install stress snapshot 2026-09-06: installed, probe 'runnable (pe) — 2D VERSION 9.1 FORTRAN 2003' |
| TOPMODEL | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (pe) — exit 0, no output' |
| TopoFlow | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-06: installed, probe 'runnable (python package) — all declared imports resolve' |
| tRIBS | unsupported (no lock) | stub | none | undeclared | - | interpreter-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (pe) — Python 3.13.5' |
| TRIGRS | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-06: installed, probe 'runnable (pe) — TRIGRS: Transient Rainfall Infiltration' |
| VELMA | installable | lock | manual | undeclared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (script) — usage: run_velma.py [-h] --mode {simulat' |
| VIC | installable | lock | proven | declared | - | verified-native | untested | models/VIC/docs/install.windows.md (2026-10-01) |
| WASP | installable | lock | proven | undeclared | - | probe-only | untested | windows install stress snapshot 2026-09-04: installed, probe 'runnable (script) — usage: run_wasp.py [-h] --mode {simulate' |
| wflow | unsupported (no lock) | stub | none | undeclared | - | probe-only | untested | windows install stress snapshot 2026-09-06: installed, probe 'runnable (julia package) — Julia project loads Wflow via <wo' |
| WOFOST | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (python package) — all declared imports resolve' |
| WRF | unsupported (no lock) | stub | none | undeclared | - | needs-user | untested | windows install stress snapshot 2026-09-05: needs-user, probe 'cannot verify — a fortran model must have a binary, but the ' |
| WRF_Hydro | unsupported (contract) | recipe | none | unsupported | declared-unsupported, manifest-binary-type | not-installed | untested | docs/MULTIMODEL_WINDOWS_GUI_TEST_2026-10-17.md (2026-10-17) |
| WSIMOD | installable | lock | proven | declared | - | probe-only | untested | windows install stress snapshot 2026-09-05: installed, probe 'runnable (python package) — all declared imports resolve' |

## macOS rows

| KI | desktop | route | lock | contract | blocking | software | science | software evidence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ADCIRC | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| Agrometeo_Quebec_Observations | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| Alpine3D | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| Amanzi_ATS | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| ANUGA | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| APEX | unsupported (no lock) | manual | none | declared | - | untested | untested | no record |
| APSIM | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| AquaCrop | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| BIOME_BGC | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| BMI | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| CAESAR_Lisflood | unsupported (contract) | recipe | none | unsupported | linux-linker-probe | untested | untested | no record |
| CaMa_Flood | unsupported (no lock) | stub | none | undeclared | - | label-only | untested | docs/install.macos.md hand-written note |
| CE_QUAL_W2 | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| Cell2Fire | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| CISM | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| CLASSIC | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| Climate_Projection | unsupported (no lock) | stub | none | undeclared | - | label-only | untested | docs/install.macos.md hand-written note |
| CLM5___CTSM | unsupported (contract) | recipe | none | unsupported | linux-linker-probe | untested | untested | no record |
| COAWST | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| COSIPY | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| CREST | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| CRHM | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| CWatM | unsupported (no lock) | stub | none | undeclared | - | label-only | untested | docs/install.macos.md hand-written note |
| Daisy | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| DART | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| DayCent | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| Delft3D | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| dfnWorks | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| DHSVM | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| DLBreach | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| DNDC | unsupported (no lock) | none | none | undeclared | - | untested | untested | no record |
| DSSAT | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| DualSPHysics | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| DuMux | unsupported (no lock) | stub | none | undeclared | - | label-only | untested | docs/install.macos.md hand-written note |
| EF5 | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| ELM | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| Elmer_Ice | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| ELMFIRE | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| EPANET | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| EPIC | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| ESMF | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| FATES | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| FloPy | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| ForeFire | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| FSM2 | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| GemPy | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| GeoClaw | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| GEOPHIRES | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| GEOtop | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| GIFMod | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| GLM | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| GR4J___airGR | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| GSFLOW | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| HEC_HMS | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| HEC_RAS | unsupported (contract) | stub | none | unsupported | linux-shared-library | untested | untested | no record |
| HexWatershed | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| HYDAT_Observations | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| HydroCNHS | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| HydroTrend | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| HYPE | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| icepack | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| ISSM | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| KINEROS2 | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| Landlab | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| LDNDC | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| LISFLOOD | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| Lohmann_Routing | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| LPJ_GUESS | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| LPJmL | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| MARRMoT | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| mHM | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| mizuRoute | unsupported (contract) | recipe | none | unsupported | linux-linker-probe | untested | untested | no record |
| MODFLOW6 | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| MOM6 | unsupported (contract) | stub | none | unsupported | linux-linker-probe | untested | untested | no record |
| MONICA | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| MOSART | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| Noah_MP | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| OGGM | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| openAMUNDSEN | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| OpenFOAM | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| OpenGeoSys | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| OpenHydroQual | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| ParFlow | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| PCR_GLOBWB_2 | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| PFLOTRAN | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| PHREEQC | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| PIHM | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| PISM | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| PorePy | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| PRMS | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| PyAEZ | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| pyBadlands | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| PyDeltaRCM | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| pyGIMLi | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| PyMT | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| pySTEPS | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| PySWMM | unsupported (no lock) | stub | none | undeclared | - | label-only | untested | docs/install.macos.md hand-written note |
| Pywr | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| QUINCY | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| RAPID | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| Raven | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| RHESSys | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| Ribasim | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| ROMS | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| RZWQM2 | unsupported (no lock) | manual | none | declared | - | untested | untested | no record |
| SFINCS | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| SHAW | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| SimFire | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| SimPEG | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| SNOWPACK | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| SUMMA | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| SuperflexPy | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| SWAN | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| SWAP | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| SWAT_Plus | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| SWMM | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| TELEMAC_MASCARET | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| TOPMODEL | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| TopoFlow | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| tRIBS | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| TRIGRS | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| VELMA | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| VIC | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| WASP | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| wflow | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| WOFOST | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| WRF | unsupported (no lock) | recipe | none | declared | - | label-only | untested | docs/install.macos.md hand-written note |
| WRF_Hydro | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| WSIMOD | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |

## Linux rows

| KI | desktop | route | lock | contract | blocking | software | science | software evidence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ADCIRC | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| Agrometeo_Quebec_Observations | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| Alpine3D | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| Amanzi_ATS | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| ANUGA | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| APEX | unsupported (no lock) | manual | none | declared | - | untested | untested | no record |
| APSIM | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| AquaCrop | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| BIOME_BGC | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| BMI | unsupported (no lock) | none | none | undeclared | - | untested | untested | no record |
| CAESAR_Lisflood | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| CaMa_Flood | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| CE_QUAL_W2 | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| Cell2Fire | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| CISM | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| CLASSIC | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| Climate_Projection | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| CLM5___CTSM | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| COAWST | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| COSIPY | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| CREST | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| CRHM | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| CWatM | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| Daisy | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| DART | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| DayCent | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| Delft3D | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| dfnWorks | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| DHSVM | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| DLBreach | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| DNDC | unsupported (no lock) | none | none | undeclared | - | untested | untested | no record |
| DSSAT | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| DualSPHysics | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| DuMux | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| EF5 | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| ELM | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| Elmer_Ice | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| ELMFIRE | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| EPANET | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| EPIC | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| ESMF | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| FATES | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| FloPy | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| ForeFire | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| FSM2 | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| GemPy | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| GeoClaw | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| GEOPHIRES | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| GEOtop | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| GIFMod | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| GLM | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| GR4J___airGR | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| GSFLOW | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| HEC_HMS | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| HEC_RAS | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| HexWatershed | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| HYDAT_Observations | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| HydroCNHS | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| HydroTrend | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| HYPE | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| icepack | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| ISSM | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| KINEROS2 | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| Landlab | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| LDNDC | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| LISFLOOD | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| Lohmann_Routing | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| LPJ_GUESS | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| LPJmL | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| MARRMoT | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| mHM | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| mizuRoute | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| MODFLOW6 | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| MOM6 | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| MONICA | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| MOSART | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| Noah_MP | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| OGGM | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| openAMUNDSEN | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| OpenFOAM | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| OpenGeoSys | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| OpenHydroQual | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| ParFlow | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| PCR_GLOBWB_2 | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| PFLOTRAN | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| PHREEQC | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| PIHM | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| PISM | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| PorePy | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| PRMS | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| PyAEZ | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| pyBadlands | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| PyDeltaRCM | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| pyGIMLi | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| PyMT | unsupported (no lock) | none | none | undeclared | - | untested | untested | no record |
| pySTEPS | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| PySWMM | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| Pywr | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| QUINCY | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| RAPID | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| Raven | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| RHESSys | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| Ribasim | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| ROMS | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| RZWQM2 | unsupported (no lock) | manual | none | declared | - | untested | untested | no record |
| SFINCS | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| SHAW | unsupported (no lock) | none | none | undeclared | - | untested | untested | no record |
| SimFire | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| SimPEG | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| SNOWPACK | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| SUMMA | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| SuperflexPy | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| SWAN | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| SWAP | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| SWAT_Plus | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| SWMM | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| TELEMAC_MASCARET | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| TOPMODEL | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| TopoFlow | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| tRIBS | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| TRIGRS | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| VELMA | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| VIC | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| WASP | unsupported (no lock) | none | none | undeclared | - | untested | untested | no record |
| wflow | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| WOFOST | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| WRF | unsupported (no lock) | stub | none | undeclared | - | untested | untested | no record |
| WRF_Hydro | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
| WSIMOD | unsupported (no lock) | recipe | none | declared | - | untested | untested | no record |
