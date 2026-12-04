# GeoForge T0 acquisition repair

Date: 2026-11-15, Asia/Shanghai.

The first T0 implementation increment is complete in local source. Rejected subset manifests now persist `download_failed` with a fixed, safe error instead of leaving the acquisition `ready`. A corrected retry retains the existing job and authorization. Recovery of already published, signed files clears the previous error only after verification and binding succeed.

The final offline suite passed **81 tests, 0 failures, 0 errors, 0 skips**. This is source-level acquisition verification. Plugin transport, actual assistant-host acceptance, live retrieval and scientific validation have not been performed.

## Source and preservation

- Checkout: `D:/GFRelease0659/source`.
- Branch: `codex/windows-setup-update-20261017`.
- HEAD: `ec2d0d42bbcea0ef8d6ad32c023d1fd5ee6acb95`.
- The checkout was reused with its uncommitted changes. No reset, clean, commit, push or application installation was performed.
- The initial status, full tracked diff, dependency versions and SHA-256 hashes of the 30 initially changed/untracked files are in [before/source.json](D:/GFRelease0659/validation/plugin-t0-20261115/before/source.json) and the adjacent `status.txt` / `working-tree.patch`.
- Final identity and preservation checks are in [after/source.json](D:/GFRelease0659/validation/plugin-t0-20261115/after/source.json) and [preservation.json](D:/GFRelease0659/validation/plugin-t0-20261115/preservation.json). The handoff is intentionally updated; all other pre-existing changed files retain their initial bytes.

## Patch and behavior

[obs_subset.py](D:/GFRelease0659/source/kiss/kiss_cli/obs_subset.py) now records failure around manifest retrieval and validation through the existing output-budget check. The validators and their original exceptions remain unchanged. Authorization, approved-selection checks, destination handling and transfer validation keep their existing order. The persisted error contains neither the raw exception nor manifest URLs.

The existing acquisition aggregator already records these rejected requests as failed. No aggregate state machine was added or changed. The new integration tests exercise the real `acquire.run` → `advance_approved` → `download` path and establish that the saved subset failure agrees with aggregate failure.

Five added cases cover:

1. Wrong-job and part-count rejection through direct download: saved failure, no part request, no published input or receipt, redaction, then a successful same-job retry.
2. Both failures through the approved acquisition path: the same safety properties, intact plan/inventory/approval bytes, and successful retry producing one bound receipt without creating another job.
3. Recovery after a synthetic recording failure following publication, then manifest rejection: retain the signed acquisition receipt and original bytes, verify them on recovery, clear the stale error, and make no second part request.

Tests are in [test_obs_subset.py](D:/GFRelease0659/source/kiss/tests/test_obs_subset.py) and [test_subset_manifest_status.py](D:/GFRelease0659/source/kiss/tests/test_subset_manifest_status.py). An independent read-only review found no actionable issues. `git diff --check` passed for the patch.

## Test environment and evidence

Interpreter: `C:/Users/Administrator/AppData/Local/Programs/Python/Python311/python.exe`, Python 3.11.0. Relevant installed versions: pytest 9.1.1, PyYAML 6.0.3, NumPy 2.2.6, netCDF4 1.7.4, rasterio 1.4.3, Pillow 12.0.0 and SciPy 1.16.2. These are source-test dependencies, not a claim about the packaged application.

The evidence runner uses separate app state, synthetic signing keys, Flow registry, KI guard and verification directories. Guard/verification state and signing keys are outside synthetic project directories. Socket connection and DNS entry points are blocked; real credential-store operations are blocked. Fake HTTP responses and synthetic approvals provide the test inputs. The final run recorded zero network attempts and zero real secret-store reads. Source hashes were unchanged during each run.

The working directory for all commands was `D:/GFRelease0659/source`. The final PowerShell command was:

```powershell
& 'C:/Users/Administrator/AppData/Local/Programs/Python/Python311/python.exe' 'D:/GFRelease0659/validation/plugin-t0-20261115/run_checks.py' regression 'kiss/tests/test_obs_subset.py' 'kiss/tests/test_acquisition_mixed_delivery.py' 'kiss/tests/test_acquisition_status.py' 'kiss/tests/test_subset_manifest_status.py' *> 'D:/GFRelease0659/validation/plugin-t0-20261115/regression.log'
```

[run_checks.py](D:/GFRelease0659/validation/plugin-t0-20261115/run_checks.py) records the exact pytest arguments, isolation paths and hashes in each run's summary. A new label is required for another run, so prior evidence cannot be overwritten.

| Evidence label | Outcome | Meaning |
| --- | --- | --- |
| `baseline` | 76 passed | Original subset, mixed-delivery and status suites before edits |
| `red-direct` | 2 failed, 39 deselected | Desired-behavior tests reproduce saved `ready` instead of `download_failed` |
| `green-direct` | 2 failed, 39 deselected | Test-authoring error: nonexistent `status()` call; corrected to existing `presentation()` |
| `green-manifest` | 2 passed, 41 deselected | Direct rejection and corrected retry pass; selector excluded aggregate tests |
| `red-recovery` | 1 failed, 41 deselected | Verified recovery retained a stale error |
| `regression` | 81 passed | All original tests and all five new cases pass |

All failed attempts are retained. Final results: [JUnit](D:/GFRelease0659/validation/plugin-t0-20261115/regression/results.xml), [summary](D:/GFRelease0659/validation/plugin-t0-20261115/regression/summary.json), [log](D:/GFRelease0659/validation/plugin-t0-20261115/regression.log).

## Separate packaged raster check

The actual `D:/GFRelease0659/dist/GeoForge Desktop 0.6.59 Windows` artifact lacks rasterio in both its executable PYZ and loose payload. Its packaged Python DLL and unmodified packaged `data_contract` code were used to inspect a valid synthetic one-cell EPSG:4326 GeoTIFF. The result was `pending` with `raster_reader_unavailable`, and rasterio import raised `ModuleNotFoundError`. This confirms an unavailable packaged raster capability; it does not establish a corrupt dataset or a scientific-input failure.

Evidence: [packaged-result.json](D:/GFRelease0659/validation/plugin-t0-raster-20261115/probe-01/packaged-result.json), [artifact inventory and hashes](D:/GFRelease0659/validation/plugin-t0-raster-20261115/probe-01/inventory.json), and [probe report](D:/GFRelease0659/validation/plugin-t0-raster-20261115/probe-01/report.json). This exercised the actual DLL/PYZ code in an isolated process, not the full bootloader or GUI. The existing application artifacts were preserved. Packaging was not modified in this acquisition patch.

## Next increment

The T0 acquisition acceptance checkpoint passes. The separately confirmed packaged raster gap remains open: repair and validate packaging as its own increment, using a new output directory and a real frozen-artifact check. Do not infer packaged capability from source Python's installed rasterio.

Then implement the versioned read-only T1 contract and stdio tracer. Read-only reconnaissance identified useful existing projections in `project_status.snapshot` and `project_verification.status`, but the former includes trusted-UI/private request content and needs a bounded whitelist before assistant exposure. Do not expose GUI `_session_data` (it polls/advances acquisition), session loaders that create/migrate files, or `harness_runtime.status(ki_root=...)` (it can execute a contract check). Neither Codex nor Claude transport acceptance has been attempted. All T2–T5 gates in the original handoff remain outstanding.
