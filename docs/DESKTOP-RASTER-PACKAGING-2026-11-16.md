# Desktop raster packaging repair

Date: 2026-11-16, Asia/Shanghai.

Raster inspection is now included in the Desktop build configuration and verified in a new local Windows test build. The previously inspected 0.6.59 application is unchanged. This repairs packaging; it does not replace a user's installed application or constitute a published release.

## Changes

- [pyproject.toml](D:/GFRelease0659/source/kiss/pyproject.toml) requires `rasterio>=1.4.3,<2`.
- All three Desktop specifications collect Rasterio imports, native libraries and GDAL/PROJ data. Windows collection also includes the wheel's sibling `rasterio.libs` directory and load-order data. Rasterio is removed from the Windows exclusion list; the separate `pyproj` and `rioxarray` Python packages remain excluded because this reader does not require them.
- [release.yml](D:/GFRelease0659/source/.github/workflows/release.yml) previously bypassed the specifications. Its four build jobs now install Rasterio, and all eight CLI/Desktop build commands use the new [Rasterio hook](D:/GFRelease0659/source/kiss/pyinstaller_hooks/hook-rasterio.py). The current `windows-release.yml` already installs `kiss` and uses the corrected Windows specification.
- Rasterio's optional plotting and command-line modules are omitted. The acquisition validators and scientific-readiness rules are unchanged.

## Verification

**57 focused tests passed, zero failures or skips.** They cover the three specifications, raw release workflow/hook, source dependency declaration, real raster inspection, malformed/mismatched data, missing-reader fallback, existing data contracts, PNG packaging and runtime-data packaging. [Final test results](D:/GFRelease0659/validation/desktop-raster-20261116/final-regressions.xml)

The complete Windows specification built successfully into a separate evidence directory, using Python 3.11.0, PyInstaller 6.22.2, Rasterio 1.4.3 and GDAL 3.9.3. Its payload contains 35 Rasterio DLLs, GDAL data and `proj.db`.

A diagnostic executable used the **same production Desktop PYZ, runtime hooks and native payload** through a real PyInstaller bootloader. In separate processes with Rasterio first and NetCDF first, it verified:

1. A known GeoTIFF's pixel value, shape, bounds and EPSG:4326 coordinate system.
2. Desktop's actual `inspect_native_files` result changes from `raster_reader_unavailable` to structurally `passed` for that valid fixture.
3. Wrong bounds, invalid headers and truncated TIFFs remain rejected.
4. A raster without a coordinate system remains pending.
5. An EPSG:4326 to EPSG:3857 transformation works using bundled native PROJ data.
6. The existing NetCDF reader still reads and inspects its known fixture.

Both runs used package-only Python paths, cleared GDAL/PROJ overrides and blocked network access; no credential module was loaded. The actual `GeoForge Desktop.exe --help` entry-point smoke also passed. [Raster first](D:/GFRelease0659/validation/desktop-raster-20261116/frozen-raster-first.json) · [NetCDF first](D:/GFRelease0659/validation/desktop-raster-20261116/frozen-netcdf-first.json) · [Desktop entry smoke](D:/GFRelease0659/validation/desktop-raster-20261116/desktop-entry-smoke.json)

A separate small frozen build exercised the **raw release command's repository hook**, also passing both import orders and the same checks. Its runtime PATH contained only Windows system directories. This establishes the hook's Windows behavior, not a complete macOS/Linux release build. [Hook raster first](D:/GFRelease0659/validation/desktop-raster-20261116/hook-route-02/frozen-raster-first.json) · [Hook NetCDF first](D:/GFRelease0659/validation/desktop-raster-20261116/hook-route-02/frozen-netcdf-first.json)

The new regression files are [test_raster_reader_packaging.py](D:/GFRelease0659/source/kiss/tests/test_raster_reader_packaging.py) and [test_raster_release_workflow.py](D:/GFRelease0659/source/kiss/tests/test_raster_release_workflow.py). Independent review found no remaining actionable packaging issue in this patch.

## Evidence and delivery scope

Evidence root: [desktop-raster-20261116](D:/GFRelease0659/validation/desktop-raster-20261116). Build commands, dependency versions, fixture hashes, logs and preservation checks are retained there. The diagnostic bundle uses the current source version label `0.6.61`; it is not a new release identity or installer.

Two test-harness corrections are retained in the evidence: the first runner looked for its auxiliary EXE in `dist` instead of PyInstaller's work directory, and the first hook probe incorrectly treated local `socket.gethostname` as network traffic. The corrected runs passed without modifying production reader code. The original failed hook probe remains under `hook-route`; its corrected build is `hook-route-02`.

Pre-existing working changes were preserved, and the old Desktop executable's hash is unchanged. No commit, push, installation or publication was performed. The separate plugin service/transport work is unchanged.

The remaining release checks are a clean installation and full GUI acquisition/inspection workflow, plus native macOS/Linux build acceptance on those platforms. Raster structure and coordinate checks do not establish scientific suitability for a particular KI or project.
