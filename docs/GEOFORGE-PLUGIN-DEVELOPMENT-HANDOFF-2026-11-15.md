# GeoForge plugin development plan and handoff

Date: 2026-11-15, Asia/Shanghai. Audience: the next development session.

## Latest session handoff — 2026-11-17

Read the [consolidated session handoff](D:/GFRelease0659/source/docs/GEOFORGE-SESSION-HANDOFF-2026-11-17.md) first. It records the current preview, preserved user state, all subsequent Desktop and setup-handoff repairs, test evidence and remaining work. The latest shared handoff increment passed **669 Python tests and 27 Node tests**, including synthetic response routing for all 127 model KIs; this does not establish 127 installations or scientific validity. The desktop shortcut targets the `ki-handoff-contract-20261116` build. At the November 17 inspection Desktop was closed and the RZWQM2 request remained waiting and unchanged. Native CLI immediate handoff and RZWQM2 Windows contracts remain open; Codex still exposes only three read-only operations, with T2 trusted review/durable jobs next on the plugin track. All work remains local and uncommitted. Older checkpoint and shortcut statements below are historical.

## Codex binding inspection and user preview — 2026-11-16

The shared service now adds `inspect_bindings` for KI/runtime receipt identities, helper consistency and authenticated adapter history, without exposing mutations. **328 tests passed, zero failures/skips**. The version 0.2.0 development preview is installed and enabled in the user's Codex profile and uses a separate unverified Demo project at `D:/GFRelease0659/codex-preview/project`. Actual Codex calls to all three inspection operations match direct service observations using normal user authority stores. Other plugins/settings are preserved; restart Codex and open a new chat for the user's first conversational test. See [user test instructions, evidence and limitations](D:/GFRelease0659/source/docs/GEOFORGE-CODEX-PREVIEW-2026-11-16.md).

Next connect trusted review and durable jobs, then expose database/setup/execution/calibration operations one tested step at a time. Full workflow, clean distributable runtime and other-host acceptance remain pending. Preserve the existing source/raster/Desktop fixes below.

## Codex MCP/plugin continuation — 2026-11-16

The dedicated stdio MCP adapter and generated local Codex plugin are implemented. **174 tests passed**. Actual Codex **0.148.0** installed the package in an isolated profile, discovered `get_capabilities` and `inspect_project`, and called both against a signed synthetic Demo project with current verification identities. The project was unchanged; acceptance used an ephemeral protocol context, zero model turns and zero persistent session files. The user's active Codex profile was not changed. See [implementation, evidence and host compatibility findings](D:/GFRelease0659/source/docs/GEOFORGE-PLUGIN-T1-CODEX-2026-11-16.md).

This proves the development plugin connection. Full engine exposure remains in scope, including GeoForge Database, setup, data preparation, execution and calibration. Only the two inspection tools are currently exposed. Next extend complete binding inspection, then trusted review/durable jobs and workflow operations in tested increments. Live database authentication, clean runtime installation, scientific workflows and other hosts remain unaccepted. The Desktop/raster repairs below already supersede the older source/packaging gap statements retained later in this handoff.

## Desktop failure-fix checkpoint on November 16

Three additional confirmed Desktop failures are repaired in local source: actual raster CRS must agree with its manifest before signing/publication; failed chat finalization reliably closes activity/stream ownership while preserving Stop and read-only semantics; local storage/destination failures persist a safe subset failure status and retain retry/recovery evidence. The final deduplicated regression run passed **523 tests and 2 subtests, with 1 POSIX-only skip and no failures**. A fresh separate Windows build passed frozen raster/CRS/NetCDF checks in both import orders and the actual Desktop entry smoke. See [changes, evidence and limits](D:/GFRelease0659/source/docs/DESKTOP-FAILURE-FIXES-2026-11-16.md).

The installed artifact and server KI sources were not changed; these fixes remain in this dirty checkout. Do not repeat the earlier fixed manifest/packaging findings or these three bugs as open source repairs. Clean-install/full GUI and live scientific workflow acceptance remain distinct. Continue the Codex-first T1 transport/host work below using the shared runtime behavior.

## Desktop raster packaging checkpoint on November 16

