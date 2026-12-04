---
name: geoforge
description: Inspect the selected GeoForge scientific project's status, KI bindings, data readiness and runtime capabilities through its local GeoForge service. Use for GeoForge project questions and to establish which GeoForge workflow operations are available.
---

Use the registered GeoForge MCP connection for the project selected by its host configuration.

Call `get_capabilities` first. Use the returned `project_id` with `inspect_project` for progress and `inspect_bindings` for KI, runtime, helper and adapter evidence when advertised. Follow the operation schemas actually advertised by that service; tool names may carry the host's MCP namespace. Do not infer an available operation from an installed dependency or from a capability discussed in earlier chat.

Explain the returned facts in the user's terms. Keep dependency detection, current project preflight, plan approval, acquired files, execution evidence and scientific validation distinct. `found` means a dependency was detected in the service interpreter, not that a model can use it. `runtime_binding_sha256` identifies recorded backend/path bindings, not a fresh executable checksum. Unknown or unchecked fields remain unknown or unchecked.

Binding inspection grants no execution authority. Helper `local_consistent` means the files match a local marker, not that a publisher authenticated them. A true `lineage_match` means that helper source matches checked signed adapter history. Adapter `unrecorded` means no lineage was found; `unavailable` means the evidence could not be confirmed. A current adapter can coexist with an unverified project preflight.

This package revision exposes inspection only. Database search/acquisition, setup/repair, planning/review, preparation, execution/calibration and result publication are intended extensions of the same runtime. When a requested operation is unavailable, identify that limitation and preserve the user's intended workflow. Do not manufacture completion or use direct filesystem edits, shell execution or database calls to bypass missing service operations, issued reviews or receipts.

Keep GeoForge keys and private delivery details in the runtime's trusted settings/review interface. Do not request keys in chat or place them in tool arguments. One GeoForge plan approval includes its selected data; an assistant's statement or host tool permission is not that approval.

If project evidence is stale or unavailable, report the returned fixed error and the need to inspect the project in GeoForge. Do not repair configurations, create replacement signing material or adopt another KI merely to make inspection succeed.
