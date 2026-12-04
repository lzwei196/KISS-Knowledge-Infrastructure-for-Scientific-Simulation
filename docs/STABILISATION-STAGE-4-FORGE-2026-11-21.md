# Stabilisation stage 4: the forge builds once, the Desktop downloads bytes

Date: 2026-11-21, Asia/Shanghai. Continues the
[stage 3 round 2 report](STABILISATION-STAGE-3B-LOCKS-UI-2026-11-21.md) in
`D:/GFRelease0659/source`. Nothing was committed, pushed, published as a
release asset, built as an executable or launched as the Desktop app; no AI
provider ran; no user workspace was touched and the pending RZWQM2 job is
byte-identical. One DSSAT build ran locally from its proven lock to exercise
the forge end to end.

## What the forge is

A build lock compiles on the user's machine from pinned inputs. DSSAT showed
the limit: gfortran embeds absolute source paths, so two builds on two
prefixes differ in bytes and the lock could only be probe-verified. The
assessment's section 3.2 names the cure: build once, on a clean runner,
publish the product tree as a release asset with its hash, and let the
Desktop download and verify bytes instead of compiling.

`tools/forge.py` does exactly that, locally and in CI:

1. runs the model's proven **build** lock into an empty prefix through the
   same runner the Desktop uses (`lock_install.acquire`), so the forge can
   improvise nothing the lock does not say;
2. packages the product, its runtime closure and the lock's new
   `forge.include` paths (DSSAT: `source/repo/Data`, the tree the KI reads
   next to the executable) into a **deterministic zip**: sorted entries,
   fixed 1980-01-01 timestamps, fixed attributes, no extra fields, deflate 9,
   plus a `forge-manifest.json` naming the source lock, its sha256, every
   input artifact and toolchain hash, and the sha256 of every packaged file;
   build scratch (`.OUT`, `.LST`, the source tree, the toolchain) is left out;
3. writes `<MODEL>-<platform>-<arch>.zip`, its `.sha256`, a
   `forge-report-<MODEL>.json`, and a **draft prebuilt lock**
   `<MODEL>.<platform>-<arch>.prebuilt.yaml` whose single artifact is the
   release-asset URL for the given tag with the zip's sha256 and size, whose
   `build` is empty, and whose product is byte-pinned;
4. **self-checks** by extracting the zip into a fresh directory and verifying
   it against the prebuilt lock exactly as the host would (bytes, closure,
   probe).

The prebuilt lock stays a draft until the asset exists at that URL and
`tools/lock_prove.py --lock-file <prebuilt> --record` proves it from the
published download. Nothing is ever recorded from the forge's own output.

## The host prefers prebuilt bytes

`kiss/locks/<MODEL>/<platform>-<arch>.prebuilt.yaml` is the forge's lock.
`ki_lock.lock_path` now prefers a **proven** prebuilt lock over the build
lock (no toolchain download, no compiler, byte verification), ignores a draft
one, and lets the forge ask for the build lock explicitly
(`prebuilt=False`). `Lock.prebuilt`, `describe()["prebuilt"]` and the lock
schema's `forge.include` were added. A prebuilt lock installs through the
unchanged runner as one archive artifact; the host verdict reads it as
`verified-native`.

## The workflow

`.github/workflows/forge-windows.yml` (manual dispatch; inputs: release tag,
model list, prove-all switch):

- **plan** (ubuntu): lists the proven build locks to forge and every proven
  lock to prove, from `kiss/locks`.
- **forge** (windows-latest, one job per model): `tools/forge.py` into the
  runner's temp, `gh release upload` of the zip, its checksum and the draft
  prebuilt lock to the named release, then `tools/lock_prove.py --lock-file
  … --record` **from the published URL**: a second, independent download
  proves the asset and turns the draft into a proven lock, uploaded as a
  workflow artifact for a maintainer to review and commit. The workflow never
  commits or pushes.
- **prove-all-locks** (windows-latest, one job per lock): proves every
  committed lock on a machine that has never seen it, with a fresh venv for
  the Python pins. This is the reproducibility regression the locks lacked.

The workflow could not be run from this session (nothing is pushed); its
structure is tested, and every command it runs was run locally.

## DSSAT forged locally

Evidence: `D:/GFRelease0659/validation/stage4-forge-20261121/forge/DSSAT`.

| Item | Value |
| --- | --- |
| Build | the proven DSSAT lock, clean prefix, pinned WinLibs gfortran 16.2, cmake and ninja wheels; three build steps ok |
| Asset | `DSSAT-windows-x86_64.zip`, 12,922,007 bytes, sha256 `f339e073…`; 283 files: `build/bin/dscsm048.exe` and 282 files under `source/repo/Data` |
| Product | `build/bin/dscsm048.exe`, 15,204,996 bytes, sha256 `4d2a5ef9…` (byte-pinned in the prebuilt lock) |
| Self-check | 284 files extracted into a fresh directory; product matches the lock; usage banner matched |
| Prebuilt lock | `kiss/locks/DSSAT/windows-x86_64.prebuilt.yaml`, **draft**: its URL names release tag `forge-windows-2026-11`, which does not exist yet; the host keeps using the build lock until it is proven |

The executable's size differs from the stage 2 observation (15,195,780) for
the reason the stage 2 report gave: the absolute prefix path is embedded.
The forge pins the bytes of the one build it made; a CI run on the stable
runner path will pin its own.

## Tests and evidence

New suite `kiss/tests/test_forge.py` (7): `forge.include` validation; the
host preferring a proven prebuilt lock and ignoring a draft; two forges of
one lock giving identical asset bytes, sorted entries, fixed timestamps, the
manifest and checksum, scratch files excluded, the draft prebuilt lock's
exact shape and that it validates as proven; refusal of a non-empty prefix,
a missing include and a package lock; the forged asset installing through
the runner with no toolchain and no build; `lock_prove --lock-file`
recording a lock file; the workflow's jobs, inputs, commands, permissions
and the absence of any commit or push.

| Label | Selection | Result |
| --- | --- | --- |
| `consolidated-01` | the stage 3 round 2 selection (57 files) plus `test_forge.py` | 1731 passed, 44 subtests, 1 failed: `test_real_child_process_tree_ends_after_its_request`, the environmental `tasklist` decoding failure under the runner's UTF-8 mode recorded since the stage 3 report; untouched by this round |
| `forge/DSSAT/out-01` | asset, checksum, draft prebuilt lock, report; `DSSAT-01.log` | self-check ok |

No UI changed this round; the Node suites were not rerun.

## Limits that stay explicit

1. The DSSAT prebuilt is a draft until a maintainer runs the workflow against
   a real release tag; the asset in the evidence directory is what that run
   would publish, byte for byte, only if the runner's build matches, which
   the embedded-path problem makes unlikely. The CI run records its own.
2. The forge packages file products only. Package locks (TopoFlow) install
   from their pins, and the ESMF environment is a lock of downloads already.
3. Stage 4 does not reach the "24 Windows-recipe models": the forge consumes
   locks, not recipe prose. Coverage grows with locks (stage 8).
4. Nothing is committed, pushed or published.