The separate raster packaging repair is complete in local source/build configuration. All Desktop specifications and the raw tag-release workflow now include the reader and native GDAL/PROJ assets. **57 focused tests passed**; a full Windows test build and a separate hook-based frozen build passed raster/NetCDF checks in both import orders. The existing installed/release artifact was not replaced. See [repair and frozen evidence](D:/GFRelease0659/source/docs/DESKTOP-RASTER-PACKAGING-2026-11-16.md). This supersedes the earlier open packaging finding below; clean-install/full GUI and non-Windows release acceptance remain separate. The Codex-first T1 continuation remains the next plugin step.

## Codex-first continuation — T1a, 2026-11-15

Following the user's Codex-first direction and confirmation of full-engine scope, the first read-only shared-service increment is implemented. `runtime_service.py` exposes versioned capability/project inspection with authenticated project selection, a bounded public-field whitelist and fixed errors. **143 tests passed, 0 failed, 0 skipped** (37 new service cases plus 106 existing regressions). Existing working changes are preserved. See [T1a implementation, contract and capability checklist](D:/GFRelease0659/source/docs/GEOFORGE-PLUGIN-T1-SERVICE-2026-11-15.md).

Next is the dedicated stdio MCP adapter and actual Codex connection. T1 host acceptance remains pending; no mutations are exposed. GeoForge Database remains runtime-owned and in scope, with live authentication/connectivity explicitly unchecked in this increment. The confirmed packaged raster gap remains a separate open repair; source dependency detection does not resolve it. This user-directed order supersedes the earlier next-step ordering retained below.

## Continuation checkpoint — 2026-11-15

The first T0 source increment is implemented and tested. Manifest rejection now persists a safe `download_failed` state; corrected retries retain the approved job, and recovery of signed published files clears stale failure state after verification. The original 76 tests plus five new direct/aggregate/recovery cases pass: **81 passed, 0 failed, 0 skipped**. Existing uncommitted work was preserved. See [T0 implementation and evidence](D:/GFRelease0659/source/docs/GEOFORGE-PLUGIN-T0-ACQUISITION-2026-11-15.md).

The separate actual packaged Windows raster check confirmed `raster_reader_unavailable` in the 0.6.59 artifact. Packaging is unchanged; this gap is the next separate tested increment, followed by the read-only T1 contract/transport. No plugin transport or actual Codex/Claude acceptance is claimed. The original plan below remains the reference for subsequent gates; do not repeat the repaired manifest bug as an open finding.

## Original handoff

Build one local GeoForge runtime that Desktop, Codex, Claude Code, Tencent WorkBuddy and DeepSeek Harness can use. Reuse the existing retrieval, Flow, path adaptation and native execution code. Each assistant gets a small plugin or connector that calls the same runtime. This handoff defines the implementation sequence; plugin development has not started.

The user agreed to this direction and asked for a plan for another session to take over. Work in small tracer bullets: demonstrate one useful behavior, test it, repair failures, then expand. This session adds documentation only.

## Start here

The working source is **D:/GFRelease0659/source**. The chat's default directory, **D:/BaiduNetdiskDownload/kiss-source-v0.6.9-windows**, is an older checkout and is not the implementation target.

| Item | Handoff state |
| --- | --- |
| Branch | `codex/windows-setup-update-20261017` |
| HEAD | `ec2d0d42bbcea0ef8d6ad32c023d1fd5ee6acb95` |
| Local tracking ref `origin/main` | `30adb3e498c63522882c594c1199278cc3c1545d`; recheck before relying on it as the latest server revision |
| Working tree | Contains uncommitted path fixes, tests and other pre-existing edits; HEAD alone does not contain this work |
| Python used for verification | `C:/Users/Administrator/AppData/Local/Programs/Python/Python311/python.exe` |
| Initial platform | Windows; keep the shared interface independent of assistant and operating system |
| Delivery state | Local source changes; not committed, pushed, released or installed into the packaged application by this work |

Inspect `git status --short` and applicable repository instructions before editing. Preserve the working tree. A new checkout at HEAD will omit the existing fixes: reuse this checkout, or deliberately carry the required changes into an isolated checkout. Do not reset or clean it.

Pre-existing edits in [helper_identity.py](D:/GFRelease0659/source/kiss/kiss_cli/helper_identity.py) and [test_setup_helper_identity.py](D:/GFRelease0659/source/kiss/tests/test_setup_helper_identity.py), plus untracked `kiss/pip/` and `pip/`, are outside this plugin work. Inspect ownership before touching them. The modified MODFLOW Python files include restoration to canonical server source; do not treat every modified model file as a workaround to discard.

