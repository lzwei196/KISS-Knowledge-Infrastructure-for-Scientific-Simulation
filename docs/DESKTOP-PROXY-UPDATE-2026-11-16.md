# System proxy wording and KI update reports — 2026-11-16

The local Windows preview now uses **Use system proxy (recommended)** / **使用系统代理（推荐）** in both the chat Settings and KI Library Settings. Setup error guidance also refers to “this computer”. Versioned manuals are unchanged.

## Diagnosis and behavior

The user's running preview correctly detected `http://127.0.0.1:7897` and selected it for GitHub/KI updates. Its displayed error was a saved **2026-10-14** report: 17 KI packages had failed validation. It did not establish a connection failure in the current session.

The updater now marks reports loaded from a previous process with `report_from_previous_session`. Their original dates, summaries, errors and validation evidence remain available. The Library labels them **Previous check failed** / **Previous check**, and the chat no longer announces them as new startup events. Starting a new check clears the marker before the worker begins. Fresh errors and activation refreshes still work normally.

The Library previously waited for all catalogue/status and AI-provider reads before opening an update report. Update status now starts independently. Each read handles its own failure, and a catalogue generation/revision guard prevents delayed startup data from replacing a newer published catalogue. Ordinary status polling cannot discard the initial library load. Opening the panel does not start an update.

## Verification

Evidence: `D:/GFRelease0659/validation/desktop-proxy-ki-update-20261116`.

| Check | Result |
| --- | --- |
| Existing proxy/settings/setup checks | 8 passed; English/Chinese strings and JavaScript syntax verified |
| Updater progress, update, activation and transport suites | 89 tests and 2 subtests passed |
| Chat watcher, update controls and activation UI suites | 92 passed |
| Session navigation, scope and provider-bootstrap Node suites | 36 passed |
| New regressions against previous behavior | Historical-report and asynchronous-startup failures reproduced before fixes; green results retained |
| Windows frozen build, entry smoke, packaged raster/netCDF probes | Passed; source hashes unchanged during build |
| Frozen updater transport, system proxy, verified TLS | GitHub API metadata succeeded; archive and raw-content HEAD requests returned HTTP 200 |
| Native window with isolated fixture profile | Both proxy labels correct; old-error startup toast absent; update panel opened and displayed the historical label/date and retained diagnostics |

The frozen connectivity probe used the Desktop build's exact Python archive and bundled dependencies. It reached `api.github.com`, `codeload.github.com`, and `raw.githubusercontent.com` through the detected system proxy. The current main commit observed was `b16875a2b6582a99c8ee360642846b6fe9015bd5`. It fetched metadata/headers only. A full KI download, current-package validation and activation were not performed; those remain separate from connectivity and scientific readiness.

The native test left its two saved chats and synthetic historical report byte-identical, exited with code 0, closed its listener and stopped its observed GeoForge/WebView2 descendants. During inspection, a shifting toolbar caused a coordinate click to open the import picker; it was cancelled without selecting/importing a file. The report was then opened using its observed accessibility control. The user's running preview and settings were not restarted or rewritten.

## Delivered preview

`D:/GFRelease0659/validation/desktop-proxy-ki-update-20261116/frozen/dist/GeoForge Desktop 0.6.61 Windows/GeoForge Desktop.exe`

Executable SHA256: `8a6ab0f455e8e00a54aae0f1c31ebf3ead1ef82b2c0549fee7395cb21c88a677`.

The existing desktop shortcut **GeoForge Desktop - Embedded Preview 2026-11-16.lnk** points to this build. Close the earlier preview and reopen the shortcut to load it. Earlier builds and the previous shortcut bytes remain preserved. This is a local preview; no release was published.

The source changes are limited to proxy wording, report history, asynchronous report startup and their regression tests. Prior uncommitted work remains intact outside the intended edits. `preservation-summary.json` and `this-step.patch` record the final comparison against the 82-file starting inventory.
