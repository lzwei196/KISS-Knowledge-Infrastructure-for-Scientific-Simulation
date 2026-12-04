# APSIM: Windows installation experience

This record is specific to Windows. Use the recipe for the current operating system; preserve macOS and Linux experience separately.

Latest recorded attempt: **installed** (2026-09-04T21:40:24+08:00; 464.5 seconds).
Provider: DeepSeek through GeoForge's installation-only HTTP/agent workflow; this was not a manual GUI click-through.

Independent installation check: runnable (pe) — Python 3.11.0

## Next installation

Read this KI's SKILL.md, diagnostics and upstream installation documentation. No reviewed Windows-specific recipe has been embedded yet. Reproduce the real software and record its source revision, local dependencies, executable path and independent check before promoting a new recipe to observed.

## Verification scope

The recorded classification covers software installation and its startup/import probe. It does not establish successful basin/site simulation, scientific validity, available forcing/observations, or calibration readiness. Installation files can be cleaned after testing; retain this record and the test logs.

## Lock (2026-12-01)

`kiss/locks/APSIM/windows-x86_64.yaml` is the installation now. It pins the last
ApsimX master commit that still targets net8.0 (`9b1e6c5eac`, 2026-05-25; the next
commit moved the tree to net10.0, which the KI contract does not name) as a
GitHub commit archive restricted to the projects the CLI needs (APSIM.Cli,
APSIM.Core, APSIM.Shared, APSIM.Interop, APSIM.Documentation, Models,
DeepCloner.Core, the vendored `packages` folder and NuGet.config), and the
Microsoft .NET SDK 8.0.428 win-x64 zip (SHA-256 pinned; Microsoft publishes the
SHA-512, verified) as the toolchain under `binaries/APSIM/.toolchain/dotnet`.
The single build step is `dotnet build -c Release APSIM.Cli/APSIM.Cli.csproj`
with `DOTNET_ROOT`, `DOTNET_CLI_HOME` and `NUGET_PACKAGES` inside the prefix,
telemetry and first-run experience off, `-p:NuGetAudit=false` (APSIM.Cli treats
NU1902 advisories on the pinned MessagePack 3.1.4 as errors) and
`-p:UseSharedCompilation=false` (no compiler server survives the install to hold
the prefix open). The NuGet closure is restored from nuget.org at install time
and is not pinned by hash; the restored packages, the CLI home and the `obj`
trees are removed after the build. Product: `source/repo/bin/Release/net8.0/apsim.exe`
(framework-dependent apphost; `apsim --help` prints `apsim 1.0.0` and the `run`
verb), probed with `DOTNET_ROOT` pointing at the lock's SDK. The preflight and
`tools/run_apsim.py` set the same `DOTNET_ROOT` on Windows and look for the lock
product first. The KI ships no reference case; "installed" means the CLI starts.
