# Stabilisation stage 6: the manual route is a verifiable step

Date: 2026-11-21, Asia/Shanghai. Continues the
[stage 5 report](STABILISATION-STAGE-5-REPAIR-MODE-2026-11-21.md) in
`D:/GFRelease0659/source`. Nothing was committed, pushed, built as an
executable or launched as the Desktop app; no AI provider ran; no user
workspace was touched and the pending RZWQM2 request is byte-identical.

## From "needs-user" to a step the host verifies

Licence- or registration-gated software (APEX, RZWQM2, HEC-RAS, the DSSAT
cultivar files) could not be downloaded by anyone but the user. Until now that
meant an agent writing a free-text request and, after the user acted, the
same agent deciding whether what arrived was right. The matrix recorded 33
such Windows rows as `needs-user`, a dead end.

Section 3.3 of the assessment names the cure, and this round builds it into
the lock format rather than into prose:

- **A manual artifact** (`kind: manual`) names the exact file the user must
  supply (`filename`, exact name or glob), the official page (`url`, https),
  and how the host accepts it: a pinned `sha256` and `size` when the library
  knows the bytes, or `accept` checks when it cannot: `pe` (Windows PE
  header), `min_size`, `max_size`, `contains` (text that must occur in the
  file, searched as UTF-8 and UTF-16). Once accepted, it is staged like any
  other artifact: an archive is extracted (by default for archive suffixes),
  a single file is placed under its own name.
- **A manual lock** (`status: manual`) is usable by the host like a proven
  one, but says honestly that its bytes depend on what the user supplies:
  `product.verify: probe` without a version probe accepts the product by PE
  header and closure, and the host records the supplied bytes at install.
  A lock whose manual artifacts are all hash-pinned may pin the product too.
- **The host asks, not the agent.** When the lock route reaches a manual
  artifact that is not in the workspace's `user-files` folder, or that fails
  its checks, the runner raises `ManualInputNeeded` and the installer writes
  the user request itself: title "Provide `<file>` for `<model>`", the
  official page, the exact acceptance rule, the folder, and, for a refused
  file, the precise reason ("not a Windows PE executable", "does not contain
  the expected text", "sha256 … the lock expects …"). The attempt pauses as
  `waiting_for_user`; the Setup page shows the request with its upload
  control (now worded "Give file to GeoForge and continue" on the lock
  route). After the upload the same lock route resumes, finds the file,
  verifies it, installs, and the ordinary preflight and host verdict follow.
- **The verdict says where the bytes came from.** A product that came from a
  supplied file reads `software: user-supplied` ("accepted by sha256" or
  "accepted by structure (PE header, size, embedded text …)"), is re-hashed
  on every status read, and counts as **Installed** with a passed contract.
  A changed file is `software-product`, not installed.
- **An agent may author a manual lock.** In repair mode the lint accepts a
  manual artifact as the correct answer for gated software: the candidate is
  recorded as a manual lock (schema and lint only; it is verified when the
  user supplies the file) and the lock route takes over.

## The first instance: APEX

`kiss/locks/APEX/windows-x86_64.yaml` is a manual lock for `APEX0806.exe`
from the Texas A&M AgriLife BREC distribution page, accepted as a PE
executable of at least 200 kB, with the KI's pinned Python closure. The
matrix now reads `route: lock`, `lock: manual` for APEX on Windows. Its KI
contract is still `unsupported` (it expects Wine and a placement inside the
KI tree), so APEX will read as installed software with a failing contract
until the KI is repaired: that is the honest state, and it is a KI authoring
matter, not an installation one.

## Why RZWQM2 is not the first instance

The user's pending RZWQM2 request (preserved untouched) asks for the USDA-ARS
release archive; the registration-gated page exposes no file name or layout,
and the KI's Windows contract expects a Linux binary and `ldd`. A manual lock
needs the product's path inside the supplied archive, which cannot be known
until the first archive is supplied. The machinery is ready for it: once the
archive layout is known, a manual lock with `filename: RZWQM*.zip`, a
`contains` check and the product path completes the route. HEC-RAS installers
are public on GitHub releases and belong to a normal lock, but its KI contract
also expects Wine.

## Tests and evidence

New suite `kiss/tests/test_manual_locks.py` (16): the schema rules for
manual artifacts and the manual status; a missing file asking the user with
the official page and the rules; a PDF, a file without the expected text, a
too-small file and a wrong hash each refused with their reason; an accepted
file staged, verified and recorded with how it was accepted; a supplied
archive extracted and two matching files refused; `prove --supplied`; the
`user-supplied` verdict and its failure on a changed file; the built-in
installer pausing with a `manual-file` status and continuing after the
upload to a verified install; a refused upload asking again with the reason;
the lock-route job waiting without any agent; an agent authoring a manual
lock in repair mode.

| Label | Selection | Result |
| --- | --- | --- |
| `consolidated-01` | the stage 5 selection (60 files) plus `test_manual_locks.py` | 1822 passed, 44 subtests, 1 failed: `test_real_child_process_tree_ends_after_its_request`, the environmental `tasklist` decoding failure under the runner's UTF-8 mode recorded since the stage 3 report; untouched by this round |
| `node-01.log` | the four Node UI suites | 45 passed |

Evidence directory: `D:/GFRelease0659/validation/stage6-manual-20261121`.

## Limits that stay explicit

1. APEX's acceptance is structural (PE header, size) because the library
   does not know the executable's hash; the host records the supplied bytes
   and holds them fixed afterwards. A maintainer who knows the hash can pin it.
2. RZWQM2 and HEC-RAS have no locks yet, for the reasons above; their KI
   contracts are Linux- or Wine-bound and need KI repair before any route can
   read as installed.
3. The DSSAT cultivar files are KI runtime data, not the lock's product; the
   same manual artifact mechanism can carry them once the KI declares them.
4. Nothing is committed or built; the pending RZWQM2 request is untouched.
