# Desktop KI selection and setup recovery

Date: 2026-11-16. Source: `D:/GFRelease0659/source`.

## Confirmed failure

The running November 16 proxy/update preview stopped accepting local HTTP
requests after KI selection. A live Python/native stack captured the selection
request in `calibration.ensure_project → framework_status → dependency_status`,
initializing NumPy/OpenBLAS. The server's accept loop was waiting for a new
request thread to start. The UI shell remained visible while selection, setup
and connection checks could no longer reach its local service.

The same bundle's explicit `calibration-status` command completed in an isolated
process in 2.49 seconds, with all four required packages and eight backend
modules importable. This distinguishes the observed server freeze from missing
dependencies or an upstream network failure.

## Change

- Capability inspection runs through the existing owned process launcher and
  `calibration-status` command, with a 15-second timeout and cleanup. Numerical
  imports stay out of the HTTP process. Concurrent callers share a result;
  successful import evidence is cached for 60 seconds and failures for 10 seconds.
- Results must contain complete, consistent dependency evidence and match the
  selected framework/runtime. Timeout, launch failure and malformed output leave
  usability unverified rather than claim a missing engine. The UI, calibration
  invocation and agent instructions retain this distinction.
- The diagnostic command avoids recursive inspection and startup scans. ASCII
  JSON preserves Unicode paths through Windows console encodings.
- Setup status and AI connection loading start independently. Initial failures
  show English/Chinese notices; polling continues and failed provider discovery
  retries without discarding the known selection.

## Validation

396 Python checks and 41 Node UI checks passed. Ten POSIX-only process/signal
checks were skipped on Windows. Two initial child-launch test errors were caused
by the evidence runner omitting inherited `PYTHONPATH`; both passed after fixing
the runner, with production source unchanged. One bridge test skipped in the
editable environment passed separately using the build interpreter with pywebview.

Coverage includes an actual threaded HTTP KI update followed by fresh identity
and calibration requests, prohibited numerical imports in the parent, child
timeout cleanup, concurrent cache use, invalid evidence, Unicode transport,
setup recovery, KI picker and session navigation. Tests use isolated synthetic
state; no user project, credentials, model installation or scientific run is
part of this acceptance.

The separate Windows build passed frozen raster/NetCDF checks in both import
orders. The real no-argument Desktop then selected RZWQM2, cleared it and
reselected it through authenticated HTTP while parallel identity requests
remained responsive. Setup and provider endpoints also responded. The final
fixture completed those changes in 0.860, 0.016 and 0.093 seconds respectively;
the initial isolated check took 2.297 seconds for its first selection.

Native UI inspection confirmed chat switching, the KI picker opening, Apply
returning to the RZWQM2 chat, KI Library navigation and the RZWQM2 setup page
loading its state. This credential-free fixture intentionally has no usable AI
connection, so engine installation was not started. On close, the host returned
zero, its listener closed and no backend/WebView descendants remained. The
untouched navigation project, packaged RZWQM2 source and application source all
matched their baselines.

The first fixture assertion exposed an incomplete test baseline: the Desktop
creates an idle `runs/project-run.json` on its first status read. Every
pre-existing fixture file was unchanged. Seeding that idle record before the
baseline made the strict preservation assertion pass in `actual-window-02`.
The first result remains recorded; no application change was needed for it.

## Preview to test

Executable:
`D:/GFRelease0659/validation/desktop-ki-actions-20261116/frozen/dist/GeoForge Desktop 0.6.61 Windows/GeoForge Desktop.exe`

SHA-256: `a62753210b2bdd0305d03a674e912bdd3e4ba8456407d85a403cadcf887eade4`.

The existing desktop shortcut `GeoForge Desktop - Embedded Preview 2026-11-16`
now targets this build; its previous bytes and target are backed up. Close the
older GeoForge window before opening the updated shortcut. First startup took
27–50 seconds in the isolated profiles. Earlier preview bundles are retained.

## Evidence and scope

`D:/GFRelease0659/validation/desktop-ki-actions-20261116` contains original dirty
file snapshots, live stacks, the isolated old CLI result, test logs, source
hashes, a separate build and the frozen selection fixture. All 89 pre-existing
dirty files are preserved except the intended incremental changes; the audit
records the exact delta. No commit, push, published release, upstream KI edit,
engine installation or scientific validation is implied.
