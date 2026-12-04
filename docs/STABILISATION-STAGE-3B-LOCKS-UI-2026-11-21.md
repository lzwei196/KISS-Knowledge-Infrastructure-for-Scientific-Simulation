# Stabilisation stage 3, round 2: TopoFlow and ESMF locks, lock-first Setup

Date: 2026-11-21, Asia/Shanghai. Continues the
[stage 3 report](STABILISATION-STAGE-3-2026-11-18.md) in `D:/GFRelease0659/source`.
Nothing was committed, pushed, built as an executable or launched as the
Desktop app; no AI provider ran; no user workspace was touched and the
pending RZWQM2 job is byte-identical. Upstream artifacts were downloaded once
each into the evidence cache to prove the two locks.

## Two lock kinds the format did not have

Stage 2 locked files: an archive or an executable with a sha256, placed in a
prefix. TopoFlow and ESMF needed what it could not say.

**A package product** (`product.kind: package`). TopoFlow is a Python package
with no PyPI release; the manifest pins an official commit. The lock pins the
commit archive by sha256 (172 MB), the full Python closure (`numpy==2.4.6`,
`scipy==1.17.1`, `netCDF4==1.7.5.1.post1`, `cfunits==3.3.7`, `cftime`,
`packaging`, `certifi`) resolved by a pip dry-run report for CPython 3.11
win-amd64, and installs the package from the extracted source with
`pip install --no-deps --no-build-isolation --no-index`. The product is the
importable module: the lock's `python_probe` runs with the workspace
interpreter and must print the expected banner, and the runner records which
file the module imports from and its sha256. The host verdict re-hashes that
file on every status read and reports `software: lock-built` (pinned inputs,
bytes of the environment not pinned); a changed or vanished module is
`software-product`, not installed. A package lock may have no artifacts when
everything comes from `python.requirements`.

**A lock that provides its own interpreter** (`python.interpreter`). ESMF on
Windows is only available as the conda-forge 8.4.0 nompi pairing. The lock
pins the environment completely: micromamba as a versioned GitHub release
asset (1.5.12, sha256 `3c2642b5…`), and all 57 conda packages by URL,
sha256, md5 and size (252 MB), resolved once with a `--dry-run --json`
against conda-forge. Build step 1 writes the `@EXPLICIT` list; step 2 links
the environment offline from the pre-placed package cache under the prefix.
The product `env/Library/bin/ESMF_RegridWeightGen.exe` is byte-pinned
(24,794,039 bytes, sha256 `6ebeadf1…`), with `ESMF_PrintInfo.exe`, `esmf.mk`
and `env/python.exe` in the closure; `-V` must report 8.4.0, and a Python
probe run with the environment's own interpreter under the lock's
`probe_env` (PATH entries, `ESMFMKFILE`) must initialise an ESMPy Manager and
print `esmpy 8.4.0 netCDF4 1.6.3`.

Schema additions: `product.kind`, `product.module`, `product.python_probe`,
`product.expect_python_output`, `product.probe_env` (`$PREFIX` expands; PATH
entries are prepended), `product.verify: package`, `python.interpreter`;
`Lock.host_installable`; `describe()` now returns identity and counts for the
Setup page.

## What the proofs taught

1. **micromamba 2.x cannot create an offline environment under a normal
   Windows path.** It names package-cache entries after the full channel URL
   (`pkgs/https/conda.anaconda.org/conda-forge/win-64/<pkg>/…`, or the
   `file://` prefix path for a local channel), which exceeded 260 characters
   under the evidence directory (313 for a local channel) and failed with
   "Invalid package cache … The directory is not empty". A short root worked,
   which confirmed the diagnosis. micromamba 1.5.12 keeps `pkgs/<pkg>`; the
   longest cache path under the 62-character evidence root is 232. The lock
   pins 1.5.12 and says why.
2. **`ESMF_RegridWeightGen --help` ends without the program name**; the lock
   probes `-V` and expects `8\.4\.0`.