Read the project terminology in [CONTEXT.md](D:/GFRelease0659/source/CONTEXT.md) and the existing [architecture plan](D:/GFRelease0659/source/docs/ARCHITECTURE-IMPROVEMENT-PLAN-2026-09-27.md). In particular, one plan approval includes its selected data; do not add a new approval prompt for every covered tool call.

## Agreed design

1. Server and main provide original KI sources and data services. Local machine paths do not belong in server KI changes.
2. The shared local GeoForge runtime owns Windows and other platform adaptation, runtime discovery, credentials, writable caches, project state, workers and evidence. Desktop remains a client of this runtime.
3. Codex, Claude Code, WorkBuddy and DSH provide conversation and presentation. Their packages register tools and supply workflow skills; they do not implement four copies of the scientific or retrieval logic.
4. Existing projects retain their KI, helper, runtime and adapter bindings until the existing explicit review/adoption process changes them. Pulling main or selecting another library must not silently rewrite an existing project.
5. Keep caches and generated outputs outside KI source directories. Preserve original source bytes, provenance and hashes. Unknown future source/path contracts must fail clearly rather than apply speculative rewrites.
6. Keep the GeoForge-key retrieval route. Credentials and private manual-delivery details remain in the runtime and trusted UI, outside model context and ordinary logs.
7. Preserve issued reviews, approved plans, acquisition receipts, execution receipts and scientific checks. A download, process exit or model statement is not proof of scientific readiness.

The initial implementation may use the existing Desktop review/settings screens. A standalone runtime without Desktop is a later milestone that needs its own genuine user review surface. The native models, helpers and environments still need installation alongside the plugin.

## Existing components to reuse

| Responsibility | Starting point |
| --- | --- |
| State-filtered tools and dispatch | [api.py](D:/GFRelease0659/source/kiss/kiss_cli/api.py), especially `tool_schemas` and `execute_tool` |
| Existing CLI entry point | [cli.py](D:/GFRelease0659/source/kiss/kiss_cli/cli.py), registered as `kiss` in [pyproject.toml](D:/GFRelease0659/source/kiss/pyproject.toml) |
| Flow and review authority | [flowrun.py](D:/GFRelease0659/source/kiss/kiss_cli/flowrun.py), [flowgate.py](D:/GFRelease0659/source/kiss/kiss_cli/flowgate.py), [plan_review.py](D:/GFRelease0659/source/kiss/kiss_cli/plan_review.py) |
| Execution and calibration workers | [execution.py](D:/GFRelease0659/source/kiss/kiss_cli/execution.py), [calibration.py](D:/GFRelease0659/source/kiss/kiss_cli/calibration.py) |
| Data discovery and acquisition | [obs_access.py](D:/GFRelease0659/source/kiss/kiss_cli/obs_access.py), [obs_subset.py](D:/GFRelease0659/source/kiss/kiss_cli/obs_subset.py), [acquire.py](D:/GFRelease0659/source/kiss/kiss_cli/acquire.py), [data_contract.py](D:/GFRelease0659/source/kiss/kiss_cli/data_contract.py) |
| Reviewed readers and converters | [project_data_tools.py](D:/GFRelease0659/source/kiss/kiss_cli/project_data_tools.py) and [fallback design](D:/GFRelease0659/source/docs/DATA-READER-FALLBACK.md) |
| Immutable KI and local paths | [ki_adaptations.py](D:/GFRelease0659/source/kiss/kiss_cli/ki_adaptations.py), [ki_modflow_paths.py](D:/GFRelease0659/source/kiss/kiss_cli/ki_modflow_paths.py), [ki_tree.py](D:/GFRelease0659/source/kiss/kiss_cli/ki_tree.py), [ki_copy.py](D:/GFRelease0659/source/kiss/kiss_cli/ki_copy.py), [ki_updates.py](D:/GFRelease0659/source/kiss/kiss_cli/ki_updates.py) |
| Bundled helper loading | [harness_runtime.py](D:/GFRelease0659/source/kiss/kiss_cli/harness_runtime.py) |

[mcp.py](D:/GFRelease0659/source/kiss/kiss_cli/mcp.py) currently discovers/configures other MCP connections. It is **not a GeoForge MCP server**. A new server façade, durable external job interface and host packages are still required. Do not expose GUI HTTP routes wholesale or assume the current Python wheel contains all runtime assets.

