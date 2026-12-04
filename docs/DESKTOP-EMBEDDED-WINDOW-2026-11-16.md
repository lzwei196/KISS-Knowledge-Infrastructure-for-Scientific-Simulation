# Windows embedded Desktop window — 2026-11-16

This is a local, unreleased Windows build of GeoForge Desktop **0.6.61**. The Windows executable now owns an embedded WebView2 window. Actual no-argument startup, the main workspace, guide windows, PDF viewing/saving, the native folder picker, normal shutdown and a visible startup-failure path have been checked in the full frozen build. Normal-profile history is also visible. Early-close UI acceptance and clean-machine/installer checks remain pending; this document does not mark release acceptance complete.

The implementation changes the frozen Windows launch path. macOS and Linux retain their existing launch paths. It does not change scientific approval, KI readiness, or model execution policy.

## Host and process ownership

`kiss/kiss_cli/app.py` delegates frozen Windows launches to `windows_desktop.py`. A loading page appears in the application's own window while a separate child of the same executable starts the local service through the private `_desktop-server` entry point. The separate backend avoids coupling HTTP service work to the Python.NET/WinForms event loop.

The host creates a Windows Job Object with kill-on-close ownership before sending the child's `start` handshake. The child waits for that handshake before discovering KIs or starting workers. A private stdin pipe carries the start/stop lifecycle; EOF also requests shutdown. There is no HTTP shutdown endpoint. Status records are atomically replaced and bound to this launch's nonce and child PID. The host checks a real HTTP response before replacing the loading page with the workspace.

`windows_desktop_native.py` uses a named mutex and activation event scoped to the normalized application-state path. A second launch signals the existing host and returns without creating another application instance. Closing the main window is designed to close its secondary windows, request backend shutdown, and close the owned job after the bounded graceful wait. `desktop_server.py` and the optional controlled `gui.serve` path preserve the primary error while cleaning up the listener and workers. Startup errors are redacted and reported visibly rather than falling back to Chrome.

## Navigation, pickers, and downloads

The privileged main view permits only the exact loopback origin selected for this launch and the host's own loading/error content. Native navigation handlers are attached before the window is shown. Explicit HTTP(S) links open another GeoForge window with no Python picker API. The main bridge exposes only the folder and file picker methods; its native window and webview references are private attributes.

GeoForge uses its own WebView2 storage directory under application state. It does not reuse a Chrome browser profile or select a port from a Chrome process. WebView2's `msedgewebview2.exe` children are expected native browser-engine processes. The host disables external-browser link routing and file URLs. Its own link windows are included in main-window shutdown.

`ALLOW_DOWNLOADS=True` enables pywebview's native Save dialog so existing file and archive download links can remain usable in the embedded app. In full build 02, the embedded PDF viewer opened the Windows Save dialog and saved the offline quickstart PDF. Its 437,512 bytes exactly match the bundled original. Folder-picker cancellation returned to the app without creating a project. The observed folder-picker warning came from the isolated test profile lacking a Desktop directory; creating the fixture's standard directories corrected the fixture, with no product-code change.

Full build 01 exposed a blank loading page: WebView2 presents `NavigateToString` as an encoded `data:` navigation before displaying `about:blank`. Build 02 registers only the exact host-generated loading/error page bytes in the navigation allowlist. A native probe verified that these pages render and unrelated `data:` content remains blocked.

## Windows build and runtime requirements

| Component | Required configuration |
| --- | --- |
| Build Python | 3.11 or 3.12; the Windows spec rejects other versions, including the known Python 3.13/WinForms deadlock combination |
| Embedded host | `pywebview==6.2.1` |
| CLR bridge | `pythonnet==3.1.0`, `clr_loader==0.3.1` |
| Renderer | WinForms with EdgeChromium/WebView2 |
| Runtime prerequisite | Microsoft Edge WebView2 Runtime and a compatible .NET Framework; this host was tested with WebView2 157.0.4341.46 and .NET Framework release 533509 |

The `desktop-windows` optional dependency group and Windows release workflow pin those host packages. The Windows spec permits Python 3.11/3.12, and CI selects Python 3.12. PyInstaller's registered pywebview and CLR hooks collect the JS bridge, WebView2 SDK/loader DLLs, `Python.Runtime.dll`, and `ClrLoader.dll`. Both raw Windows packaging routes explicitly include the selected host modules and exclude unused Qt, GTK, Cocoa, CEF, MSHTML, and Android backends. The workflow checks the expected native payload paths. Existing raster packaging is retained.

The bundled SDK and loader are not the installed WebView2 browser runtime. A clean machine without WebView2 Runtime has **not** been tested. The local passing machine already had the runtime; missing-runtime installation/recovery and clean-machine compatibility remain release checks.

## Evidence and current acceptance

Evidence roots on the validation machine:

- `D:/GFRelease0659/validation/embedded-browser-20261116/`
- `D:/GFRelease0659/validation/desktop-startup-sharing-20261116/`
- `D:/GFRelease0659/validation/desktop-embedded-20261116/backend/`

Paths below are relative to the first root unless another root is specified. Separate runs have overlapping coverage; their counts are not one combined suite.

