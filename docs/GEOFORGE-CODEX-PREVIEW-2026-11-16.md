# GeoForge Codex preview 0.2.0

Date: 2026-11-16. Source: `D:/GFRelease0659/source`.

This preview is installed and enabled in the user's Codex profile. It adds read-only binding inspection to the working connection and provides a separate demo for the user's first conversational test. **328 tests passed**, with no failures or skips. It does not yet expose database search, setup, planning/review, acquisition, execution or calibration.

## First test

Restart Codex and open a new chat so it loads the installed plugin. Use this prompt:

> Use GeoForge to inspect the configured demo project. Call get_capabilities, inspect_project and inspect_bindings. Explain its selected KI, verification, helper and adapter evidence, and which capabilities are still unavailable. Do not modify the project or run a model.

The selected project is [the separate demo](D:/GFRelease0659/codex-preview/project). Expected results:

- Three operations: `get_capabilities`, `inspect_project`, `inspect_bindings`.
- Selected KI `Demo`; Flow is `PLANNING` and the KI is `unverified`.
- No current KI/runtime receipt, helper files `unmarked`, adapter lineage `unrecorded`.
- `execution_enabled: false`; no approval, preflight, execution or scientific validation is claimed.

The demo contains documentation, a manifest and saved configuration, with no model executable or preflight script. It was created through normal signed Flow transitions `NEW → RESOLVING_KIS → PLANNING`. No fake pass receipt or approval was created. Inspection preserves its files.

If the plugin is not shown after restart, use the local [GeoForge plugin entry](codex://plugins/geoforge?marketplacePath=D%3A%2FGFRelease0659%2Fcodex-preview%2Fmarketplace-v0.2.0%2F.agents%2Fplugins%2Fmarketplace.json) or inspect `codex plugin list --marketplace geoforge-local --json`. The [official plugin instructions](https://developers.openai.com/plugins/build/plugins) describe restarting the desktop client after local package changes; the [app command reference](https://learn.chatgpt.com/docs/app/commands) documents the local plugin link.

## Local installation

| Component | Location |
| --- | --- |
| Runtime Python | `D:/GFRelease0659/codex-preview/runtime/Scripts/python.exe` |
| Demo project | `D:/GFRelease0659/codex-preview/project` |
| Generated marketplace | `D:/GFRelease0659/codex-preview/marketplace-v0.2.0` |
| Plugin | `geoforge@geoforge-local`, version `0.2.0` |

This is a **development runtime**: its virtual environment uses system site packages and `.pth` links to this checkout's `kiss` and `ki_tools_common` trees. MCP 2.3.0 and its additional dependencies were installed only into that venv. Keep these source and runtime directories available. A clean standalone installer remains a separate milestone.

The package uses the compatibility layout already proven on Codex 0.148.0. It binds the selected project explicitly and carries no credentials or test authority-store overrides. The demo uses the normal user's Flow key/registry and app-data locations. Changing to an existing project requires generating and validating a package with that project's explicit path; a chat argument cannot redirect this connection.

The installed cache is `C:/Users/Administrator/.codex/plugins/cache/geoforge-local/geoforge/0.2.0`. Its files match the generated package. Registration changed only the `marketplaces.geoforge-local` and `plugins.geoforge@geoforge-local` configuration entries; every previously installed plugin is retained unchanged. The app was not restarted automatically and no persistent user chat was created.

## Added shared-engine capability

[runtime_bindings.py](D:/GFRelease0659/source/kiss/kiss_cli/runtime_bindings.py) reuses existing project verification, saved-configuration parsing, helper inventory and project adapter-history readers. [RuntimeService](D:/GFRelease0659/source/kiss/kiss_cli/runtime_service.py) exposes `inspect_bindings({project_id})` through the same bounded envelope, selected-project checks and authenticated Flow selection as the earlier tools.

Only current authenticated project preflight receipts expose current KI/runtime hashes. The runtime hash identifies saved backend/path bindings; it is not an executable-content or dependency-health check. Helper `local_consistent` means the local marker matches the files. A true `lineage_match` additionally means the helper source matches authenticated adapter history. An adapter may be current while project preflight is unverified.

The adapter reader composes ordinary projection, Setup-derived projection and completed maintenance history through `ki_data_lineage.require_projection`. Absent history is `unrecorded`; invalid or stale history is `unavailable`. Private paths, exceptions, manifests and journal content are omitted. Two observations compare private configuration, receipt, helper and adapter fingerprints to reject changes while assembling a result. This is a status observation, not an atomic execution gate. Existing helper/adapter placeholders in `inspect_project` remain unchanged; use `inspect_bindings` for the detailed result.

Native Windows is the tested runtime. Existing cold WSL identity readers can inspect the guest; these tests do not establish a subprocess-free WSL path. Shared read gates may create existing synchronization locks outside the project.

## Validation

Evidence root: `D:/GFRelease0659/validation/plugin-t1-bindings-20261116`.

- [Focused checks](D:/GFRelease0659/validation/plugin-t1-bindings-20261116/focus/summary.json): **86 passed**, including 16 new binding cases, 37 service cases, 19 real-pipe transport cases and 14 packaging cases. Cases cover authenticated evidence, local-only helpers, stale/forged records, privacy, concurrent changes, Flow selection and the maintenance-composition seam.
- [Combined regression](D:/GFRelease0659/validation/plugin-t1-bindings-20261116/regression/summary.json): **328 passed, zero failures/errors/skips** in 256.4 seconds. This includes those checks plus existing project status, verification, acquisition, helper, adaptation, maintenance and Setup-derived lineage tests. Source hashes stayed unchanged; the harness recorded zero blocked network/secret-store attempts.
- [Codex host acceptance](D:/GFRelease0659/validation/plugin-t1-bindings-20261116/host-preview-01/result.json): actual installed-plugin calls to all three operations match direct service results on the demo using normal user authority storage. Only Codex registration was isolated. Project files were unchanged; zero model turns and zero persistent session files were created.
- [Cache comparison](D:/GFRelease0659/validation/plugin-t1-bindings-20261116/host-preview-01/cache-copy-check.json) checks installed plugin bytes against the generated package. [Active registration](D:/GFRelease0659/validation/plugin-t1-bindings-20261116/active-registration.json) records the final user's plugin registration, enabled state and preservation of other installed plugins.
- [Preparation](D:/GFRelease0659/validation/plugin-t1-bindings-20261116/preview-preparation-result.json) records the stable development runtime and unverified demo. [Source preservation](D:/GFRelease0659/validation/plugin-t1-bindings-20261116/preservation.json) records the existing dirty checkout and this increment's intended changes.

The skill passed the installed skill-creator validator. Actual model-driven conversation is the user's next test; these checks use the Codex app-server protocol without a model turn. No live database access or scientific workflow was tested.

## Continue

Keep the full shared engine scope, including GeoForge Database. Next connect the existing trusted review surface and durable jobs before exposing mutations. Add setup, discovery/acquisition, preparation, execution and calibration in tested steps. One issued plan approval covers its selected data; the model cannot create that approval. Job identity/status/cancellation must survive assistant disconnects and prevent duplicate starts. The earlier [transport report](D:/GFRelease0659/source/docs/GEOFORGE-PLUGIN-T1-CODEX-2026-11-16.md) remains the record of the first host connection.
