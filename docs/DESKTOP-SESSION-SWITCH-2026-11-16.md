# Desktop session switching repair — 2026-11-16

Clicking a saved chat now displays its title and messages after the session record loads. It no longer waits for a full KI catalogue and installation-status scan. This is a local preview build, not a published release.

## Confirmed cause and change

The previous `openSession()` awaited `/api/models` and `/api/status` before updating the selected chat or rendering its history. On this installation the status operation checks 129 KIs. A slow scan left the previous chat visible without feedback; a rejected request could stop the switch entirely after changing the library scope.

`kiss/kiss_cli/web/app.html` now:

- Shows loading feedback and commits the chat, URL and library scope together after a successful session read.
- Refreshes KI catalogue/status in the background, sharing overlapping requests for the same scope and KI revision.
- Rejects superseded session/metadata responses and prevents old failures from replacing the current notice.
- Keeps the previous chat and draft on a failed session read, with a visible Retry button.
- Preserves drafts edited while loading and restores an in-flight chat stream.
- Clears previous project readiness, run status, Project View content/count and playing media while the new project's details load.

Backend verification and scientific execution gates are unchanged. A displayed chat does not establish model readiness or scientific validity. Initial Desktop startup still loads the KI library; this repair addresses switching between saved chats.

## Validation

Evidence directory: `D:/GFRelease0659/validation/desktop-session-switch-20261116`.

| Check | Result |
| --- | --- |
| Initial eight navigation regressions against the old implementation | 7 failed / 1 passed; recorded in `session-navigation-red.log` |
| Final Node suites: navigation, KI scope, provider bootstrap | 36 passed |
| Eight focused Python UI suites | 246 passed |
| Nine additional provider/model/review/planning/update/scoped-library suites | 157 passed; no network or credential-store attempts in the guarded runner |
| Separate Windows frozen build | Passed; source hashes unchanged throughout build |
| Packaged raster/netCDF checks in both import orders and Desktop entry smoke | Passed |
| Actual native window, isolated offline profile | Switching Beta → Alpha → Beta showed the selected title and transcript in the immediate post-click snapshots while the KI-check notice was visible |
| Fixture exit | Exit 0; backend listener closed; observed GeoForge and WebView2 descendants exited |

The native check used two inert fixture chats. No message was submitted and no model task or scientific run was started. The two saved `session.json` files stayed byte-identical. Opening project status generated `runs/project-run.json` in those isolated fixtures, so the whole fixture directory is not claimed unchanged.

Draft preservation is covered by the automated regressions. The native typing attempt encountered a clipboard permission prompt; it was not approved, and native draft restoration is not claimed. Screenshot observations are in the coordinating chat, with a compact record in `actual-window-01/ui-observations.json`; they are not precise latency measurements.

The older-build fixture's cleanup harness initially failed because an `sgtool.exe` descendant survived. The new fixture records its full Sogou Input path and distinguishes it from the app/backend/WebView lifecycle checks. That external helper was not terminated. Original failed evidence remains available.

## Local build and delivery

Executable:

`D:/GFRelease0659/validation/desktop-session-switch-20261116/frozen/dist/GeoForge Desktop 0.6.61 Windows/GeoForge Desktop.exe`

Executable SHA256: `63772b400ae5bbd2860b1c1267801648da4d3be0af6ab25457edaeda60c03a01`.

Tested/built `app.html` SHA256: `de3397831636445acdab4a933e5ba11493e27ec9a263f08d0421219664732b76`.

The existing `GeoForge Desktop - Embedded Preview 2026-11-16.lnk` desktop shortcut now targets this build with no arguments and uses the normal profile. Its original bytes and target metadata are backed up under the evidence directory. Earlier executables remain intact.

This step changes only the frontend, its acquisition/scope regression fixtures, adds `kiss/tests/ui/session_navigation.test.cjs`, and adds this report. The pre-existing dirty-tree inventory is preserved outside those intended edits. Preservation checks and the incremental patch are recorded in `preservation-summary.json` and `this-step.patch`. The normal profile's 17 saved chat records were unchanged during final validation and delivery.
