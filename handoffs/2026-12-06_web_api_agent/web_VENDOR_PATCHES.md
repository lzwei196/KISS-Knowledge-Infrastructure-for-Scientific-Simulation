# Local patches to the vendored engine (kiss_cli/, GeoForge Desktop linux-version ec46fe47)

Everything else in kiss_cli/ is byte-identical to that commit (see kiss_cli.SHA256, regenerated after
each patch; the originals' hashes are in kiss_cli.SHA256.orig).

1. `kiss_cli/api.py` `execute_tool` (2026-10-21): `cfg.roles["argument_roots"]` — a list of extra folders
   KI tool arguments may point into (the server's data folders). The desktop allows only the project,
   the KI and the binaries folder. Owner asked for the agent's tool set to match what server chats need.

2. `kiss_cli/api.py` KI file tools (2026-11-05): `list_ki_files` lists ONE folder (key files first,
   sub-folders with file counts), leaves hidden / cache / backup entries out but counts them, takes a
   `pattern` to find files by name (plain words, or a glob; in the whole KI or under `subdir`; hidden
   trees searched only when the pattern names them, or once more when nothing visible matches), and a missing folder names the real folders nearby. `read_ki_file` on a missing name answers "Did you mean ...". Shaped like Gemini CLI / Qwen
   Code's list_directory + glob. Same tool names, so the flow policy (`ki_tools_common/flow/policy.py`)
   and gate.py are unchanged. Also `kimem/events.py`: a READ's target falls back to `pattern`.

3. `kiss_cli/api.py` + new `kiss_cli/filetools.py` file tools (2026-11-17). Adapted from DeepSeek Harness
   (MIT, deepseek-ai/deepseek-harness @ 39163dd3: tool-fs read-render.ts, tool-fs-search grep.ts, fs-local
   applyLiteralEdit) and Qwen Code (Apache-2.0, QwenLM/qwen-code @ 6db070d7: utils/editHelper.ts,
   tools/priorReadEnforcement.ts). `read_ki_file` / `read_project_file` / `read_work_file` answer numbered
   lines with `offset` / `limit` (at most 2000 lines, 60,000 / 120,000 bytes, long lines cut at 2000 chars)
   and say where to continue; `read_project_file` takes files up to 200 MB (was 5 MB) since it reads a
   window; binary files are refused. `list_project_files` / `list_work_files` take `pattern`
   (list_ki_files' rules) and say when the list was cut. New `search_files` (ripgrep --json, argv only,
   case ignored, hidden/cache/backup and project `memory/` left out, 200 matches, 20 s). New
   `edit_project_file` (old_string -> new_string, must match once unless replace_all; forgiving match for
   curly quotes, dashes, odd spaces and trailing spaces, indentation kept; the file must have been read or
   written earlier in the same turn and be unchanged since; same write rules as write_project_file).
   gate.py: `search_files` in WEB_TOOLS and READ_ONLY_TOOLS, `edit_project_file` in WEB_TOOLS. The desktop
   flow policy (ki_tools_common/flow/policy.py) does not list the two new tools yet, so a desktop flow
   hides them.
   2026-11-20 addition (DeepSeek Harness packages/spill/spill-policy + spill-local/store.ts): `api.run` wraps
   the turn (`_run`) with a `filetools.Spill`; a tool result over 20,000 characters (not the read/search/list
   tools, which page) is saved to `<temp>/geoforge-spill/<pid>-<random>/` (parent must be ours and 0700, else
   nothing is saved; never the project) and the model gets the first ~6,000 + last ~12,000 characters and the
   name `_tool_output/<turn tag>-<nnn>-<tool>.txt`. Only this turn's read_project_file / read_work_file /
   search_files map that name (reads of it give at most 40,000 bytes). The turn's folder is deleted when the turn
   ends; folders of turns whose process is gone are deleted by the next turn that saves. search_files is named in
   the hint only when offered. Turns with no project/work read tool are not shortened.
   run_ki_tool, run_setup_command and run_server_script keep start + end (`filetools.keep_ends`, 200,000
   characters) instead of the last 80,000 / 25,000.

4. The API harness trial checks the OpenAI-compatible completion before executing tools or
   committing a chat turn. An empty completion or an interrupted reply ends the turn with an
   error. A call with an ID and invalid JSON arguments gets a tool error so the model can correct
   it. A missing project directory reports the nearest visible parent and up to 12 child folders.

5. Streaming, keep-alive, and parallel read batches (2026-12-04): `kiss_cli/api.py` `_post`
   reuses per-host HTTP/HTTPS keep-alive connections and requests OpenAI-compatible SSE streams
   (`stream: true`, `stream_options.include_usage: true`) when `agent.py` installs `_STREAM_SINK`,
   falling back cleanly to JSON responses or endpoints without `stream_options`. Reasoning chunks
   stream immediately as `thinking`, final-answer content streams incrementally while holding back
   control/event fences until `finish_reason == "stop"`, `tool_use` events include bounded tool
   inputs via `_TOOL_EVENT_SINK`, and pure read-only multi-tool steps run concurrently (up to 4
   workers) while preserving deterministic result order.

6. Pi-inspired provider `compat`, live tool progress, `delegate_scout` subagent, and RPC steering
   (2026-12-17): `_COMPAT` / `_current_compat()` adds per-provider wire flags (`supportsUsageInStreaming`,
   `requiresReasoningContentOnAssistantMessages`, `requiresToolResultName`, `maxTokensField`);
   `_TOOL_PROGRESS_SINK` and `_TOOL_RESULT_SINK` stream incremental subprocess stdout/stderr
   (`tool_execution_update`) and tool completion (`function_call_output`); `delegate_scout` runs an
   isolated fast read-only child subagent without polluting main-session history or memory policies;
   and `_run` accepts `steer_queue`, `follow_up_queue`, and `abort_event` for persistent `--mode rpc`
   workers and Desktop GUI sessions.
