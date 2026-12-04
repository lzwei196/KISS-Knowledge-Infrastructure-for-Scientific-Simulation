# Stabilisation stage 5: the agent in repair mode

Date: 2026-11-21, Asia/Shanghai. Continues the
[stage 4 report](STABILISATION-STAGE-4-FORGE-2026-11-21.md) in
`D:/GFRelease0659/source`. Nothing was committed, pushed, built as an
executable or launched as the Desktop app; no AI provider ran; no user
workspace was touched and the pending RZWQM2 job is byte-identical.

## What changes for the agent

Until now a setup agent installed software by hand: it ran downloads, build
tools and `pip` inside the workspace and then said it was done. Stages 0 to 4
made the host stop believing that claim; stage 5 removes the hand.

In **repair mode** (`agent_mode: "lock-author"` on the setup request) the
agent cannot install, build, download into the prefix, place files or edit
the KI. Its task is research and authoring: find the official versioned
release for this exact host, hash it, and write a complete installation lock.
The host then does what it has done for library locks since stage 2:

1. **validates** the candidate against the lock schema;
2. **lints** it for what an agent must not smuggle in: unpinned or `latest`
   URLs, missing sizes, build commands from `PATH` or with shell operators
   (only `$PYTHON` or a toolchain pinned under `$PREFIX/.toolchain/`), host
   paths, its own `python.interpreter`, a product without a probe, pre-filled
   product hashes or observations, missing provenance;
3. **proves** it with `lock_install.prove` from an **empty** scratch prefix
   under `.geoforge/lock-proof/<attempt>/`, downloading only the pinned
   artifacts into the workspace lock cache the real install shares;
4. **records** the proven lock at
   `.geoforge/locks/<MODEL>/<platform>-<arch>.yaml` with a host receipt
   (the same signer the KI verification gate uses) over the file's sha256;
5. **installs** from that lock through the ordinary deterministic route
   (`run_install(..., lock=…)`), whose preflight and host verdict are unchanged.

The agent gets back "proven" or the exact reasons, and may fix and resubmit.
Nothing the agent writes is trusted as proven: `lock_author.find` returns a
workspace lock only while its receipt verifies against the file's current
bytes, and a lock the agent writes itself, even with a copied receipt, is
ignored.

## Channels

- **API providers** get two tools in repair mode: `propose_lock(lock_yaml)`
  and `inspect_download(url)`. The second downloads one https URL once,
  host-side, into the lock cache and returns sha256, size, kind and the
  archive member list, so the agent can pin exact bytes without running
  anything; a lock pinning those bytes proves without a second download. The
  mutating tools `run_builtin_setup`, `write_work_file`, `replace_work_text`
  and `run_setup_command` are refused in this mode with a message that names
  `propose_lock`.
- **CLI providers** run under the least-privilege posture with write access
  only to `.geoforge/` (the candidate and research notes), without the build
  tool grants, and write the candidate to `.geoforge/candidate-lock.yaml`.
  After the turn the host reads it and runs the same five steps; no
  candidate, or a rejected one, fails the attempt honestly with the reasons
  in the log.

The system prompt in repair mode carries the rules, the lock document shape
and the submission channel (`lock_author.guidance`).

## What the host offers afterwards

`_lock_for` falls back to the workspace lock when the library has none, so
the next Setup of the same KI takes the lock route with no agent at all, and
the status read's host verdict re-hashes the product against it
(`verified-native`, or `lock-built` for a package or probe-verified lock).
The Setup page shows the workspace lock as "Proven lock available" with its
author, and `/api/setup/<model>` carries `lock.source: workspace`.

## Setup page default

When no usable lock exists for a new installation, the page now shows a
checked option: "The agent only authors an installation lock; GeoForge proves
it from an empty prefix and installs it (recommended)", and the primary
action reads **Agent authors a lock (repair mode)**. Unticking it restores the
legacy direct install explicitly. The server default without the flag is
unchanged, so every existing caller and test keeps its behaviour; the page is
where the default moved.

## Tests and evidence

New suites: `kiss/tests/test_lock_author.py` (28: the lint rules one by
one, candidate parsing limits, a proof that records a receipted workspace
lock with its provenance and proof artefacts, a failed probe and a wrong hash
rejected with the runner's reason, tampered and forged locks never trusted,
`inspect_download` caching into the shared lock cache so the proof needs no
second download, guidance text, API tool routing and the four refusals, the
CLI route proving a candidate file under least privilege and installing from
it, a missing candidate failing honestly, a bad candidate rejected with
reasons, the API route exposing the proposal capability, legacy mode
unchanged without the flag, the setup state reporting a workspace lock) and
two more Node checks in `setup_lock_first.test.cjs` (repair mode is the
default and posts `agent_mode`, unticking posts nothing, a usable lock never
sends repair mode).

| Label | Selection | Result |
| --- | --- | --- |
| `consolidated-01` | the stage 4 selection (58 files) plus `test_lock_author.py` | 1800 passed, 44 subtests, 1 failed: `test_real_child_process_tree_ends_after_its_request`, the environmental `tasklist` decoding failure under the runner's UTF-8 mode recorded since the stage 3 report; untouched by this round |
| `node-01.log` | the four Node UI suites | 45 passed |

Evidence directory: `D:/GFRelease0659/validation/stage5-repair-20261121`.

## Limits that stay explicit

1. Repair mode is opt-in on the request; the Setup page opts in by default,
   the server does not. Making the server refuse direct agent installs is the
   stage 8 decision ("anything without a lock is shown as unsupported").
2. The agent still needs to research the release; `inspect_download` hashes
   what it names, it does not find it. A CLI agent downloads with its own
   tools to compute hashes; its writes are confined to `.geoforge/`.
3. A workspace lock is private to that workspace. Promoting it to the library
   (`kiss/locks`) is a maintainer action; the forge can then build and
   re-prove it on a clean runner.
4. `one unified allowlist and policy` for the two installers (`gui._run_install`
   and `cli.cmd_init`) is still stage 7 work; both already call the one lock
   runner.
5. Nothing is committed or built.
