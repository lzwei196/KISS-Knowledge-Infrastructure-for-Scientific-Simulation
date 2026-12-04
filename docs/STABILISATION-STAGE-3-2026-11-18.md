# Stabilisation stage 3: the host decides "installed", in three statuses

Date: 2026-11-18, Asia/Shanghai. Continues the
[stage 2 round 2 report](STABILISATION-STAGE-2B-LOCKS-2026-11-17.md) in
`D:/GFRelease0659/source`. Nothing was committed, pushed, built as an
executable or launched as the Desktop app; no AI provider ran; no model,
preflight or download ran against a user workspace. The user's workspaces
under the home `kiss` directory were only read, and the pending RZWQM2 job
was not touched.

## The problem this stage removes

Until now a KI's own `preflight_check.py` was the last word. If it printed a
pass, the host wrote `ok: true`, the badge said **Installed**, and the agent
was told the software was verified. The preflight is Linux-authored prose in
Python: it checks that a path exists and has the executable bit. On this
Windows machine that produced three false greens at once, all read from the
real saved records before any code changed:

| Workspace | What the badge said | What the preflight accepted | What it really is |
| --- | --- | --- | --- |
| APEX | Installed | `.../Apex 1501 - Linux/apex1501` "is executable" | a 7.3 MB Linux ELF binary |
| CE_QUAL_W2 | Installed | `.../ki/docs/reference/W2_Manual_v45_Part1.pdf` as "CE-QUAL-W2 binary" | the PDF manual |
| AquaCrop | Installed | `C:/Python313/python3.exe` and `run_and_score.py` | the interpreter and a script; no native product |

The assessment's section 3.4 names the cure: the host owns the definition of
installed, as three separate statuses, and a preflight pass is only ever one
of them.

## What was built

`kiss/kiss_cli/install_verdict.py` is the host's verdict. It reads the saved
status, the files the preflight accepted and the lock product, and decides:

| Status | Values | Rule |
| --- | --- | --- |
| **software** | `verified-native` | the product's bytes re-hashed now match the recorded lock product, and the proven lock still pins those bytes |
| | `lock-built` | a product built here from a lock whose build is declared not byte-reproducible; accepted by PE header, closure and probe (DSSAT) |
| | `probe-only` | the preflight found a native executable for this platform, but no lock pins its bytes |
| | `interpreter-only` | the preflight only checked scripts, a Python interpreter or imports |
| | `stub` | the preflight accepted something that is not a native program here: an ELF or Mach-O on Windows, a PE on Linux, a PDF, a text file, an empty file, an archive, a Git LFS pointer, a missing path |
| | `failed` / `not-installed` | the last verification did not pass / none exists |
| **contract** | `passed` | the KI's own preflight passed from its pristine scratch copy and every accepted KI path is shipped by the KI |
| | `failed` | the preflight failed, or it created a path and then accepted it (`created_paths` in the retained evidence), or it accepted a KI path the KI does not ship |
| | `unsupported` / `untested` | stage 1 lint verdict / no preflight recorded |
| **science** | `reproduced` / `not-reproduced` | a host-signed `acceptance.json` in the workspace, bound to the current KI revision and (when lock-verified) the product bytes, says the reference case reproduced or not |
| | `untested` | no record, a forged or stale record |

A **false pass** is `software: stub`, `contract: failed` by a created or
unshipped path, or a lock product that changed since its install. A false
pass blocks: the final check fails with a `host-verdict` step, the built-in
installer adds the same step, the CLI `init` reports it, the project preflight
gate refuses it before signing any receipt, and a status read of an older
record that contains one returns `can_run: false` with the reason. Nothing is
rewritten on a status read; the record stays as it was.

What the preflight accepted is read from the KI's structured
`PREFLIGHT_REPORT=` line when it prints one (the KDT contract), and only
otherwise from its `OK` lines, with the check kind guessed from the words on
the line. The host keeps the full retained preflight output
(`.geoforge/preflight/<attempt>/output-*.txt`) and reads that rather than the
4,000-character excerpt in `status.json`.

"Installed" now means, in data, all three statuses (`verdict.installed`).
The badge says **Installed** only for `verified-native` or `lock-built`
software with a passed contract; science is shown beside it as its own word.
A passed preflight without a lock reads **Preflight passed · software
unverified** (or **· Python imports only**); it is still runnable
(`can_run: true`) because the project's exact preflight re-checks at run
time, but it is never called an installation. A false pass reads **Not
installed · false preflight pass** (or `· product changed`, `· preflight
created its own evidence`, `· KI path not shipped`), with Chinese labels in
`i18n.js`. The Setup page shows the three statuses in its verification panel;
the agent-facing machine-status block carries them too, with the sentence
that only verified-native or lock-built software is installed.

