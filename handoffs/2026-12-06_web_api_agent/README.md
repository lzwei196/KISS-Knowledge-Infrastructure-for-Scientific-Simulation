# Web GeoForge API Agent -> Desktop Handoff (2026-12-06)

Branch: `origin/web-api-agent-20261206` (based on `origin/web-updates` `f6b77d19`).

This branch delivers the complete **GeoForge API Agent** upgrades from the Web platform so Windows (`windows-version`), macOS (`mac-version`), and Linux (`linux-version` / `desktop-app`) Desktop agents can pull and integrate them on any device.

---

## 1. How Desktop Agents Pull This Branch

```bash
git fetch origin
git merge origin/web-api-agent-20261206
```

This branch intentionally does **not** edit `kiss/kiss_cli/api.py` or `kiss/kiss_cli/gui.py` directly so `git merge` succeeds with **zero merge conflicts** on all three platform branches.

---

## 2. What Merges Ready-to-Use (Zero Hand-Edits Needed)

| Path | What it provides |
|---|---|
| `kiss/kiss_cli/filetools.py` | Adds DSH `Spill` (`_tool_output/<turn>-<nnn>-<tool>.txt` for tool outputs >20,000 chars, showing first ~6k + last ~12k chars), `keep_ends`, and cross-platform bundled `tools/ripgrep/rg[.exe]` discovery on top of the Nov 17 numbered reads, ripgrep `search_files`, and read-before-edit `edit_project_file`. |
| `kiss/geoforge_api_runtime/` | Complete, cross-platform Python package with **zero server dependencies**:<br>• `DesktopAgentSession`: Context manager wrapping one Desktop chat turn with **`statemem` (default)** or **`kimem_v_three` (KIMem 0.3.2)**, restoring `kiss_cli.api` hooks on `__exit__` so long-lived GUI processes never stack wrappers.<br>• `resolve_desktop_provider` & `list_desktop_models` + `desktop_api_models.json`: Multi-vendor OpenAI-compatible catalog (DeepSeek Chat/Reasoner, Bailian Qwen 27B/Flash/Max/Plus, Kimi K3.1 Pro, GLM-5.3, Doubao Seed 2.1 Pro, Hunyuan TurboS).<br>• `context.py`, `memory_methods.py`, `memory_methods_fc.py`, `kimem/`, `profiles/`: Full `StateMem` and `KIMem 0.3.2` implementations compatible with Desktop's `_openai_turn(..., handle=None)` and `_post(..., wire=..., handle=...)` signatures. |
| `kiss/tests/test_geoforge_api_runtime.py` | Standalone cross-platform test suite verifying `Spill`, model catalog, `StateMem`, `KIMem 0.3.2`, thinking-field stripping, and hook restoration against Desktop's `kiss_cli.api`. |

Verify immediately after merging:
```bash
pytest -q kiss/tests/test_filetools.py kiss/tests/test_geoforge_api_runtime.py kiss/tests/test_portability.py
```

---

## 3. What Desktop Agents Should Wire Into `kiss/kiss_cli/` (4 Clear Tasks)

