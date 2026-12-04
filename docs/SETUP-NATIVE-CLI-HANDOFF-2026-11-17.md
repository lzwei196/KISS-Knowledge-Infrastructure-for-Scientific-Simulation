# Native CLI setup handoff: the host ends a CLI that keeps working after its request

Date: 2026-11-17, Asia/Shanghai. This closes the first open item of the
[session handoff](GEOFORGE-SESSION-HANDOFF-2026-11-17.md): a native CLI
provider that writes a valid `setup-request.json` and keeps running was only
recognised after its turn exited. Work was done in `D:/GFRelease0659/source`
on the dirty checkout; nothing was committed, pushed, built or launched, and
the user's pending RZWQM2 job and request were not read for execution or used
as a test input.

## What changed

The API route already stops its own turn after `request_user_action`. A CLI
agent writes the request file with a shell tool and may then keep retrying the
blocker it just reported. The shared host now owns that pause:

- `_with_heartbeats` in `kiss/kiss_cli/gui.py` accepts a `watch` callable that
  runs about once a second and after each piece, whether or not the provider
  prints anything. Heartbeats keep their 12-second cadence; callers without a
  watch behave exactly as before.
- `_consume_setup_stream` takes `pause_on_request` and returns whether the host
  interrupted the provider. The stream is still drained to its end, so setup
  ownership is released only once the provider process has really gone.
- `_setup_request_interrupter` is polled on the CLI routes (fresh and resumed).
  Once `api._has_waiting_setup_request` is true for the setup root, it writes
  one explanatory log line, terminates the CLI tree with the same
  `execution.terminate_tree` Stop uses and ends the attempt's detached
  processes with `processes.terminate_attempt`. If the tree is still alive ten
  seconds later it is terminated once more. Stop keeps precedence: a stopped
  handle or durable stop marker leaves termination and the cancelled state to
  the cancellation path, and the interrupter never fires.
- After an interruption the host performs no further provider work: a resumed
  CLI that is interrupted is not replaced by a fresh process, held log pieces
  are flushed, and the CLI's own session id is remembered even though the
  process exited non-zero, so the user's answer continues that conversation.
  The existing post-provider waiting check then pauses the job before KI
  repair, installation placement, probes or final preflight, with the
  installation-folder, selected-KI, managed-KI and setup-intent checks intact.

Nothing here grants readiness, clears or edits the request, or touches KI
bytes. The API route is unchanged. Malformed, answered (`ready`), historical
or absent requests do not interrupt a running CLI; such a run still ends in the
host's normal final verification.

## Regression tests

[`kiss/tests/test_setup_cli_request_handoff.py`](../kiss/tests/test_setup_cli_request_handoff.py)
uses the existing `ready`/`case` fixtures and isolated fixture providers:

| Check | Fixture | Proves |
| --- | --- | --- |
| Running CLI is stopped once its request is valid (silent and chatty CLI × full and installation-only setup) | In-process generator with a fake process handle that loops until terminated | `waiting_for_user`, termination well under 8 s after the request, no post-provider host work, `terminate_attempt` called for the attempt, request still waiting, `can_run` false, KI bytes unchanged, session id remembered, log line present |
| Malformed, answered or absent request leaves the CLI alone | Same generator exiting after 2.5 s | No termination, no attempt kill, final preflight still runs, job `failed` |
| Stop during a running CLI request | Stop issued before the request is written | `cancelled`, process ended by the Stop path, no interrupter message |
| Interrupted resumed CLI never restarts a fresh CLI | Answered request plus stored session | One provider call, `waiting_for_user`, stored session retained |
| Real child process tree ends after its request | `python -I` child that spawns a sleeping grandchild, writes the request and prints forever | Job waiting, root process exited within the bound, grandchild gone (checked with `tasklist`/`kill -0`) |

Red run on the unmodified source: 6 failed, 4 passed in 138 s; the failures
were the running CLI never being ended. Green run after the change: 10 passed
in 11 s.

## Evidence

Directory: `D:/GFRelease0659/validation/native-cli-handoff-20261117`. Each
label is a separate isolated run of the recorded `run_checks.py` (isolated
app/authority state, no external sockets, no real secret store); do not add
their counts together.

| Label | Selection | Result |
| --- | --- | --- |
| `red-01` | new suite, source before the change | 6 failed, 4 passed |
| `green-02` | new suite | 10 passed |
| `host-01` | `test_setup_host_handoff.py`, `test_gui_setup_jobs.py` | 41 passed |
| `consolidated-01` | the 23 files of the previous consolidated selection plus the new suite | 679 passed in 91 s |
| `consolidated-02` | same selection against the final bytes of `gui.py` | 679 passed in 89 s |
| `release-gate-node-02.log` | `node --test` on `setup_download_handoff.test.cjs` and `setup_connections.test.cjs` | 27 passed |

`before.json` records SHA-256 of all 108 dirty entries before this session;
`preservation-audit.json` compares them afterwards. `increment.patch` is the
content diff of this increment alone, reconstructed from the recorded
pre-increment `gui.py` (SHA-256
`d951213f9d7dcfe198474e0f0d067fac0247747f3e0bf9cc5bf9093611d37f84`, verified)
to the final file
(`eadf74c7319fae44fd593ef7e4245b323a125a81a8651fa2589016cc5c7757e2`).
`gui.py`, `setup.py` and `web/setup.html` use CRLF line endings in this
checkout; an intermediate edit in this session converted `gui.py` to LF, which
was detected by the hash check and reversed before `consolidated-02`. The
patch therefore shows only intended lines.

## Limits that remain explicit

1. The providers in these tests are fixtures. No real Claude Code, Codex or
   Kimi CLI was started; whether each real CLI persists its session
   incrementally so that `resume` works after a host termination is not
   verified. The existing fallback (an unproductive resume starts over) still
   applies if it does not.
2. The pause is bounded by process termination, not by a wall-clock abort.
   On Windows the attempt's job object ends detached descendants; on POSIX the
   process groups are signalled. A tree that could not be terminated would
   keep the stream, and setup ownership, open, as Stop does today.
3. Detection polls the request file about once a second during CLI setup
   runs; a request is acted on only when `api._has_waiting_setup_request`
   accepts it. A CLI that keeps working without writing a valid request is
   still not interrupted; no universal no-progress protection is claimed.
4. The API route, the Windows preview executable, RZWQM2's Windows
   acquisition/runtime contract, release acceptance and model-level
   installation or scientific validation are unchanged by this increment.
