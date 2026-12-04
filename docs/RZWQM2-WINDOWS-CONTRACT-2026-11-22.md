# RZWQM2: a declared Windows contract instead of a generic inference

Date: 2026-11-22, Asia/Shanghai. This closes the RZWQM2 platform items carried
in the [session handoff](GEOFORGE-SESSION-HANDOFF-2026-11-17.md) and the
read-only audit `D:/GFRelease0659/audit/rzwqm-platform-audit-20261116.md`.
Work was done in `D:/GFRelease0659/source` on the dirty checkout; nothing was
committed, pushed, built, downloaded or launched, no AI provider was started,
RZWQM2 was not run, and the user's pending job under
`C:/Users/Administrator/kiss/rzwqm2` was not touched (its `setup-request.json`
still hashes to `f5fa7db1877f6aa7b43e7bedcca01dc7acfd8084fce188a7d4a3ca16f7a9da55`).

In parallel, the session that started this one added the manual lock
`kiss/locks/RZWQM2/windows-x86_64.yaml` (user-supplied `RZWQMrelease.exe`,
accepted by PE header and size, product under the `rzwqm2` prefix), the first
Windows branch of `models/RZWQM2/preflight_check.py` and the RZWQM2 rows of
`test_stage8_contracts.py`, then handed the preflight over. This increment
builds on those bytes, finished the preflight, and did not edit the lock or
`test_stage8_contracts.py`; the product name `RZWQMrelease.exe` and the path
`KISSPATH_BINARIES/rzwqm2/RZWQMrelease.exe` that test asserts are unchanged.

## What changed

### 1. Acquisition: declared manual download, no fabricated Git ref

- `models/RZWQM2/kiss.windows.yaml` (new, CRLF like the rest of the KI) declares
  `acquire.strategy: manual` with the official page
  `https://www.ars.usda.gov/research/software/download/?softwareid=412&modecode=30-12-30-25`,
  the expected product `RZWQMrelease.exe` (`archive_member`, `exe`, `produces`),
  `binary_type: PE32`, `verified: manual`, `install_dir: rzwqm2`. Its notes say
  what is expected of the download (the release package offered after
  registration) and what is not known or claimed (archive name, size, hash;
  no Windows installation or scientific run observed). Its `agent_hint` tells
  a repair-mode agent to write one download request, never to rename engines,
  never to fabricate scenario files and never to claim the release contains
  the Bengbu template. On Windows `catalog.KI.manifest` now returns this file;
  on Linux and macOS it returns nothing, as before.
- `kiss/manifests/RZWQM2.yaml` (new) is the legacy shared copy of that file
  minus its two header comments, as `kiss/manifests/APEX.yaml` mirrors APEX's
  Windows recipe; `test_install_experience` requires the two to load equal.
  Its notes say that on Linux and macOS it is only the fallback older apps read
  and does not cover the KI's Linux ELF engine.
- `models/RZWQM2/docs/install.windows.md` keeps its `needs-user` attempt line
  and gains a "Declared Windows contract" section that records the same
  facts without claiming a pass (`ki_platform_lint.recorded_pass` stays None).
- `kiss/kiss_cli/manifest.py`: `Manifest.stub_for` no longer turns any
  `repo_url` into a Git build. `git_repository(url)` accepts only URLs
  `git clone` can fetch (a `.git` path, or `owner/name` on github.com,
  gitlab.com, bitbucket.org, codeberg.org, gitee.com, git.sr.ht or a `git.`
  host, with no query string); `git_ref(version)` accepts only a plausible tag,
  branch or commit and returns None for prose. A download page therefore
  yields `strategy: manual` with the page as `url` and no `repo`/`ref`; a Git
  repository with a descriptive version yields `build` with `ref: None` and a
  note saying why nothing is pinned; Python KIs still infer `pip`. On HEAD the
  RZWQM2 stub was `build`, `repo` = the USDA page, `ref` = "RZWQM2 (USDA-ARS
  release 4.2 lineage; Linux x86-64 binary main_ryzen)" (`red-evidence.json`).

### 2. Runtime: one declared runtime per platform

- `models/RZWQM2/tools/s8_execution/run_rzwqm2.py` declares
  `DECLARED_RUNTIMES = {"nt": "KISSPATH_BINARIES/rzwqm2/RZWQMrelease.exe",
  "posix": "KISSPATH_BINARIES/rzwqm2/main_ryzen_patched"}` and defaults
  `BINARY_PATH` to the current platform's entry. The previous default,
  `KISSPATH_HOME/RZWQM2/RZWQM2/linux/main_ryzen_patched`, differed from the
  path the preflight verifies.