### Task A — Wire Live SSE Token Streaming + Keep-Alive + `usage` Capture in `kiss/kiss_cli/api.py`
Currently in Desktop's `kiss/kiss_cli/api.py`:
1. **`_assemble_openai` (around line 3897):** Collects all `delta["content"]` into a list and waits until the entire SSE stream ends before returning — causing a 30–240s UI freeze on long/reasoner turns — and drops `obj.get("usage")` (needed by `KIMem` / `Recorder`).
   - **Fix:** Port `_parse_sse_openai`, `_checkout_conn` / `_return_conn` (HTTP/HTTPS keep-alive connection pool), and the `queue.Queue` live generator yield in `run()` from `patches/web_api_py_nov25_to_dec06_streaming_and_parallel.patch`:
     - Pass `"stream_options": {"include_usage": True}` on OpenAI streaming requests (with automatic retry without `stream_options` if an endpoint returns HTTP 400).
     - Capture `usage` in the returned dict and surface `delta.reasoning_content` / `delta.reasoning` + incremental `delta.content` chunks live as SSE arrives (holding the first 96 chars and any ```` ```hc_ ```` / `<invoke` / `[[GEOF_TOOL:` suffix until `finish_reason == "stop"`).
2. **Parallel Read-Only Tool Batches (in `run()` tool loop):**
   - When `len(calls) > 1`, `approve is None`, and all tool names are pure reads (`read_ki_file`, `list_ki_files`, `search_diagnostics`, `list_skills`, `read_skill`, `list_project_files`, `read_project_file`, `search_files`), run `execute_tool` via `ThreadPoolExecutor(max_workers=min(4, len(calls)))` and shorten via `Spill` in call order.

### Task B — Wire `filetools` + `Spill` + Reliability Checks (if not already merged from `2026-11-17_web_file_tools`)
See `patches/web_api_py_full_from_ec46fe47.patch` and `../2026-11-17_web_file_tools/README.md`:
1. Add `offset`/`limit` to `read_*_file`, `pattern` to `list_*_files`, and schemas/handlers for `search_files` and `edit_project_file` in `kiss/kiss_cli/api.py`.
2. Wrap `run()` with `spill = _ft.Spill(...)` (`close()` in `finally:`) so `_tool_output/<name>` resolves inside `read_project_file` / `read_work_file` / `search_files`.
3. Add `search_files` (read-only) and `edit_project_file` (write) to `ki_tools_common/ki_tools_common/flow/policy.py`.
4. Bundle `rg` (`rg.exe` on Windows) under `tools/ripgrep/` in `GeoForgeDesktop.spec` / `GeoForgeDesktopWindows.spec`.

### Task C — Wrap Desktop Chat Turns with `DesktopAgentSession` in `kiss/kiss_cli/gui.py` & `cli.py`
In `kiss/kiss_cli/gui.py` (around line 3535 where `_forward_chat_stream(api.run(...), out)` runs):

```python
from geoforge_api_runtime import DesktopAgentSession, list_desktop_models, resolve_desktop_provider

# For any model in desktop_api_models.json (or built-in DeepSeek):
prov, model_id, extra, helper_extra, timeout_s = resolve_desktop_provider(
    api, selected_model_name, user_key=user_api_key
)
with DesktopAgentSession(
    api,
    session_dir=project / ".geoforge" / "api_sessions",
    session_id=saved_session_id,
    policy=selected_memory_policy or "statemem",   # "statemem" (default), "kimem_v_three", or "engine_default"
    extra_body=extra,
    helper_extra_body=helper_extra,
    timeout_s=timeout_s,
) as sess:
    _forward_chat_stream(
        sess.run(
            prov, run_ki, cfg, system, bare_task or task,
            model=model_id,
            setup_mode=needs_setup,
            setup_context={"run_builtin": run_builtin, "project_root": project} if needs_setup else None,
            project_mode=True,
            flow=(flow_turn.session if flow_turn is not None else None),
        ),
        out,
    )
    saved_session_id = sess.session_id
```

### Task D — Expose Model, Thinking Effort & Memory Selectors in Desktop AI Settings / Chat Header
- Call `list_desktop_models()` to populate the API model dropdown (DeepSeek, Qwen 3.8 27B/Flash/Max/Plus on Bailian, Kimi K3.1 Pro, GLM-5.3, Doubao, Hunyuan) and optional `thinking_levels` (`off`/`low`/`medium`/`high` passed as `thinking_level=` to `resolve_desktop_provider`).
- Port `delegate_scout`, `_COMPAT`, `_TOOL_PROGRESS_SINK` / `_TOOL_RESULT_SINK`, and `steer_queue` / `abort_event` from `patches/web_api_py_nov25_to_dec06_streaming_and_parallel.patch` so `DesktopAgentSession.steer()` / `.abort()` and isolated fast `scout_model` subagents work natively in Desktop GUI.
- Offer Memory choices: **`StateMem (default)`** (`statemem`), **`KIMem 0.3.2`** (`kimem_v_three`), and **`Engine default (light)`** (`engine_default`).
