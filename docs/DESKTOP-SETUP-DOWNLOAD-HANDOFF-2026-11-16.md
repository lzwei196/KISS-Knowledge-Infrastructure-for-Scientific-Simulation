# Desktop manual-download handoff

Date: 2026-11-16. Source: `D:/GFRelease0659/source`.

## Failure and scope

The first observed RZWQM2 setup attempt reported `waiting_for_user` without
persisting a user request. Finalization therefore found no actionable handoff
and offered another repair attempt. A later attempt did create a download
request and correctly stopped. The setup page only displayed a side card;
periodic redraws also discarded a selected upload and the user's note.

This increment repairs the generic Desktop handoff. It does not install RZWQM2
or establish its Windows compatibility or scientific readiness.

## Behavior

- A waiting download request opens an English/Chinese popup with the supplied
  official-page link, destination, upload control and files-already-placed action.
  Long explanations can be expanded. Dismissing it retains the request and a
  control to reopen the instructions.
- Status polling preserves file selections and notes. Only an explicit file
  submission or completed-action response triggers continuation; polling alone
  does not start setup.
- The handoff retains the installation folder, KI scope, selected provider/model
  and saved project repair goal. A successful response and a fresh matching
  status are required before one continuation is sent. Failures remain visible;
  an uncertain status requires an explicit retry.
- The server compares the actual pending request's SHA-256 under the existing
  setup lease before saving a file or recording the response. Stale and repeated
  submissions from the new UI receive a conflict. Existing callers that omit
  the optional token retain their prior behavior.
- The fingerprint is computed from file bytes and is not persisted as agent
  authority. Uploaded notes use an encoded request header rather than the URL.
- In standalone API setup, waiting progress requires an actual valid outstanding
  request. A successful request tool or direct write of a valid root request
  ends the provider turn before additional tool calls. Failed or malformed
  requests remain recoverable.

## RZWQM2 limits

The user's current attempt is paused for a manual release download. Supplying a
file lets the agent resume inspection and repair; it does not prove setup passes.
The present KI still contains Linux executable/`ldd` assumptions and a local
Bengbu-template requirement. The bundled Corn-Akron fixture has Linux-derived
reference outputs and a Windows case-insensitive copy issue. These platform
contracts require a separate tested increment rather than bypassing preflight.

Read-only platform audit:
`D:/GFRelease0659/audit/rzwqm-platform-audit-20261116.md`.

## Evidence

389 Python checks and 63 Node UI checks passed, with isolated state and no
external network/credential access. The tests cover real loopback HTTP upload
and resume requests, API provider batches, Windows cross-process setup leases,
scope/intent retention, stale responses, polling races and explicit recovery.
The new UI suite executes the full shipped script with its real state-loading
and continuation functions.

The separate Windows build passed frozen raster/NetCDF probes in both import
orders and its actual Desktop entry smoke. The native no-argument fixture
displayed the download popup in both languages; dismissal survived polling and
the retained card reopened it. The fixture had no configured AI and sent no
download, provider or installation request. Its request, unrelated chat,
packaged RZWQM2 and source bytes were preserved. Closing the window returned
zero, closed the listener and left no owned backend/WebView processes.

The first combined run's seven failures were in the evidence runner: Windows
spawn imported its unguarded top-level directory creation. Adding the standard
main guard made all 389 checks pass without changing production source. The
first native fixture incorrectly expected a standalone job in session-scoped
status; checking the intended standalone endpoint corrected that fixture. Both
initial results remain recorded.

Preview executable:
`D:/GFRelease0659/validation/desktop-setup-handoff-20261116/frozen/dist/GeoForge Desktop 0.6.61 Windows/GeoForge Desktop.exe`.

SHA-256: `cf2dd77e15371cb9eb0c05a1e41080ce8436dd2370d09edbae030bdfed2fc033`.
The existing desktop preview shortcut targets this build; its previous bytes
and target are backed up. Earlier preview bundles remain available.

The normal user profile was reopened in the new build only after confirming
the RZWQM2 job was inactive and waiting. The same job and request are retained;
the real download popup is open with enabled file/continue controls. All 8,658
recorded chat and RZWQM2 workspace/job files match their pre-restart hashes.
No file was submitted, continuation clicked or live provider turn started.

Evidence, exact pre-change copies, regression logs, the separate Windows build
and isolated native fixture are stored in:
`D:/GFRelease0659/validation/desktop-setup-handoff-20261116`.

The original 96 dirty files were snapshotted before implementation. The only
intended changes among those files are `gui.py`, `setup.py` and `web/setup.html`;
the API change and focused tests are additional changes. No commit, push,
upstream KI change or scientific execution is part of this increment.