The lock runner (`lock_install.acquire`) now records the product it verified
(prefix, relative path, sha256, size, closure, verify mode) as step evidence;
the installer keeps it as `lock_product` in `status.json`, and every later
status read re-hashes the file (cached by size and mtime between polls).

`tools/host_verdict.py` prints the verdict for every workspace under a work
root, read-only. Run over this machine's real workspaces it reports
(`validation/stage3-verdict-20261118/host-verdict-real-workspaces.json`):

| Workspace | saved | software | contract | science |
| --- | --- | --- | --- | --- |
| Alpine3D | not ok | failed | failed | untested |
| APEX | ok | **stub** (Linux ELF, not a Windows program) | passed | untested |
| AquaCrop | ok | interpreter-only | passed | untested |
| CE_QUAL_W2 | ok | **stub** (PDF document, not a program) | passed | untested |
| RZWQM2 | not ok | failed | failed | untested |
| TOPMODEL | not ok | failed | failed | untested |

The legacy APEX1501 special case in `gui.py` is now covered by the general
rule; it was left in place so its specific message still appears.

## Science: the record exists, the runner does not yet

`install_verdict.record_acceptance` writes a host-signed record (the same
receipt signer the KI verification gate uses) binding model, workspace, KI
content digest, product sha256, reference case, metrics and the verdict.
`science()` accepts it only when authentic, for the current KI digest and
product; a forged, edited or stale record reads `untested`. No code path
calls `record_acceptance` yet: the KIs' manifests name a `reference_case` but
no per-KI reference outputs or tolerances exist in the library, so there is
nothing to compare against. Until the forge stage (4) or the KI authors
supply them, every workspace honestly reads `science: untested`, and nothing
can claim otherwise.

## Tests and evidence

New: `kiss/tests/test_install_verdict.py` (18: file kinds, structured report
versus OK lines, retained output, stubs of every kind, native and
interpreter-only, created and unshipped paths, failed and unsupported, lock
products re-hashed, changed, re-pinned and unproven, probe-verified builds,
acquire-step fallback, signed science records and forgeries, the project-gate
helper, the read-only CLI) and `kiss/tests/test_setup_host_verdict.py` (9:
the real fixture preflight is probe-only and never installed; a text stub and
an ELF fail the final check with the preflight's own pass still recorded; an
old saved pass over a PDF stops being runnable when read and the record is
not rewritten; the agent prompt carries the three statuses; the lock route
records the product, reads back as Installed and flips to "product changed"
after tampering; the built-in and CLI routes refuse a stub; the project gate
refuses a false pass before any receipt). Three existing tests that took the
last recorded step as the preflight now look it up by name, since the host
verdict is recorded after it.

Evidence directory: `D:/GFRelease0659/validation/stage3-verdict-20261118`.

| Label | Selection | Result |
| --- | --- | --- |
| `consolidated-02` | the stage 2 selection (53 files) plus the two new suites and `test_project_verification.py`; 56 files, source hashes unchanged during the run | 1705 passed, 44 subtests, 1 failed: `test_real_child_process_tree_ends_after_its_request`, whose `tasklist` helper cannot decode the Chinese "no tasks" message under the runner's UTF-8 mode; the same file passes 10/10 without UTF-8 mode (`handoff-no-utf8-mode.log`) and the stage changed nothing on that path |
| `consolidated-01` | the same selection, run before the last edits (agent prompt wording, three test expectations) | 1701 passed, 5 failed, all fixed before `consolidated-02` |
| `node-01.log`, `node-02.log` | the three Node UI suites, before and after the final page edit | 39 passed each |
| `host-verdict-real-workspaces.json` | read-only verdict over this machine's six real workspaces | two false passes found, as above |

The acceptance matrix vocabulary gained `lock-built` and `stub`; the
regenerated matrix counts are unchanged because the matrix reads library
records, not this machine's workspaces.

## Limits that stay explicit

1. **Science is untested everywhere.** The record and its validation exist;
   the acceptance runner that produces it needs reference outputs and
   tolerances the library does not yet ship.
2. **OK-line parsing is a heuristic** used only for KIs that print no
   `PREFLIGHT_REPORT=` line. It can miss a binary that an unusual line names
   (then the verdict is `probe-only`, never `installed`), and it classifies by
   magic bytes, so a renamed real program is still recognised.
3. **A script wrapper is accepted as a binary subject.** A `.cmd` or shell
   launcher is not a stub, because some locks legitimately produce one; it is
   `probe-only` at best, never `verified-native`, unless a lock pins it.
4. **`verified-native` needs a lock.** Every workspace installed by an agent
   before stage 2 reads `probe-only` or `interpreter-only` now, by design.
5. The status read re-hashes a lock product on each poll (cached by size and
   mtime) and re-reads the lock file; both are small.
6. Nothing is committed or built; the Setup page still has no lock-first
   affordance.