- `models/RZWQM2/preflight_check.py` (CRLF kept) declares `WINDOWS_BINARY`
  beside `DEFAULT_BINARY` and resolves the Windows executable on Windows and
  the manifest's Linux ELF path elsewhere. The loader check is bound to the
  declared runtime: on Windows the file must start with the PE `MZ` header
  (its imports are then loader-resolved, no `ldd`); elsewhere it must start
  with the ELF magic before `ldd` runs. A Linux engine renamed to the Windows
  path, a Windows executable renamed to the Linux path or a placeholder file
  fails with a fix that names the right engine, and the launch probe is
  skipped for it. The binary's "missing" fix names the platform's engine (and
  the manual lock on Windows); `main_ryzen_patched` is not a template file on
  Windows. The new suite pins both branches with fixtures (a real Windows PE,
  `where.exe`, standing in for the engine; ELF and PE headers with a faked
  `ldd` for the Linux branch) and asserts that a missing Windows engine is
  never reported as a missing Linux engine.
- The Corn-Akron harness `run_reference.py` falls back to the same declared
  runtime per platform and says so; `SKILL.md`, `workflow/workflow.md` and
  `docs/s8_execution_skill.md` name the two runtimes and state that renaming
  one into the other is never a port. No binary is renamed, no check bypassed.

### 3. Template: a user-supplied scenario, not a release content

`SKILL.md`, `workflow/workflow.md`, `kiss.windows.yaml`, `install.windows.md`,
`preflight_check.py` (the template checks are labelled "user-supplied scenario
template (not part of the official RZWQM2 release)" and their fix says the
release does not ship it and files must not be fabricated),
`tools/s7_scenario_assembly/initialize_scenario.py` and
`tools/s10_mass_generation/mass_project_generator.py` now say that
`template_bengbu/bengbu_wheat` is a user-supplied, author-local project, not
part of the official USDA-ARS release (whose `DATA` library holds other
examples such as Corn-Akron), that downloading the release does not provide
it, and that the engine is not part of the template. The template path and the
tools' defaults are unchanged, so the pipeline still works for a user who has
that scenario. The host-written manual-lock request
(`lock_install.manual_request`) never mentioned a template; the agent hint now
forbids the claim the pending agent-authored request made.

### 4. Harness: case-insensitive filesystems

`run_reference.py` gained `_alias(src, dst)`: the upper-case alias the
case-sensitive Linux engine needs is copied only when `dst` is not already the
same file, so Windows no longer raises `SameFileError` before any run (HEAD did,
`red-evidence.json`). The case README records this and the runtime default as
closed, and keeps open that its expected values come from the Linux 4.6 engine.

## Regression tests

[`kiss/tests/test_rzwqm2_windows_contract.py`](../kiss/tests/test_rzwqm2_windows_contract.py),
46 checks, fixtures only:

| Area | Checks |
| --- | --- |
| Acquisition | RZWQM2's dag names a page and prose; the stub is `manual` with the page and no repo/ref; six inference cases (GitHub tag, GitLab `.git`, GitHub + prose version, Python, no repo, DNDC page); `git_repository` on ten URLs; `git_ref` on nine versions; the declared manifest loads with page, product, PE32, manual, no claims; the catalogue hands it out on Windows only; the record declares without a pass and lint reads `route: manual`, supported |
| Runtime | preflight, `run_rzwqm2.py` and `run_reference.py` agree on one runtime per platform (both branches via a module-level `os` proxy); PE header check on Windows and ELF header then `ldd` on Linux, a renamed engine refused in both directions before any probe; a full preflight run on Windows with a real PE (`where.exe`) passes the binary, PE, launch and template checks without `ldd`/`main_ryzen`; without the executable it fails on `RZWQMrelease.exe`, never on a Linux engine; without the template it fails with the user-supplied wording; lint keeps RZWQM2 supported on all three platforms |
| Template | seven guidance files say user-supplied / not part of the official release and none claims the release ships the template; no guidance binds the engine to the template |
| Harness | `prepare()` on this Windows filesystem produces the aliases without error and leaves the inputs byte-identical; `_alias` copies only distinct files; all edited KI files and `manifest.py` keep CRLF |

