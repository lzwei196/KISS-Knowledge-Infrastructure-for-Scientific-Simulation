# OpenFOAM: Windows installation experience

This record is specific to Windows. Use the recipe for the current operating system; preserve macOS and Linux experience separately.

Latest recorded attempt: **needs-user** (2026-09-05T01:34:35+08:00; 100.3 seconds).
Provider: DeepSeek through GeoForge's installation-only HTTP/agent workflow; this was not a manual GUI click-through.

Independent installation check:  of the attempt. I'll leave a note but not fight for deletion since no deletion tool exists. Let me verify the tree integrity and record the definitive environment blockers.

Let me now produce the structured setup request — this is the mandated action when a missing shared/system toolchain + protected environment requires a person. This is precisely option severity for an installation-only test where native Windows cannot host OpenFOAM-dev at all.

Let me create the structured setup request with clear, actionable options for the human.

First, let me update the project progress.
`> report_project_progress(stage='software', status='failed', summary='OpenFOAM-dev (9,257 C++ files, POSIX)`
Now let me create the structured setup request. This is the sanctioned path: the missing/runtime toolchain (a POSIX Linux environment capable of running the official OpenFOAM binaries) is a system-level resource that only a human can provide by either (a) installing WSL with Ubuntu plus OpenFOAM, or (b) making a prebuilt Linux OpenFOAM container/files available, or (c) pointing at a Linux host. Each requires system privilege/protected resource access outside the sandbox.

Let me build the most actionable request.
`> request_user_action(kind='choice', title='OpenFOAM needs a POSIX/Linux runtime that this Windows san)`
I have escalated via a structured setup request, which is the correct and mandated disposition for this test. Let me verify the workspace is left in a clean, honest state and summarize.

Let me confirm what remains in the workspace root (the throwaway scratch files and the genuine source tree).
`> list_work_files(subdir='OpenFOAM-dev')`

setup agent failed: FileNotFoundError: [WinError 3] 系统找不到指定的路径。: 'D:\\BaiduNetdiskDownload\\kiss-source-v0.6.9-windows\\kiss\\_stress_deepseek_windows_0652_install_only\\installs\\OpenFOAM\\OpenFOAM-dev\\applications\\modules\\multiphaseEuler\\momentumTransportModels\\kineticTheoryModels\\frictionalStressModel\\JohnsonJacksonSchaeffer'


This is an unresolved attempt, not proof that Windows cannot support the model. A missing dependency or executable path still needs diagnosis before assigning a user action.

Last agent request category: `choice`.



## Next installation

Read this KI's SKILL.md, diagnostics and upstream installation documentation. No reviewed Windows-specific recipe has been embedded yet. Reproduce the real software and record its source revision, local dependencies, executable path and independent check before promoting a new recipe to observed.

## Verification scope

The recorded classification covers software installation and its startup/import probe. It does not establish successful basin/site simulation, scientific validity, available forcing/observations, or calibration readiness. Installation files can be cleaned after testing; retain this record and the test logs.

## Windows (2026-12-04): proven lock from blueCFD-Core 2024-1

The OpenFOAM Foundation offers Windows only through WSL; the ESI code line's native MinGW
build is a different code line without `foamRun`. The only native build of the Foundation
line is blueCAPE's blueCFD-Core 2024-1 (OpenFOAM 12, MinGW-w64, `mingw_w64Gcc122DPInt32Opt`).
`kiss/locks/OpenFOAM/windows-x86_64.yaml` (proven 2026-12-04) installs it without running
its installer:

- artifacts: the GitHub release asset `blueCFD-Core-2024-1-win64-setup.exe` (Inno Setup
  5.4.2, 1,230,349,717 bytes, sha256 `7f2d0366...5baa`; upstream publishes SHA-1
  `87a16cd4...6cee7`) and innoextract 1.9 (GitHub release zip, sha256 `6989342c...3065`);
- innoextract unpacks only OpenFOAM-12 `etc`, `bin` and `platforms` (foamRun, blockMesh and
  every library), the ThirdParty-12 libraries, the gcc 12.2.0 runtime DLLs, MS-MPI 10.1.2,
  four MSYS2 MinGW DLLs the binaries import (`libintl-8`, `libiconv-2`, `libparmetis`,
  `libmetis`) and blueCFD's `setvars_OF12.bat`; ParaView, tutorials, sources, wmake and the
  MSYS2 shell are left out. A step lifts the `{app}` tree to
  `binaries/OpenFOAM/blueCFD-Core-2024-1`, deletes the .pdb debug symbols and the installer
  copy (about 700 MB remain);
- the product is `blueCFD-Core-2024-1/OpenFOAM-12/platforms/mingw_w64Gcc122DPInt32Opt/bin/foamRun.exe`;
  the probes load all 156 OpenFOAM/ThirdParty libraries and run `blockMesh`, `checkMesh`,
  `foamRun` and `foamDictionary -help`.

Environment: the KI does not source `etc/bashrc` through bash on Windows. Sourcing it through
blueCFD's MSYS2 bash works but took 2 to over 4 minutes per call on the test machine (once
past a 240 s timeout). `tools/run_openfoam.py` `bluecfd_environment` sets what blueCFD's own
`setvars_OF12.bat` sets for Windows programs (WM_*/FOAM_* variables; PATH with MS-MPI, the
applications, the gcc runtime, `msys64/mingw64/bin` and the library folders), derived from the
tree beside `etc/bashrc`; the preflight, `tools/generate_mesh.py` and the cavity case use it.
Without `msys64/mingw64/bin` on PATH every OpenFOAM program stops at start with 0xC0000135
(`libtre-5.dll` needs `libintl-8.dll`).

Checked 2026-12-04: preflight 29 of 29 against the proven prefix; `test_cases/cavity` passes
twice (exit 0) against OpenFOAM 12's own recorded values (`expected.json` `engine_variants`),
which are within 0.64 % of the OpenFOAM-dev values. Serial runs only: MS-MPI's `mpiexec` and
`smpd` are unpacked but the MS-MPI service is not installed, so `--np` above 1 is not covered.
