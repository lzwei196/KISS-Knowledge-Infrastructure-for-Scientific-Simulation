# GeoForge T1: Codex MCP transport and local plugin

Date: 2026-11-16. Working checkout: `D:/GFRelease0659/source`.

The Codex development plugin now calls the shared GeoForge runtime through a dedicated stdio MCP adapter. The final combined regression run passed **174 tests**. Actual installed Codex **0.148.0** loaded the generated plugin from its cache, discovered both tools and called them successfully against a signed synthetic project. This completes the first read-only connection increment; full workflow exposure remains incremental.

## Scope and architecture

`Codex → GeoForge plugin/skill → stdio MCP → RuntimeService → existing GeoForge engine`

The runtime remains responsible for database credentials, project state, KI/runtime identities, reviewed plans, data acquisition, workers and scientific evidence. The plugin contains tool registration and workflow guidance. Database API functionality remains part of the full-engine design. This increment reports its presence but does not expose or authenticate it.

| Available now | Still to expose and validate |
| --- | --- |
| `get_capabilities`: versioned operation catalogue and dependency detection | KI discovery/setup and complete binding inspection |
| `inspect_project`: authenticated project selection, bounded status and existing verification identities | GeoForge Database discovery, acquisition and data preparation |
| Codex package generation and real host calls | Trusted review integration and durable jobs/status/cancellation |
| Existing Flow and receipt validation reused | Execution, calibration, outputs and scientific validation |

No mutation tool or model-callable approval is registered. A verified preflight is not proof of plan approval, execution or scientific validity. The normal approved-plan scope should continue to include its selected data without adding per-call approval prompts.

## Source changes

- [MCP adapter](D:/GFRelease0659/source/kiss/kiss_cli/mcp_server.py): dedicated module entry, official optional `mcp==2.3.0` SDK, two read-only tools, serialized service calls and bounded public result envelopes. Importing it does not start the GUI or the main CLI.
- [Shared service](D:/GFRelease0659/source/kiss/kiss_cli/runtime_service.py): one copied operation catalogue now serves both capability inspection and transport registration. Existing inspection semantics are retained.
- [Package metadata](D:/GFRelease0659/source/kiss/pyproject.toml): optional `mcp` dependency and `geoforge-mcp` console entry. Existing Rasterio and other dependency changes are retained.
- [Package builder](D:/GFRelease0659/source/tools/build_geoforge_codex_plugin.py), [manifest template](D:/GFRelease0659/source/integrations/codex/plugin.json) and [shared skill](D:/GFRelease0659/source/integrations/skills/geoforge/SKILL.md): generate an installation-local marketplace for an explicit runtime and project. The builder does not install dependencies, start a server or alter host settings.
- [Transport tests](D:/GFRelease0659/source/kiss/tests/test_mcp_server.py) and [package tests](D:/GFRelease0659/source/kiss/tests/test_codex_plugin_package.py): 17 and 14 cases respectively.

The adapter starts with an existing absolute project directory:

```powershell
& '<runtime-python>' -m kiss_cli.mcp_server --project '<absolute-project-directory>'
```

`GEOFORGE_PROJECT` is a fallback only when the flag is omitted. An explicit empty flag is rejected. The configured interpreter must already import GeoForge and the optional MCP SDK. The console entry is declared but was not globally installed for this acceptance run.

The service's 32 KiB limit applies to its envelope, not the complete MCP wire message: MCP carries the result as both structured content and JSON text, plus protocol overhead. Routine Python output from service calls is suppressed to protect stdout framing. Native file-descriptor writes by future adapters are outside this increment's acceptance.

## Codex packaging contract proven locally

Generate a new output directory whose parent already exists, outside the project and runtime executable directory:

```powershell
& '<python>' 'D:/GFRelease0659/source/tools/build_geoforge_codex_plugin.py' `
  --runtime-python '<runtime-python>' `
  --project '<absolute-project-directory>' `
  --output '<new-absolute-marketplace-directory>'