| Check | Result | Evidence |
| --- | --- | --- |
| Static source and frozen EdgeChromium smoke | Passed: HTML/JS, worker heartbeat, and event-loop return | `source-edge-menus-off-01/report.json`, `frozen-edge-menus-off-01/report.json` |
| Navigation/loading smoke | Passed; this is a standalone host check, not full-app acceptance | `source-navigation-03.log` |
| Focused host tests | 46 passed | `host-02.log`, `host-02.xml` |
| Windows native handle tests | 6 passed | `native-02.log`, `native-02.xml` |
| Backend and adjacent regressions | 96 passed, no skips; source child tests exercise dispatch, stdin, HTTP, and owned cleanup with synthetic dependencies | `summary.json`, `adjacent.log`, `adjacent-results.xml` under the third root |
| Packaging and adjacent reader wiring | 30 passed | `webview-packaging-green.log` and `.xml` under the second root |
| Full Windows spec build 02 | Passed; source remained unchanged during build | `build-app-02-summary.json`, `frozen-app-02/build-result.json` |
| Frozen raster/NetCDF, both import orders | Passed | `frozen-app-02/frozen-raster-first.json`, `frozen-app-02/frozen-netcdf-first.json` |
| Frozen CLI entry smoke | Passed | `frozen-app-02/desktop-entry-smoke.json` |
| Actual no-argument full-app startup | Passed: seven boot routes returned HTTP 200, 129 KIs listed, empty test-session list | `actual-app-02/result.json` |
| Second launch during startup | Returned 0 in 0.34 seconds; no extra app instance | `actual-app-02/result.json` |
| Visible loading/main workspace/guides/PDF | Observed through native computer-use inspection of build 02 | Coordinating session's UI observations; HTTP evidence alone does not establish this result |
| Native folder picker | Observed; fixture directory warning corrected, no project created | Coordinating session's UI observations |
| Native PDF Save | Completed through Windows Save dialog; saved bytes exactly match bundled PDF | `actual-app-02/saved-quickstart.pdf`, `actual-app-02/ui-exit-and-save.json` |
| Normal main-window close with PDF window open | Parent returned 0; backend listener and GeoForge/WebView2 processes exited | `actual-app-02/result.json`, `actual-app-02/ui-exit-and-save.json` |
| Actual signed catalogue sharing failure | Error visibly rendered in the host with a saved diagnostic; closing returned 1; catalogue unchanged and no application listener/process survived | `actual-lockedcatalogue-01/assessment.json`, retained child log and original monitor report |
| Forced window-host process exit | Identity-checked termination of the disposable host left no application descendants or listeners before harness cleanup | `actual-cancel-02/assessment.json`, `actual-lifecycle-assessment.json` |
| Normal-profile launch and history | Ready with 16 sessions and 129 KIs; native UI inspection confirmed populated history and an existing conversation, with no startup permission error observed | `normal-profile-launch.json` |

The full application took **54.89 seconds** to become ready in the fresh isolated profile. First-launch KI validation is still slow; the embedded loading page makes this work visible. This result is not a startup-performance fix or a model-readiness claim. The validation used offline database mode and isolated application state, and did not create or run a scientific project. Existing local provider CLI health discovery could still occur; no provider task was submitted.

The empty history in the visible test window was intentional isolation. A read-only check found 16 existing project session records under the normal `C:/Users/Administrator/kiss/projects` profile. Opening the executable normally, without the validation helper's environment overrides, selects the normal profile. A subsequent normal-profile launch at 17:03 loaded those 16 sessions and 129 KIs; native UI inspection confirmed saved chats in the sidebar and an existing conversation. No permission error appeared in that launch. The final executable's recorded source hashes still match the current implementation (`final-source-and-history-check.json`).

When the user reported another permission error, the existing Explorer window was still at the older noon build under `desktop-three-fixes-20261116/frozen/dist`, which predates the startup repairs. This is a plausible explanation, not a confirmed diagnosis without the reported error path. A desktop shortcut named `GeoForge Desktop - Embedded Preview 2026-11-16` now targets full build 02 with no test-profile arguments. Windows denied automated Explorer input, so the older folder remains open. The successful normal-profile app was left open for the user; evidence is in `normal-profile-launch.json`.

Retained test limitations/corrections: the first full-app monitor stopped because its Python lacked `psutil`; subsequent monitoring uses existing identity-checked Windows process helpers. One source regression encountered a long temporary-path failure and passed with a short test root. The locked-catalogue monitor missed its short-lived failed status file after host cleanup; its original failed assertion is preserved, and the separate assessment uses the retained child traceback, observed in-window error, exit status and unchanged catalogue. A first early-close attempt finished startup before UI cancellation and cannot count as startup-cancel acceptance. During that attempt, its overly broad cleanup terminated a newly observed Sogou input-method helper; the harness was corrected to exclude input-method helpers. Root left its own observed Sogou helper running. System input-method processes are not GeoForge backend or renderer ownership.

Tested executable:

```text
D:/GFRelease0659/validation/embedded-browser-20261116/frozen-app-02/dist/GeoForge Desktop 0.6.61 Windows/GeoForge Desktop.exe
SHA256 9f02286ae99ccc28f6edde6ce22f255f0a3a750da8a7a3dd4c6bd37b9a6a21d9
```

## Pending full-build acceptance

- Complete an early-close UI acceptance run: the second attempt displayed loading, but Windows refused activation/control with access denied before a successful close action. It is not a passed startup-cancellation test.
- Test a clean Windows machine, including missing WebView2 Runtime behavior, and complete normal installer/release checks before publication.

Earlier source, static frozen, and native-handle tests support these paths but do not replace those full-application checks. No release was published by this validation.