## Evidence

Directory: `D:/GFRelease0659/validation/rzwqm2-windows-contract-20261122`. Each
label is a separate isolated run of the recorded `run_checks.py` (isolated
app/authority state, loopback-only sockets, no real secret store); do not add
their counts together.

| Label | Selection | Result |
| --- | --- | --- |
| `new-01` | new suite, first draft | 29 passed, then a pytest internal error: the draft patched `os.name`, which pathlib reads (fixed: module-level proxy) |
| `new-02` | new suite | 41 passed, 3 failed: the suite's wording pattern did not match the three guidance files; the files were aligned |
| `new-03` | new suite, before the preflight hand-over | 44 passed in 45 s |
| `consolidated-01` | new suite plus 23 manifest, lint, lock, overlay, setup-gate, install-verdict, install-experience and runtime suites that consume `Manifest.stub_for` or the platform contract; bytes before the preflight hand-over | 826 passed, 2 failed in 394 s: `test_install_experience` subtests RZWQM2 (no `kiss/manifests/RZWQM2.yaml` mirror yet; added) and VIC (pre-existing: VIC's batch-6 Windows recipe differs from its ELF shared copy; not this increment's) |
| `new-04` | new suite, stage 8 contracts, platform lint, after the preflight edit | 125 passed, 4 failed: the `ldd` lines had moved more than 12 lines from an `os.name` guard, so the lint read the preflight as unsupported; a comment guard was placed beside the Linux branch |
| `new-05` | same plus `test_install_experience` | 136 passed, 2 failed: one wrong expectation in the new suite (the template was present in that fixture; split into its own check) and the pre-existing VIC subtest |
| `new-06` | new suite (46), stage 8 contracts (66), platform lint (19) | 131 passed in 89 s |
| `consolidated-02` | the consolidated-01 selection against the final bytes | 828 passed, 1 failed in 377 s: only the pre-existing VIC subtest of `test_install_experience`; no blocked network or credential access; the four monitored host files unchanged |

`red-evidence.json` loads HEAD's `manifest.py` and `run_reference.py` from
`git show` into a scratch directory and records what they did (build/ref from
the page and prose; `SameFileError` on this filesystem) next to the current
behaviour. `before.json`/`after.json` hash every dirty entry before and after;
`preservation-audit.json` lists the entries that differ, which are this
increment's files plus the parent session's concurrent lock work (DayCent,
KINEROS2, RZWQM2 locks and preflights, `test_stage8_contracts.py`).

The Windows acceptance matrix was regenerated to a scratch location only (the
parent session owns the committed `docs/acceptance-matrix.json` during its
batch); RZWQM2's row reads `route: lock`, `lock: manual`,
`manifest: kiss.windows.yaml`, `contract: declared`, `software: needs-user`,
`science: untested`, `desktop: installable` (the manual route: the user
supplies the executable, no agent).

## Limits that remain explicit

1. Nothing is installed. The declaration and the lock make the Windows route
   honest; the software column stays `needs-user` until a user-supplied
   `RZWQMrelease.exe` passes the host verdict. The archive's name, size and
   hash are unknown to the library, and the lock accepts the executable by
   structure (PE header, size), as APEX and DNDC do.
2. No scientific validation. The Corn-Akron expected values were recorded with
   the Linux 4.6 engine; running them against a Windows engine would be a
   comparison to record, not Windows acceptance, and no run was made here.
3. The template requirement is still a real requirement of the KI's s7/s10
   tools and preflight: a user without their own complete scenario (or an
   official `DATA` example placed at the template path) cannot run the
   pipeline. The change is that no text now says the release provides it.
4. The user's pending request is agent-authored and still contains the
   unsupported claims; it was left byte-identical. The declared manifest and
   agent hint govern future requests, not that one.
5. `recipe.py` (the agent-facing draft recipe) still copies `version` into its
   draft `ref` for the agent to pin; it is a draft, not an acquisition contract,
   and was not changed.
6. The preflight's Linux branch was exercised with ELF/PE header fixtures and
   a faked `ldd`; no Linux host ran it.
7. `test_install_experience`'s VIC subtest fails before and after this
   increment (VIC's Windows recipe from batch 6 is not mirrored in
   `kiss/manifests/VIC.yaml`, which holds the Linux ELF build). It is reported
   to the lock-campaign session, not changed here.
