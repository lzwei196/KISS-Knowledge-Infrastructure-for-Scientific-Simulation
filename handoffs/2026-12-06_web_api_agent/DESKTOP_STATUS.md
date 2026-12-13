# Desktop wiring status of the web API-agent handoff (2026-12-07)

What the Windows Desktop tree (branch `codex/windows-setup-update-20261017`, merge 7da66d2c of
`origin/web-api-agent-20261206`) now does for each task in README.md, and where it differs.

## Task A: streaming, keep-alive, usage (`kiss/kiss_cli/api.py`)

* Provider replies stream live. The provider call runs in a worker thread and hands each piece to
  the chat as it arrives. Desktop's own safeguards stay: Stop (TurnHandle), the stream time limit,
  and no retry after a timeout.
* Text shown in the chat passes a small gate (`_LiveText`). It holds the first 300 characters,
  and closes for the rest of the reply if a tool call or tool markup (`[[geof_tool:`, `<invoke`,
  a ```` ```hc_ ```` fence) appears. Narration before a tool call is therefore not shown twice.
  Reasoning text is not shown.
* Keep-alive: up to 4 idle connections per host, reused only after a reply was read to its end.
  A stale reused connection is retried once on a fresh one; a timeout is never retried.
  Connections through a proxy use the old urllib path.
* OpenAI-wire streams ask for `usage` (`stream_options.include_usage`); an endpoint that refuses
  it with HTTP 400 is asked once more without it.
* Read-only tools called together in one model reply run in parallel (at most 4), and their
  results are returned in call order.

## Task B: file tools and Spill (`kiss_cli/filetools.py`, `api.py`, `flow/policy.py`)

* `search_files`, `edit_project_file`, paging (`start_line`/`line_count`) and name filters
  (`pattern`) are wired. The flow policy offers `search_files` in every state and
  `edit_project_file` while executing.
* Windows ports:
  * a process is checked as alive with OpenProcess rather than `os.kill`, which would end it on
    Windows;
  * ripgrep paths are normalised;
  * Spill's private folder must be inside the real profile, found with
    SHGetKnownFolderPath rather than HOME, and must not be a reparse point;
  * when TEMP is not private, Spill uses the profile's LocalAppData Temp folder.
* Search never shows the user-only request cards (`setup-request*.json`,
  `manual-download-details.json`) or the memory folders.
* ripgrep is pinned in `kiss/installer/ripgrep-windows.json`: the official 15.2.0 release zip,
  with the SHA-256 of the zip and of each shipped file. `GeoForgeDesktopWindows.spec` fetches it
  at build time, or takes `GEOFORGE_RIPGREP_ZIP` for an offline build, and stops on any other
  bytes. `rg.exe` and its licence files (MIT or Unlicense) ship in `_internal/tools/ripgrep`,
  where `filetools.ripgrep()` looks in a frozen app.

## Task C: memory sessions (`kiss_cli/agent_memory.py`, `gui.py`)

* Both API chat paths in gui.py (`_chat_auto`, `_chat_with_models`) go through
  `agent_memory.run`. Desktop's `cli.py` has no API chat turn, so nothing changed there.
* Per-turn hooks replace module patching. Desktop serves turns on several threads at once, so
  `DesktopAgentSession` must not patch `api._post` / `_openai_turn` / `execute_tool` on the
  module. When `api.TURN_HOOKS` is true it passes its wrappers with this turn's own `api.run`
  call (`turn_hooks=`). The web engine, one process per turn, still patches as before.
* The session lives in `<project>/memory/api`, beside Desktop's chat transcript. That folder
  is conversation history, which read-only inspection turns may grow while project documents,
  `.geoforge` included, stay unchanged. API tools cannot write there (only `inputs`, `runs`,
  `outputs`, `artifacts` and `references` are writable), and project listing and search skip
  `memory` folders.
* Execution turns keep their safety labels. In those turns Desktop labels earlier chat as
  history (`execution_context.historical_messages`: earlier claims are not current evidence,
  and past approvals do not authorize a different plan). The memory session gives its own
  replayed turns the same label for that turn only. Tool calls and results stay as they were,
  and the saved record stays unlabelled.
* Desktop's `api.run` sets `flow.provider_succeeded`. A flow object without it now falls back to
  judging the reply, instead of failing after the turn.
* Catch-up: turns the session did not run (a CLI agent's turn, a failed turn, or the chat before
  memory was on) are added from the chat log. On the first turn, StateMem's ledger starts from
  there, without one model call per old turn.
* Anthropic-wire providers and the `engine_default` choice keep the engine's own text history.
* `memory_methods.py` no longer imports jinja2 at import time; only the OpenHands/ACON baselines
  need it.

## Task D: model and memory choices

* `api.py` reads `geoforge_api_runtime/desktop_api_models.json` at import. A model on an endpoint
  Desktop already knows joins that provider; the others form one provider per service:

  | Provider | Key |
  |---|---|
  | bailian | `DASHSCOPE_API_KEY` |
  | volcengine | `ARK_API_KEY` |
  | hunyuan | `HUNYUAN_API_KEY` |
  | moonshot | `MOONSHOT_API_KEY` |
  | zhipu | `ZHIPUAI_API_KEY` |

  Settings accepts all five keys. A catalog entry's `extra_body`, `helper_extra_body` and
  `timeout_s` reach the memory session.
* Settings has an "API Agent memory" menu: StateMem (default), KIMem 0.3.2 or Engine default.
  The choice is saved as `api_memory_policy`.

## Turn speed (2026-12-13)

Before the first model call, every API chat turn builds the catalogue status of all 129 KIs, and
that was almost all of Desktop's turn preparation. Two of its steps were slow:

* **YAML.** KI metadata, lock files and platform files were parsed with PyYAML's pure-Python
  loader. `catalog.py`, `ki_lock.py` and `ki_platform_lint.py` now use libyaml's C safe loader
  where PyYAML has it, and the pure-Python one otherwise. Both loaders gave identical documents for
  all 1,446 YAML files in `models/` and `kiss/` (the same 3 files fail to parse in both); the C
  loader read them in 3.1 s against 23.7 s. The frozen app ships it (`yaml/_yaml.cp311-win_amd64.pyd`).
* **Integrity hash.** The status re-hashed every KI tree (about 12,000 files) on every turn.
  `ki_guard.require_intact_for_status` reuses a KI's last verified hash while its baseline and
  its file listing (names, kinds, sizes, modification times, link targets) are unchanged, and
  re-hashes otherwise. It remembers a listing only when the listings before and after the hash
  agree, and never remembers a failed check. Only `gui.py`'s software status uses it. Runs,
  setup and adoption still call `require_intact`, which always hashes, so an edit that keeps
  every size and time shows only when the KI is next used. The user chose this trade-off.

Time from a chat message to the first model request:

| | Before | After |
|---|---|---|
| From source, turn 1 | 23.2 s | 8.3 s, then 1.24 s with the status warm-up |
| From source, later turns | 7.4 s | 1.05 s |
| Frozen build, turn 1 | 9.5 s (build 50) | 4.9 to 6.0 s (build 51), then 0.92 to 1.31 s (build 54) |
| Frozen build, later turns | 4.4 s (build 50) | 0.80 to 0.86 s (builds 51 to 54) |

The from-source numbers are cProfile runs (`validation/ship-locks-20261128/profile-turn-01` to
`-06`); the frozen numbers come from the fixture smoke test's request log. A test suite was
running alongside the earlier runs, so the absolute times are higher than on an idle machine.

### Turn 1 warm-up (2026-12-13)

Turn 1 stayed slow because it was the first status read of every KI: from source, 5.7 s of
its 8.1 s was the first integrity hash of the 129 KIs, and most of the rest the first read of
their catalog, manifest and lock YAML. All of it is kept across requests afterwards.
`gui._warm_status_reads` now makes that same read-only status read for every KI in a
background thread, started by `serve` once the catalogue is enrolled (a request-less
`Handler`, as the tests build one; a KI whose read fails is skipped). From source the warm-up
takes about 6 s. A turn sent while it still runs waits only for the KIs not yet read: 2.7 s
when sent 3.9 s after the warm-up started (`profile-turn-05`), 1.24 s once it had finished
(`profile-turn-06`, turn 2: 1.07 s).

## Search delay (fixed 2026-12-13)

In build 51 the agent's first `search_files` call took about 41 s in every frozen run, while
the same search from source took 0.3 s. The code was not the cause. The test machine runs 360
Total Security beside Defender, and 360 holds the first start of any executable at a new path
for about 40 s, then remembers it. Even a copied, signed `where.exe` took 40 s on its first
start and 0.007 s on the next; other program starts are not queued behind a held one. Each
fresh bundle copy therefore met the hold on its first search: `rg.exe` waited, the search ran
into its 20 s limit, and the cut-short answer came back after about 41 s.

`filetools.warm_ripgrep` now starts the bundled ripgrep once (`rg --version`) in a background
thread as the first step of `gui.serve`, so the hold falls inside start-up, not the first chat
turn. The search, and the warm-up, now also start ripgrep with `CREATE_NO_WINDOW`, so the
windowed app no longer risks a console window flashing on each search.

Builds 52 and 53 started the warm-up only after the catalogue enrollment, just before the
server answered. That was too late: in build 53 both smoke runs searched within about 10 to
25 s of it and waited 40 s again. Build 52's one passing run had a slow provider check before
turn 1 (the other run timed out on it), which gave the warm-up the time it needed. Build 54
starts it before the enrollment (35 to 60 s on a fresh profile).

| Frozen smoke test | Build 51 | Build 53 | Build 54 |
|---|---|---|---|
| `search_files` (step log) | 40.6 to 41.3 s | 40.4 to 40.6 s | 0.32 to 0.36 s |
| Turn 1, time to first model request | 4.9 to 6.0 s | 0.92 to 1.08 s | 0.92 to 1.31 s |
| Later turns, time to first model request | 0.82 to 0.86 s | 0.81 to 0.87 s | 0.80 to 0.86 s |

Builds 53 and 54 each ran the smoke test twice: turn 1 sent at once, and after a 15 s pause.

The same hold applies on that machine to any newly installed engine or environment executable
on its first run.

## Packaging

* `GeoForgeDesktopWindows.spec` ships `geoforge_api_runtime` as source (its modules import each
  other by bare name), together with the model catalog, the KIMem profiles and the pinned
  ripgrep.
* `GeoForgeDesktop.spec` (macOS) ships the runtime. It has no ripgrep pin yet, so there
  `search_files` needs an `rg` on PATH.

## Evidence

* Tests: `kiss/tests/test_desktop_api_agent.py` has 15 tests. Two GUI tests that check the
  engine-history contract (`test_execution_context.py`, `test_inspection_context.py`) now pin
  `engine_default`; the memory path's labelling is covered by
  `test_execution_turns_label_remembered_turns_as_history`.
* `test_ki_guard.py` has 6 new tests for the status reuse, including one showing that an edit
  that keeps size and modification time is still refused by `require_intact`.
* Two older tests were fixed:
  * `test_local_security.py` made exactly 4 threads wait for each other but starts one per API
    key. Settings now has 9 keys, so the last thread waited forever and the full suite hung.
  * The provider timeout test in `test_runtime.py` mocked only urllib, which `_post` now uses
    only behind a proxy. It now checks both paths: a timed-out generation is reported and never
    retried.
* Full suite (before the speed work): 8,817 passed, 25 failed. 22 of the failures fail the same
  way on a clean checkout of 7da66d2c (KI manifests, SWAT+ preflight, Stop and venv tests); one
  was flaky under load; the timeout test was the only regression and is fixed.
* Full suite on d2a3225e (the speed work): 8,822 passed, 27 failed, 74 skipped. The timeout
  test now passes. Three failures were new against the earlier run, all Stop and process-tree
  timing tests (`test_preflight_scratch`, `test_windows_process_tree`). Nothing in d2a3225e touches
  that code. Windows `tasklist` took about 20 s on the machine at the time. Two of the three
  fail the same way on the parent commit, and the third (a 2 s Stop limit, measured at 2.2 s)
  passed once in three runs alone.
* `test_filetools.py` has 2 new tests: the ripgrep warm-up starts `rg --version` once, without
  a window, and never raises; the search starts ripgrep without a console window.
* Frozen Desktop 52 (`frozen-52`): the ripgrep warm-up. Its smoke test now also records the
  search tool's own time and fails at 10 s or more. The first run timed out after 60 s on the
  `/api/providers` request before turn 1. That route starts each installed agent CLI with an
  8 s limit; a held program start does not delay other starts, so this was put down to the slow
  machine, not proven. The second run passed every check (search 0.35 s), but see build 53.
* `test_status_warmup.py` (2 tests): the status warm-up reads every KI on a request-less
  `Handler` and keeps going past a failed read; `serve` starts both warm-ups. The 44 test files
  that touch the status read, the chat turn or `serve` give 1,347 passed and 9 failed, all 9
  already failing in the full suite: the 2 manifest tests in `test_runtime.py`, the 6
  `test_setup_existing_placement.py` cases, and the load-flaky `SessionProjectTests` workspace
  test.
* Frozen Desktop 53 (`frozen-53`): the status warm-up. Turn 1 fell to 0.92 to 1.08 s, but both
  smoke runs failed the search check (40.4 and 40.6 s): the ripgrep warm-up still started too
  late. The smoke script gained `SMOKE_PAUSE_S` (seconds before turn 1) and `SMOKE_TAG`.
* Frozen Desktop 54 (`frozen-54`): the ripgrep warm-up moved to the start of `serve`. Both
  smoke runs (turn 1 at once, and after 15 s) pass every check: search 0.32 and 0.36 s, turn 1
  1.31 and 0.92 s.
* Frozen Desktop 49 and 50 (`validation/ship-locks-20261128/frozen-49`, `frozen-50`,
  `build-result.json`): the runtime, catalog and 463 KIMem profiles are shipped, and the
  bundled `rg.exe` reports 15.2.0. Build 50 adds the memory-location, labelling and flow-object
  fixes found by the full suite after build 49. Build 51 (`frozen-51`) adds the turn-speed work
  and ships libyaml; its smoke test (three turns) passes every check.
* Fixture smoke test through the frozen app (`frozen-50/smoke_api_agent.py`, `smoke-result.json`). No live
  provider was used. A copy of the bundle has one local fixture model added to its catalog. The
  test showed:
  * the catalog providers are listed;
  * StateMem is the default;
  * `search_files` is served by the bundled ripgrep;
  * the answer streams live;
  * turn 2 is sent with turn 1's tool calls and StateMem's ledger;
  * the memory session is saved.

## Open

* Start-up of a fresh profile takes 60 to 70 s. Two causes:
  * The KI guard writes its backup copies (about 6,100 files), which Defender scans as they are
    written (4.7 ms per file for the unsigned Desktop exe, against 1.3 ms for python.exe).
  * On the test machine, 360 Total Security holds the first start of the new `GeoForge
    Desktop.exe` for about 40 s (see "Search delay" above). A user pays this once per install.
* The status warm-up adds about 6 s of background work at start-up. A first message sent
  within those seconds still waits for the KIs not yet read.
* `_sse_events` ignores `data: [DONE]` and reads until the body ends. That is fine for real
  providers, which end a chunked body after it; a server that kept the body open would run into
  the timeout.
* There is no macOS ripgrep pin yet.