3. **The lock generator must not be re-run after a proof**: regenerating the
   drafts after TopoFlow had been recorded reset it to draft, and it was
   proven again on a fresh venv and prefix. The retained reports show both.

## Honesty about the ESMF lock

The host's built-in route materialises the KI with the workspace Python
before acquisition, and ESMF's preflight imports `esmpy` with that
interpreter. Binding the workspace to the lock's own `env/python.exe` is the
one-engine work of stage 7. Until then the ESMF lock is **proven by the tool
but not offered by Setup**: `Lock.host_installable` is false when
`python.interpreter` is set, `_lock_for` returns nothing, `describe()` says
so, the Setup page shows "A lock exists but cannot be used yet" with the
reason, and the acceptance matrix reads `lock: proven-tool-only`. No doomed
lock install can start.

## Setup page: the lock comes first

`/api/setup/<model>` now carries `lock` (identity, status, usability, artifact
and pin counts, and the reasons when unusable). When a usable lock exists for
a new installation, the page shows a "Proven lock available" card with the
lock's summary, the primary action reads **Install from the proven lock (no
agent)** and posts without a provider, and the agent is reachable only through
**Use the agent instead**, which sends `agent_after_lock: true`. An installed
KI, an existing-installation mode, a project case repair or an unusable lock
never show the offer. Chinese wording is included.

## Tests and evidence

New suites: `kiss/tests/test_lock_package_products.py` (19: package schema
rules, pin-only locks, probe environment and interpreter validation, the
runner verifying a package by import and recording the module file, the host
re-hashing it, prove on a package lock, a Python probe run with the lock
interpreter and probe_env, the setup route payload, `_lock_for` refusing a
lock Setup cannot run) and `kiss/tests/ui/setup_lock_first.test.cjs` (5: the
lock offered first in both languages and posted without a provider, the agent
opt-in sending `agent_after_lock`, an unusable lock explained and never
offered, no offer for an installed KI).

Evidence directory: `D:/GFRelease0659/validation/stage3b-locks-20261118`.

| Label | Selection | Result |
| --- | --- | --- |
| `consolidated-01` | the stage 3 selection (56 files) plus the new suite | 1724 passed, 44 subtests, 1 failed: `test_real_child_process_tree_ends_after_its_request`, the same environmental `tasklist` decoding failure under the runner's UTF-8 mode recorded in the stage 3 report; untouched by this round |
| `node-01.log` | the four Node UI suites | 44 passed |
| `prove/TopoFlow/run-01, run-02, run-03, run-04` | record, reproduce; record again after the generator reset, reproduce | proven and reproduced twice (run-01/run-02, then run-03/run-04); one extracted prefix and venv kept |
| `prove/ESMF/run-01 … run-04` | micromamba 2.10 failures (long paths), `--help` probe mismatch, record with 1.5.12 and `-V`, reproduce with identical product bytes | proven and reproduced |
| `pins/` | the pip dry-run report and the micromamba resolution behind the pins | kept |

The acceptance matrix now reads lock proven 8, proven-tool-only 1 (ESMF),
none 120 on Windows.

## Limits that stay explicit

1. ESMF installs only through `tools/lock_prove.py` until the host can bind
   the workspace runtime to a lock's interpreter (stage 7).
2. A package lock pins inputs, not the environment's bytes; its software
   status is `lock-built`, never `verified-native`.
3. `cfunits` is pinned and imports; its UDUNITS dependency is not exercised by
   the probe, which imports `topoflow.framework.emeli` and the numeric stack.
4. The lock route's Python pins are installed by the host's own `pip`
   step, which resolves from PyPI; the forge stage can supply wheels.
5. Nothing is committed or built. A scratch directory `D:\s3b-esmf-probe`
   (about 1 GB, created to confirm the long-path diagnosis) could not be
   removed by the session's tooling and is left for you to delete.
