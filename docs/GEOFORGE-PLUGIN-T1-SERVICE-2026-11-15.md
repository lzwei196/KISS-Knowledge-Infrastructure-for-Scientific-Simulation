# GeoForge T1a: read-only runtime service

Date: 2026-11-15, Asia/Shanghai. Source checkpoint; not a packaged release.

The first shared-service increment is implemented in [runtime_service.py](D:/GFRelease0659/source/kiss/kiss_cli/runtime_service.py). It exposes capability and selected-project inspection through a versioned Python interface. **143 tests passed, 0 failed, 0 skipped**, including 37 new service cases and 106 existing status, acquisition-status and verification cases.

The user subsequently selected Codex-first development and confirmed that the full engine, including GeoForge Database, remains the target. This allows read-only T1 work before the separate packaged raster repair. The raster gap remains open; dependency detection in the source interpreter does not establish packaged capability.

T1 as a whole is still incomplete. No MCP server, Codex installation, actual host tool call, live database request, durable job service or new approval interface is delivered by this increment.

## Implemented contract

The host constructs `RuntimeService` with one existing absolute project directory. The resulting `project_id` identifies that binding; it is not a bearer credential or execution permission. Relative/missing directories are rejected. Tool requests cannot supply a new project path. Directory replacement or a changed Flow state during inspection is rejected.

The external boundary is `service.call(operation, arguments)`:

| Operation | Arguments | Result |
| --- | --- | --- |
| `get_capabilities` | `{}` | Selected project ID, the two exposed operation schemas, service interpreter/platform, dependency detection and database integration status |
| `inspect_project` | `{"project_id": "<returned ID>"}` | Authenticated KI selection, bounded status fields, data counts and current project-verification identities |

Successful responses contain `schema_version: "geoforge.runtime.v1"`, `ok: true` and `result`. Failures contain the same version, `ok: false` and a fixed `error.code` / `error.message`. Extra arguments, unknown operations and a different project ID are rejected. Serialized responses are capped at 32 KiB of UTF-8 JSON. No generic dispatcher to existing mutating tools is exposed.

Project inspection reuses `project_status.snapshot` and `project_verification.status`. It retains Desktop's display interpretation, including the limited influence of saved agent reports on display failure/next-actor status. It does not forward raw reports, goals, summaries, review requests, private delivery details, paths, exceptions or acquisition histories. KI selection comes from separately authenticated Flow state, never the display's report fallback.

Identity fields are returned only when the existing project-verification reader establishes a current authenticated receipt:

- `ki_sha256`: the project KI content digest.
- `runtime_binding_sha256`: the existing runtime binding digest, covering backend/path settings; this is not a newly measured model executable checksum.
- `manifest_sha256`: the effective manifest digest.

Stale, forged or unverified receipts yield no identity block. Helper and adapter identity checks remain explicitly `not_checked`. `verification.can_run` retains the existing preflight observation; the service always reports `execution_enabled: false`. It does not grant approval or establish independent scientific validation.

Dependency discovery uses module specifications without importing the scientific dependency. `found`, `missing` and `unknown` describe this service interpreter only; `usability` remains `not_checked`. GeoForge Database is reported as an existing integration with `exposure: not_exposed` and authentication/connectivity `not_checked`. Capability inspection does not read a key or refresh a catalogue.

## Read-only and concurrency boundaries

Inspection does not change project bytes or timestamps, repair configuration, sign new evidence, run preflight, obtain data or execute models. It uses the existing Flow synchronization lock, which may create a lock file in the external host registry. It never substitutes a new key/registry when authority is missing.

The service checks the bounded Flow-state file before and after inspection and reauthenticates against the host's current-pointer registry at the end. It also rejects disagreement between the status projection and the later preflight observation. These are status observations, not an atomic snapshot of every project file and not execution authority. Future mutations must revalidate their own approvals and input identities at dispatch.