```

The generated marketplace contains exactly four files:

```text
.agents/plugins/marketplace.json
plugins/geoforge/.codex-plugin/plugin.json
plugins/geoforge/mcp.json
plugins/geoforge/skills/geoforge/SKILL.md
```

Runtime and project paths are JSON arguments, never a shell command. Existing destinations are refused. Templates contain no installation-specific paths or credentials; generated packages contain local paths and should be regenerated for another installation.

The tested Codex 0.148.0 client installed portable root-manifest variants but did not expose their MCP server. Its compatibility manifest under `.codex-plugin/plugin.json`, with explicit `mcpServers` and `skills` paths and no root `plugin.json`, loaded successfully. The builder therefore emits the tested compatibility format. Recheck newer clients before migrating to the portable format; this is not a claim of general host compatibility. References: [OpenAI plugin construction](https://developers.openai.com/plugins/build/plugins), [desktop deployment](https://developers.openai.com/plugins/deploy/desktop-only).

Codex filters the child environment. The generated MCP entry explicitly passes through only `PROCESSOR_ARCHITECTURE`, `PROCESSOR_ARCHITEW6432` and `PROCESSOR_IDENTIFIER` using Codex's `env_vars` field, preserving the OS metadata used by existing runtime identity checks. It embeds no values or secrets. Without this, the signed fixture correctly appeared stale because `platform.machine()` changed in the child. Verification and runtime identity code were not weakened. This Codex-specific field is outside the strict portable [Agent Plugins MCP schema](https://agent-plugins.org/schemas/1.0.0/mcp.schema.json); the file does not claim that schema.

## Validation and evidence

Evidence root: `D:/GFRelease0659/validation/plugin-t1-mcp-20261116`.

- [Final pytest summary](D:/GFRelease0659/validation/plugin-t1-mcp-20261116/r3/summary.json) and [JUnit results](D:/GFRelease0659/validation/plugin-t1-mcp-20261116/r3/results.xml): **174 passed**, no failures/skips. These cover 37 shared-service cases, 17 transport cases, 14 package cases and 106 existing status/verification/acquisition regressions. Source hashes were unchanged during the run; the harness recorded no blocked network or secret-store attempts.
- Raw transport tests use real subprocess pipes and an independent JSON-lines client. They cover handshake, discovery, calls, error envelopes, redaction, concurrent reads, shutdown, arbitrary working directories, Unicode/spaces, project selection precedence and SDK-free startup/help. Signed verified and unsigned KI cases agree with direct service inspection. Only the exact loopback socketpair needed by Windows asyncio is allowed by the test network guard.
- [Actual Codex acceptance](D:/GFRelease0659/validation/plugin-t1-mcp-20261116/host-check-08/result.json): marketplace registration, plugin installation, tool discovery and both actual calls through `codex app-server`. The selected synthetic Demo KI remained verified/current with matching identities; project bytes were unchanged. [Installed cache comparison](D:/GFRelease0659/validation/plugin-t1-mcp-20261116/host-check-08/cache-copy-check.json) checks the installed plugin against the generated package.
- The host run used an isolated `CODEX_HOME` and user/app-data directories, with fixture-only Flow/verification stores added to that test package. It submitted **zero model turns**, used one ephemeral protocol context and created **zero persistent session files**. It did not install into the user's active Codex profile. The fixture package is acceptance evidence, not the user's production installation.
- The shared skill passed the installed skill-creator validator. [Preservation record](D:/GFRelease0659/validation/plugin-t1-mcp-20261116/preservation.json) records original working-tree hashes and the narrowly intended updates.

The development venv uses system site packages and a `.pth` pointing to this source checkout plus `ki_tools_common`. This proves the development connection, not a clean distributable runtime installation. No real database credentials, live database request, scientific model job, model-driven conversation, WSL runtime, Claude, WorkBuddy or DSH acceptance is claimed.

Earlier failed attempts are retained under the evidence root. A long temporary path broke an existing Windows `copytree` fixture; shortening the test root fixed that harness issue. Early transport failures came from test guards replacing `Popen` incompatibly and blocking Windows asyncio loopback IPC. Portable-manifest and missing-architecture runs document the host findings above. The final results supersede them without changing Flow, receipt or science gates.

## Continue one tested step at a time

Next, extend the shared service's bounded contract for the complete KI/helper/runtime/adapter bindings required before mutations, then connect the existing trusted review surface and durable jobs. Add database discovery/acquisition, setup, execution and calibration as separately tested operations over the existing engine. Preserve issued approvals and signed evidence; never expose unrestricted internal dispatch or fabricate approval from a model tool call. Jobs must survive assistant disconnects, support status/cancellation and prevent duplicate starts.

The separate [raster packaging repair](D:/GFRelease0659/source/docs/DESKTOP-RASTER-PACKAGING-2026-11-16.md) and [Desktop failure fixes](D:/GFRelease0659/source/docs/DESKTOP-FAILURE-FIXES-2026-11-16.md) already exist in this checkout and were preserved. The old installed artifact was not replaced by this work. Keep clean-install/full GUI acceptance distinct from the proven development plugin connection.
