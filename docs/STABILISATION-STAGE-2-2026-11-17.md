# Stabilisation stage 2: installation locks and the deterministic runner

Date: 2026-11-17, Asia/Shanghai. Implements stage 2 of the
[stability assessment](DESKTOP-INSTALL-STABILITY-ASSESSMENT-2026-11-17.md) in
`D:/GFRelease0659/source` on the dirty checkout. Nothing was committed,
pushed, built as an executable or launched as the Desktop app; no AI provider
ran. Three upstream release artifacts were downloaded once each into an
evidence cache to prove the locks; the user's workspaces and pending RZWQM2
job were not touched.

## What a lock is

`kiss/locks/<MODEL>/<platform>-<architecture>.yaml`, read by
[`ki_lock.py`](../kiss/kiss_cli/ki_lock.py). It declares exactly what is
installed: hash-pinned artifacts (archive, file or wheel; https only; SHA-256
and size), optional pinned toolchain archives, build steps as argument lists
with no shell, the product path with its own SHA-256 and size, an optional
version probe with an expected pattern, a runtime closure, optional pinned
Python requirements, and provenance. Validation names every defect. A lock
is `draft` until a clean run has observed the product; the host installs
only from `proven` locks. Locks live beside `kiss/manifests`, not inside the
KI directories, so they never alter integrity-guarded KI bytes.

## What the runner does

[`lock_install.py`](../kiss/kiss_cli/lock_install.py) replaces manifest
acquisition when a proven lock exists: fetch each artifact through the
GitHub proxy route into a cache keyed by hash, refuse any byte or size that
differs, extract without links or path escapes, stage toolchains on `PATH`,
run build steps under the existing cancellation scope, then accept the
product only if its hash, size, closure and probe all match. The existing
recipe runner (`_run_install` in `gui.py`, and `kiss init` in `cli.py`)
takes the lock as a parameter: strategy becomes `lock`, Python pins come from
the lock when it has them, `status.json` records the lock identity, and every
other step (Python environment, helpers, materialisation, preflight,
handoff, history) is unchanged.

In the Setup entry (`_stream_agent_setup_pinned`), a proven lock for this
host replaces the provider entirely: no AI connection is required, none is
validated, and the job log says "Installing from the proven lock …; no agent
is involved". The agent path is taken only when no lock exists, for a case
repair (`setup_intent`), for an existing-installation binding, or when the
request carries `agent_after_lock: true` after a lock failure. A failed lock
install is recorded as the primary error of the attempt; nothing falls back
to an agent silently.

## Locks proven on this machine

[`tools/lock_prove.py`](../tools/lock_prove.py) runs a lock into an empty
prefix and, with `--record`, writes the observed product into a draft. A
second run into a fresh prefix must then pass without recording; that is the
reproducibility proof. Three download-strategy models whose Windows manifests
already carried structured hashes were locked:

| Model | Artifact | Product (SHA-256 prefix, bytes) | Probe | Runs |
| --- | --- | --- | --- | --- |
| HYPE | SourceForge `hype_5_35_0_exe.zip`, 4,934,618 bytes | `hype_5_35_0_exe/HYPE.exe` `b48dbcde…`, 6,271,488 | none: the executable prints no banner to stdout in a bounded run | run-02 recorded, run-03 reproduced |
| SWAP | GitHub `swap4.2.0-mingw.exe`, 3,564,502 bytes, placed as `swap.exe` | `swap.exe` `55a0de22…`, 3,564,502 | none | run-01 recorded, run-02 reproduced |
| MODFLOW6 | GitHub `mf6.6.3_win64.zip`, 120,908,913 bytes, 3,417 files | `mf6.6.3_win64/bin/mf6.exe` `bf68d0fc…`, 49,239,040; closure `libmf6.dll` | `--version` printed `mf6.exe: 6.6.3 09/29/2025` | run-02 recorded, run-03 and run-04 reproduced |

The first HYPE and MODFLOW6 runs failed on extraction: SourceForge and the
MODFLOW zip carry directory entries without a trailing slash, which the
first runner wrote as empty files. The runner now honours the directory
attribute bits; the regression test covers it. The downloaded bytes matched
their hashes on the first attempt and were reused from the cache afterwards.

The acceptance matrix now has a `lock` column and reports `route: lock` for
these three models on Windows (proven 3, none 126).

## Tests and evidence

New suites: [`test_ki_lock.py`](../kiss/tests/test_ki_lock.py) (schema,
every invalid shape, draft rules, lookup), [`test_lock_install.py`](../kiss/tests/test_lock_install.py)
(offline fixtures: fetch and cache, hash and size refusals, path escapes and
links, toolchain on `PATH`, failing builds, probes and closure, `prove`,
Stop, directory entries), [`test_lock_runner_integration.py`](../kiss/tests/test_lock_runner_integration.py)
(the recipe runner with a lock, existing mode, failure as primary error) and
[`test_setup_lock_first.py`](../kiss/tests/test_setup_lock_first.py) (no
provider needed, provider path unchanged without a lock, explicit agent
after lock, existing mode, library lookup).

Evidence directory: `D:/GFRelease0659/validation/stage2-locks-20261117`
(`prove/<MODEL>/run-NN.json` reports, `cache/` with the three verified
archives, `consolidated-02` isolated regression, `node-01.log`, before/after
hash snapshots and `preservation-audit.json`). Counts are per run, never
summed.

| Label | Selection | Result |
| --- | --- | --- |
| `consolidated-02` | the stage 0/1 selection plus the four lock suites and every suite that exercises the recipe runner (54 files) | 1650 passed, 1 skipped, 44 subtests; 4 failed in `test_stop_sync_work.py::test_private_worker_refuses_inherited_stale_identity`, where a spawned worker cannot import `ki_tools_common` because that helper is not installed into the build interpreter. The file fails identically outside the runner and touches nothing changed here; it had never been part of the recorded selection before. |
| `node-01.log` | the three Node UI suites | 39 passed |
| `prove/*/run-NN.json` | lock proofs (see the table above) | all proven locks reproduced on a fresh prefix |

## Limits that stay explicit

1. Three locks exist. The other five `observed` Windows models (Alpine3D,
   CE_QUAL_W2, DSSAT, ESMF, MARRMoT, TopoFlow) need build or installer
   locks whose toolchains are pinned only in prose today; they are the next
   locks to author, with `lock_prove.py` as the gate.
2. The three locks do not pin Python requirements; the runner falls back to
   the manifests' unpinned lists. Pinning needs a resolved freeze per
   platform, which belongs to the forge stage.
3. A proof verifies bytes, closure and a version probe in a scratch prefix.
   It is not a Desktop end-to-end installation and not scientific
   acceptance; the host's own preflight and the KI contract still decide
   those, and the matrix's `software`/`science` columns were not changed by
   the proofs.
4. Lock-first has no UI affordance yet: the Setup page still asks for a
   provider even though the server ignores it when a lock exists, and there
   is no button that sends `agent_after_lock`.
5. The proxy route for lock downloads is the GitHub network target; a proxy
   configured only for an AI provider does not apply to artifact downloads.
