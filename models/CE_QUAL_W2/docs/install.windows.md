# CE_QUAL_W2: Windows installation experience

This record is specific to Windows. Use the recipe for the current operating system; preserve macOS and Linux experience separately.

Latest recorded attempt: **installed** (2026-09-06T10:11:04+08:00; 252.8 seconds).
Provider: DeepSeek through GeoForge's installation-only HTTP/agent workflow; this was not a manual GUI click-through.

Independent installation check: runnable (pe) — ran — still working after 25s (--version)

Reported executable: `<workspace>\binaries\ce_qual_w2\bin\w2_v5.exe`.

## Recipe and fixes

Read [`../kiss.windows.yaml`](../kiss.windows.yaml) for the executable contract, pinned sources and dependencies. The same recipe is retained in the legacy shared manifest for older GeoForge versions.

OBSERVED on Windows on 2026-11-29: the lock now installs the official PSU
CE-QUAL-W2 Version 5.0 (Beta, archive dated 2025-09-22) executable as
`bin/w2_v5.exe`; it ran the KI's DeGray reference case to "Normal termination"
at JDAY 358 in about 100 s. It is a GUI-subsystem (QuickWin) build: it writes
nothing to stdout, keeps its Run Status window open after termination and shows
run-time errors in a dialog, so `run_w2.py` and the reference script watch
`snp.opt` (termination line) and `w2.err` (stop reason) and end the process
through `ki_tools_common.windowed_engine`. The output folders a case's
configuration names (`DeGrayFish_habitat`, `DeGraydiag`) are created before the
run; the official example ships them empty.

Until 2026-11-29 the recipe deployed ERDC's 4.5 build (w2_v45_64.exe, Intel
compiler 2021, build date 2022-04-26) under the v5 name. It loads and writes
W2CodeCompilerVersion.opt, but it cannot read the v5 control file of the DeGray
case (forrtl severe 59 at input.F90:975 from AERATE, shown in a dialog), so the
reference run only ended by timeout. The 2026-09-06 observation above was of
that build.

## Verification scope

The recorded classification covers software installation and its startup/import probe. It does not establish successful basin/site simulation, scientific validity, available forcing/observations, or calibration readiness. Installation files can be cleaned after testing; retain this record and the test logs.