## Baseline evidence and remaining gaps

Retrieval already has authenticated catalogue/schema discovery, direct downloads, approved subset jobs, verification, recovery and reviewed project readers. The later [September subset retest](D:/GFRelease0659/source/docs/issues/GEOFORGE-SUBSET3-RETEST-2026-09-16.md) resolved several earlier server findings. The [October acquisition and reader report](D:/GFRelease0659/source/docs/issues/CANADIAN-NEW-SITE-READINESS-2026-10-05.md) records real HYDAT and Agrométéo delivery and DeepSeek reader runs. Do not reopen historical findings merely because an older report lists them.

Fresh local verification on November 15 passed **76 existing tests**: 39 subset, 14 mixed acquisition and 23 status tests. Two additional probes reproduced one Desktop bug: wrong manifest identity or part count is rejected without downloading/publishing files, but the saved acquisition remains `ready` with no recorded error. The validation happens before the failure-persistence block in `obs_subset.download`.

Evidence is in [retrieval-current-20261115](D:/GFRelease0659/validation/retrieval-current-20261115), especially [wrong-job state](D:/GFRelease0659/validation/retrieval-current-20261115/manifest-wrong_job.json), [part-count state](D:/GFRelease0659/validation/retrieval-current-20261115/manifest-part_count.json) and [successful diagnostic results](D:/GFRelease0659/validation/retrieval-current-20261115/repro-results.xml). The initial combined log also contains two fixture-setup failures; the corrected diagnostic rerun passed. These probes assert the current bug, so convert them into desired-behavior regressions before fixing it. No live service or real credentials were used.

Raster inspection supports `rasterio`, but package requirements/specs do not guarantee it. Check the actual packaged Windows build before declaring it broken or adding dependencies. MODFLOW's five general GIS input requirements were absent from the isolated native-test fixture; that does not establish missing server datasets or an unimplemented acquisition system. A representative acquisition-to-model-input check remains necessary.

The November 14 [path and native results](D:/GFRelease0659/validation/ki-desktop-upgrade-run-20261114/results.txt) establish canonical source preservation, external caches, Windows long paths, nine lifecycle checks and real MODFLOW calibration/replay. Final shared path tests passed 81 cases; the final MODFLOW projection suite passed 39. These suites overlap and must not be summed into a unique total.

Full library acceptance/adoption remained blocked at the last checked revisions: MODFLOW6, EPIC, BMI, ESMF, PyMT and Climate_Projection failed package validation. The latest checked main change did not change those package trees. The successful native comparison was fresh C: versus fresh D:, **not an accepted upgrade**. See [consolidated status](D:/GFRelease0659/validation/ki-desktop-upgrade-run-20261114/run-status.json) and [validator findings](D:/GFRelease0659/validation/ki-desktop-upgrade-run-20261114/updater-tracer/real-abc-03/review-summary.json). Recheck current server revisions before assigning fixes. Never bypass these gates to obtain a plugin demonstration.

## Implementation sequence

Each stage should produce a small reviewable patch and an evidence record. Complete the relevant checks before expanding scope. Keep unrelated server package repairs separate from plugin transport changes.

| Stage | Deliverable | Acceptance checkpoint |
| --- | --- | --- |
| T0 | Baseline and acquisition status repair | Reproduce the manifest bug, add desired-behavior regressions, then persist a safe failure state/error without accepting files or breaking retry/recovery. Existing subset, mixed-delivery and status tests still pass. |
| T1 | Shared service contract and read-only MCP connection | Codex and Claude can inspect the same selected project, capabilities and readiness through the actual transport. Results agree with Desktop; unavailable dependencies are reported honestly. No execution or approval tools are enabled yet. |
| T2 | Trusted review integration and durable jobs | Review, approved execution, reconnect, duplicate request handling, explicit cancellation and service restart obey the same Flow rules. Real work can proceed only after this checkpoint. |
| T3 | One native KI workflow through Codex and Claude | An admissible project goes through review, native execution and evidence retrieval in both hosts. Equivalent declared inputs and runtime produce equivalent case checks. Cancellation/retry and project isolation are demonstrated. |
| T4 | Existing data workflow through the same service | One real catalogue selection goes through existing acquisition, verification, reader/preparation and input binding. Exact-request reuse works; changed or mismatched evidence is rejected. No new retrieval backend is introduced. |
| T5 | Installable runtime and remaining hosts | Install from a clean user environment, then run the same accepted workflow in WorkBuddy and DSH. Runtime updates preserve pinned projects. Each host receives its own actual acceptance result. |