Acceptance here covers native Windows source operation. Supervised WSL startup can perform its own runtime identity probe and has not been accepted through this service. Large-project inspection cost, full helper/adapter identity exposure, transport schemas and actual host behavior remain separate work.

## Verification and preservation

Tests are in [test_runtime_service.py](D:/GFRelease0659/source/kiss/tests/test_runtime_service.py). They exercise real synthetic signed Flow state and the shared readers, covering Desktop status parity, project binding, unrelated launch directories, Chinese/spaced paths, private-field redaction, dependency discovery, invalid requests, missing host authority, forged state/receipts, changed runtime bindings, concurrent state/registry changes, immutable returned operation descriptors and the response-byte limit.

Service-read tests prohibit credentials, network, subprocesses and scientific/preflight checks, and compare project file bytes and modification times. Existing verification regressions also use their established harmless local fixtures. No live service, account, dataset or scientific simulation is used.

| Evidence run | Outcome |
| --- | --- |
| `baseline` | 106 existing cases passed |
| `service-first` | 37 new service cases passed |
| `regression` | All 143 cases passed together |

The counts overlap; they are not additive. The final combined run recorded zero network attempts and zero real secret-store reads. Relevant source hashes were unchanged during that run. Independent read-only review informed the whitelist, authority checks and explicit identity limitations.

Evidence root: [plugin-t1-service-20261115](D:/GFRelease0659/validation/plugin-t1-service-20261115). See [JUnit results](D:/GFRelease0659/validation/plugin-t1-service-20261115/regression/results.xml), [run summary](D:/GFRelease0659/validation/plugin-t1-service-20261115/regression/summary.json), [initial state](D:/GFRelease0659/validation/plugin-t1-service-20261115/before.json) and [preservation record](D:/GFRelease0659/validation/plugin-t1-service-20261115/preservation.json). The isolated runner records its exact arguments and refuses to overwrite an existing evidence label.

Work remains in `D:/GFRelease0659/source` on the existing checkout. All 34 pre-existing modified/untracked files were recorded before this increment. The handoff receives an intentional additive checkpoint; other pre-existing files retain their original bytes. No commit, reset, clean, installation or packaged-build modification is part of this step.

## Full-capability continuation

Every supported engine workflow remains in scope. Existing backend implementation is distinct from service exposure and host acceptance.

| Capability family | Service checkpoint | Next acceptance |
| --- | --- | --- |
| Project/status inspection | Implemented and tested in native source | Real stdio MCP calls, then actual Codex and Claude comparison |
| KI guidance and identities | Current KI/manifest/runtime binding observations only | Guidance discovery and authenticated helper/adapter identities |
| Project creation and planning | Not exposed | Shared context creation, input inventory and plan/replan behavior |
| Installation and repair | Not exposed | Reuse setup/preflight/KDT through bounded jobs and existing review rules |
| Database discovery | Integration retained; live operations not exposed | Catalogue/schema/resolution/estimate behavior with exact source claims |
| Review/settings/manual delivery | Existing Desktop implementation retained | Trusted UI bridge; observe decisions, never expose model-callable approval |
| Acquisition and preparation | Existing implementation retained; not exposed | Approved delivery, recovery, reviewed conversion and input binding |
| Native execution/calibration | Not exposed | Durable jobs, project isolation, reconnect, deduplication, cancellation and receipts |
| Results and presentation | Status facts only | Bounded evidence/artifact retrieval and host presentation |
| Distribution and other hosts | Not packaged | Runtime assets, generated host adapters/skills, clean-install and per-host acceptance |

Next small increment: implement a dedicated stdio MCP adapter for these same two operations, with protocol-only stdout and real subprocess transport tests. Use a dedicated entry point rather than Desktop CLI/GUI startup. After transport verification, exercise Codex against an isolated known project before expanding operations. Keep the original T2-T5 review, job, scientific-workflow and distribution gates; a working connection does not complete them.
