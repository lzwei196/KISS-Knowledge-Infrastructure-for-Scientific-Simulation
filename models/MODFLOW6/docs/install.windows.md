# MODFLOW6: Windows installation experience

Latest tested recipe: **partial**, Windows x86_64, 2026-11-14. Use
`kiss.windows.x86_64.yaml`; the separate Linux and macOS recipes are unchanged.

## Observed installation

A fresh workspace used GeoForge's acquisition and Python environment routines
to download the official MODFLOW 6.6.3 Windows archive and extract the complete
distribution, including its adjacent libraries.

- Source: https://github.com/MODFLOW-ORG/modflow6/releases/download/6.6.3/mf6.6.3_win64.zip
- Archive SHA-256: `5cd334ca71b495354319f779a9a0400091e8d8926e5a59b81756b369ca946b03`
- Executable: `KISSPATH_BINARIES/modflow6/mf6.6.3_win64/bin/mf6.exe`
- Executable SHA-256: `bf68d0fca43d042071fce3e0541392ac320e7a046f48e7864b196a92991ee3e1`
- Native probe: `mf6.exe --version` exited 0 and reported `6.6.3 09/29/2025`.
- FloPy 3.11.0 imported successfully in the configured Python interpreter.

The source and projected KI remained unchanged during installation checks.
This supersedes the older installation note that lacked a Windows recipe.

## Desktop path handling

Desktop keeps the original server scripts and case files as its source. Its
prepared runtime copy selects the configured Windows executable and interpreter,
loads the packaged driver and observation database, and writes calibration
caches and outputs outside the KI. The driver is bound in memory; its packaged
bytes are preserved. Missing or ambiguous executables and unfamiliar source
path contracts stop with an error instead of being silently accepted.

Updating the KI library does not update an existing project's KI or helpers.
Changed project sources are staged for explicit verification and adoption;
custom calibration scripts and prior runs are retained.

## Remaining setup requirements

Full preflight still fails its five required generic GIS checks: GLHYMPS,
the Fan water-table-depth raster, GLiM, the China 90 m DEM, and HWSD China soil.
Those requirements remain enforced. Software acquisition and a successful
native startup do not grant full model readiness. The installation was tested
through the application routines; a GUI installation flow was not exercised.

## Separate reference-case calibration

The shipped `GWSTN_360681210141` case completed 17 DDS evaluations using the
native executable, its packaged observations and monthly forcing cache.
Training NSE was approximately 0.4332; holdout NSE was approximately 0.36975.
An independent replay of the selected parameters reproduced those results.
This verifies the execution and calibration path for that case; it does not
claim that a scientific acceptance threshold was met or that other sites are ready.

Keep the driver in `test_cases/GWSTN_360681210141/inputs/run_and_score.py` in
canonical LF form. `SHA256SUMS` authenticates its exact bytes, and the repository
attributes preserve those bytes during Windows checkout.