### T0 baseline and repair

Record source revision, working changes, dependency versions and relevant artifact hashes in a new evidence directory. Keep older reports intact. Run tests with isolated app state, guard/verification directories and synthetic signing keys outside synthetic projects. Block real network/credential access for offline tests. The earlier test harness shows the required isolation, but do not rerun it into its historical evidence directory.

Start with `test_obs_subset.py`, `test_acquisition_mixed_delivery.py` and `test_acquisition_status.py` under `D:/GFRelease0659/source/kiss/tests`. Add focused wrong-job and part-count failure tests. Preserve the original rejection, approval binding and safe retry behavior; do not turn rejection into a successful download or leak manifest URLs in errors. The direct download path and aggregate acquisition status must agree.

Inspect the packaged raster capability as a separate check. Repair packaging only if the actual build fails that check.

### T1 service contract and read-only tracer

Create a narrow application service around existing components, moving only orchestration that is genuinely tied to GUI handlers. Desktop and plugins must use the same underlying validation and state transitions.

Define a versioned request/result contract before adding mutations. The following operation groups are proposed, not existing commands:

| Group | Proposed scope |
| --- | --- |
| Capabilities and projects | Service/protocol version, installed capabilities, selected project and KI identity, read-only readiness |
| Plan review | Prepare/inspect an issued review and open the trusted review surface; observe the recorded decision |
| Jobs | Start an already approved step, inspect status/events, request cancellation and reconnect to an existing job |
| Data and evidence | Filtered catalogue/schema/estimate results, approved acquisition, reviewed preparation and bounded artifact/receipt retrieval |

Use project, issued-review, approved-plan, step and job identities. Resolve actual paths and runtime settings inside the service from existing bindings. Do not add a generic model-facing shell executor or accept arbitrary replacements for approved commands, working directories and timeouts.

Start with stdio MCP. Reserve stdout for protocol messages and send redacted diagnostics elsewhere. Use structured errors and bounded output. Other transports can follow a demonstrated need. Names such as `geoforge serve` or `geoforge mcp`, if chosen, are new interfaces to implement, not commands available today.

### T2 review and worker lifecycle

Initially open the existing Desktop review screen from a service-issued reference and observe its persisted decision. Keep one plan approval covering its selected data and steps. Do not expose a model-callable `approve` operation or translate free-text chat consent into a signed approval. Host tool permission and GeoForge plan approval are different controls.

Bind execution to the current project, issued review, plan, input inventory, reader/adapter hashes and pinned KI/runtime. Reject stale reviews, changed inputs, cross-project references and forged decisions. If Desktop is unavailable, return an actionable waiting state; never silently approve. A standalone review UI must use the same authority later.

Persist job identity, request fingerprint, attempt, phase, progress, cancellation and final evidence outside the assistant process. An MCP client disconnect is not an explicit job cancellation. Reconnecting or retrying a transport request must not start a duplicate native run. Explicit cancellation must stop the relevant descendants and record the outcome.

After a runtime restart, reconcile authoritative worker/evidence state or report interruption. Do not infer completion from a PID or output file, and do not automatically rerun scientific work. Distinguish reconnecting to a job from resuming a simulation: simulation resume requires explicit support from that KI. Preserve project locking when two hosts act on the same project, and regenerate short-lived capabilities through their issuer after restart.

### T3 native workflow

Use MODFLOW6 canonical C as an existing component/native reference, with the known source and runtime hashes. Its publication/readiness blockers still apply. For a full approved host demonstration, first obtain a genuinely accepted package/project or choose another already accepted KI with independently checked expected results. Document the choice; do not relabel the existing engineering fixture as production acceptance.

Exercise the same declared case from Codex and Claude, including real tool calls, actual review, native execution, job monitoring and final artifacts. Compare scientific outputs using the case's justified tolerances; timestamps, job IDs and signatures need not be byte-identical. Keep raw KI and helper hashes unchanged. Include separate-drive, spaces/Chinese path, unrelated launch-directory and external-cache cases from the current path work.

