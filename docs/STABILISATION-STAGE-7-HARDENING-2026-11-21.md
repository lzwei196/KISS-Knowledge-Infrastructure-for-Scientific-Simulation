# Stabilisation stage 7, part 2: orchestration hardening

Date: 2026-11-21, Asia/Shanghai. Continues
[stage 7 part 1](STABILISATION-STAGE-7-ONE-INSTALLER-2026-11-21.md) in
`D:/GFRelease0659/source`. Nothing was committed, pushed, built as an
executable or launched as the Desktop app; no AI provider ran; no user
workspace was touched and the pending RZWQM2 request is byte-identical.

Section 3.7 of the assessment lists four promises the orchestration did not
keep. This round keeps them.

## Disk headroom is estimated per lock, in gigabytes

The capacity check before a setup reserved 64 MiB plus the size of the KI
copy, whatever the software was about to need; MARRMoT's 481 MB Octave or
ESMF's 252 MB of packages could run a volume dry half way through.
`setup_capacity.lock_estimate` now asks the lock: every artifact's download
(the cache keeps it), four times that for anything extracted, 512 MiB of
scratch for a build lock, 48 MiB per pinned Python requirement. The Setup
request passes the lock it will use, the estimate lands on the workspace's
`binaries` volume, and the refusal names it: "lock MARRMoT …: 481 MiB
download cache + 1.9 GiB unpacked …". Figures round up, never down, so a
user who frees exactly the printed amount succeeds. Requests that bypass the
lock (`agent_after_lock`, a case repair, an existing installation) are sized
as before.

## A job's state and phase cannot disagree

A finished job could keep `phase: installing` next to `state: failed`, and a
late `update(phase=…)` could move it. `Job.finish` now writes the terminal
state into the phase as well, the interrupted-recovery path does the same,
and the public view of any older record normalises an in-flight phase on a
terminal job to its state. An `update` after `finish` is ignored as before,
and now provably leaves the phase alone.

## The lock route writes one verdict

The lock route ran the engine, which wrote the full status with the host
verdict, and then fell through to the agent route's final check, which reran
the preflight and rewrote the status: two verdicts for one attempt, and a
chance for them to differ. The lock branch now ends on the engine's status:
if it is `ok` and the status read agrees the KI can run, the job completes;
otherwise it fails with the engine's primary error; a waiting manual-file
request still pauses the job. The final check is not invoked on this route,
which the tests enforce.

## One rejected package no longer blocks the library update

A KI library update verified every package and refused the whole snapshot
if one was rejected: 126 good packages waited for one bad one. Section 3.7
asks for per-package acceptance. `_validate` now records rejected packages
with their reasons and lets the accepted ones activate; only a snapshot in
which nothing is acceptable is refused as a whole. The snapshot manifest and
the update status carry `rejected_packages`; the library page shows "N KI
package(s) rejected and left inactive" with the reasons. The publication
envelope's contract became `per-package-current-published-kdt-v2`: a rejected
row must carry its reason and is never bound to the catalogue, so the
rejected KI reads "Not accepted on this computer" exactly as an unverified
import would; envelopes sealed under the old all-packages contract stay
valid. A **scoped** selection keeps the strict rule: the packages a user asked
for, and what they require, are exactly the ones that must be accepted, so a
rejection there is still a refusal.

## Tests and evidence

New suite `kiss/tests/test_setup_hardening.py` (9): the lock estimate's
arithmetic and wording, the gigabyte refusal with its lock purpose, the
Setup request passing the lock to the check and not for `agent_after_lock`,
a finished job's phase equalling its state and ignoring later updates, old
records reading consistently, the lock route completing on the engine's
verdict with the final check forbidden, the lock route failing with the
engine's primary error, rejected rows riding along with at least one
acceptance required, and `_validate` keeping accepted packages when one is
rejected while refusing a snapshot with nothing acceptable. Three existing
tests moved to the new semantics: the capacity message's rounded figure, the
update-progress test (a rejected package now ends in `updated` with the
rejection listed), and the scoped-selection test keeps its strict
expectation unchanged.

| Label | Selection | Result |
| --- | --- | --- |
| `consolidated-01` | the stage 7 selection (62 files) plus the hardening suite and ten update, capacity and acceptance suites | 2113 passed, 44 subtests, 1 failed: `test_real_child_process_tree_ends_after_its_request`, the environmental `tasklist` decoding failure under the runner's UTF-8 mode recorded since stage 3; untouched by this round |

Evidence directory: `D:/GFRelease0659/validation/stage7b-hardening-20261121`.

## Limits that stay explicit

1. The estimate's factors (×4 unpacked, 512 MiB build scratch, 48 MiB per
   pin) are conservative constants, not measurements of each lock; a lock
   may later carry its own measured footprint.
2. The KI's own preflight still prints its "PASSED" lines into the log before
   the host verdict; the host never repeats them as its own, but it does not
   rewrite the KI's output either.
3. Further `gui.py` splits (status reads, the setup job, the agent prompt)
   remain; this round moved no more code.
4. Nothing is committed or built; the pending RZWQM2 request is untouched.