Changing the available KI library must leave an existing project pinned. Test explicit adoption only after its package/review prerequisites genuinely pass. Report blocked adoption separately from a passing fresh-project run.

### T4 data workflow

Use the existing GeoForge key through runtime settings, never plugin manifests or model arguments. Select a small real dataset from current catalogue/schema evidence that an admissible KI case can use; do not hard-code a guessed dataset ID or begin with a large archive download. Reuse existing signed exact-request acquisition when valid.

Verify raw checksums, requested area/time/variables, reader or converter review, preserved raw inputs, generated output hashes and model input binding. Carry missing data, units, flags and timezone uncertainty into the result. A valid receipt is not a scientific sufficiency claim. If the chosen source uses manual delivery, retain the normal private handoff UI and continuation checks. Add current server follow-up only for a reproduced server discrepancy.

### T5 packaging and host adapters

Package the verified harness/helpers, recipes and runtime acquisition logic required by `harness_runtime.py`; the existing `kiss_cli` wheel alone is insufficient. Test runtime discovery, first install, version compatibility and restart after update in a clean Windows user environment. Updating a plugin/runtime must not silently replace project-owned bindings, helpers or caches.

Keep shared workflow instructions in one maintained source, with small host-specific manifests and presentation/approval bridges. Default to MCP plus skills where supported; WorkBuddy's CLI-plus-skill route is a fallback if a verified host limitation makes it preferable. Do not depend on host hooks for scientific correctness.

Verify actual host behavior rather than assuming identical installation formats or approval semantics:

| Host | Primary documentation checked on 2026-11-15 |
| --- | --- |
| Codex | [Plugin packaging and MCP configuration](https://developers.openai.com/plugins/build/plugins) |
| Claude Code | [Plugin overview](https://code.claude.com/docs/en/plugins) |
| Tencent WorkBuddy | [Connector specification with MCP and CLI alternatives](https://open.workbuddy.cn/docs/connector) |
| DeepSeek Harness | [MCP client](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/mcp/mcp-client/README.md), [plugin manager](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/boot/plugin-manager/README.md), [skills](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/skill/skill-filesystem/README.md) |

These documents establish extension capability, not a tested GeoForge adapter. DSH plugin-install approval alone does not establish GeoForge plan-review integration. Recheck each host's current manifest/runtime contract when implementing it.

## Verification and completion

Reuse existing tests around Flow, plan review, execution, acquisition, project readers, calibration and path updates. Add behavior tests at the new service/transport boundary: Desktop/service parity, forged or stale review rejection, reconnect without duplicate execution, explicit cancellation, interruption recovery, concurrent project access, output bounds and secret redaction. Exercise a real stdio client as well as direct service calls. Run broader regression suites after shared-core changes when their impact warrants it.

Retain the canonical source tests in `test_modflow_desktop_projection.py`, `test_modflow6_windows.py`, `test_ki_tree.py`, `test_ki_alias_lifecycle.py` and `test_ki_update_extraction_paths.py` when modifying those boundaries. Do not weaken source identity, checksum, publication or readiness assertions to make integration pass.

For each stage, record: source revision and local diff, exact test command/environment, passed/failed/skipped/blocked counts, live versus mocked dependencies, host/runtime versions, and the evidence paths. Separate local unit results, actual host acceptance and scientific case validation. Preserve failed attempts with their correction instead of overwriting history.

The first usable milestone is T3 in Codex and Claude with the Desktop review dependency stated. The complete cross-host milestone adds T4 and T5, including WorkBuddy and DSH acceptance and an installed runtime. Removing the Desktop dependency requires a tested replacement review/settings surface. Public marketplace publication and a broad migration of all KIs are separate delivery decisions.

## Prompt for the next session

> Continue the GeoForge plugin development plan at D:/GFRelease0659/source/docs/GEOFORGE-PLUGIN-DEVELOPMENT-HANDOFF-2026-11-15.md. Work in D:/GFRelease0659/source, not the older BaiduNetdisk checkout. Inspect and preserve the current uncommitted work. Start at T0 with the reproduced manifest-status bug, then build the read-only T1 service/MCP tracer and proceed through the acceptance checkpoints one small change at a time. Reuse the existing retrieval and Flow code. Keep server KI sources original, local paths/caches in the runtime, existing projects pinned, and genuine review/validation gates intact. Do not claim plugin, live-server or accepted-upgrade success from component tests. Record evidence and update this handoff as stages complete.
