# Stabilisation stage 2, round 2: seven proven Windows locks and pinned Python

Date: 2026-11-17, Asia/Shanghai. Continues the
[stage 2 report](STABILISATION-STAGE-2-2026-11-17.md) in `D:/GFRelease0659/source`.
Nothing was committed, pushed, built as an executable or launched as the
Desktop app; no AI provider ran; the user's workspaces and pending RZWQM2
job were not touched. Upstream artifacts were downloaded once each into the
evidence cache to prove the locks.

## Locks now proven on this machine

Every lock under `kiss/locks/<MODEL>/windows-x86_64.yaml` was run by
`tools/lock_prove.py` into an empty prefix, recorded, and then reproduced on a
fresh prefix without recording. All seven now carry pinned Python
requirements resolved by a pip dry-run report on CPython 3.11 win-amd64 (the
full closure of each manifest's `python_deps`).

| Model | How it is obtained | Product check | Reproduced |
| --- | --- | --- | --- |
| HYPE | SourceForge release zip | bytes | yes |
| SWAP | GitHub release `.exe` placed as `swap.exe` | bytes | yes |
| MODFLOW6 | GitHub release zip, closure `libmf6.dll`, `--version` = 6.6.3 | bytes | yes |
| Alpine3D | official WSL/SLF NSIS package unpacked by 7-Zip 26.03 (bootstrapped from the pinned `7zr.exe`), never executed; six runtime DLLs in the closure; `--help` banner | bytes | yes |
| CE_QUAL_W2 | pinned repository commit archive for documentation plus the two ERDC executables as Git LFS media objects | bytes | yes |
| MARRMoT | GNU Octave 11.3.0 portable archive (481 MB) unpacked by `7zr.exe`, plus the v2.1.2 source commit; `octave-cli --version` banner | bytes | yes |
| DSSAT | v4.8.5.41 source commit built with the pinned WinLibs GCC/gfortran 16.2.0 (unpacked by `7zr.exe`) and the `cmake` 4.4.5 and `ninja` 1.13.2 wheels installed into the workspace interpreter | PE header, closure and usage banner (`verify: probe`) | yes, by probe; bytes differ by design, see below |

TopoFlow (a Python package installed from a git commit) and ESMF (a
conda-forge environment) are deliberately not locked yet: the lock format
pins files, and those two need a package-kind product (import probe) and an
explicit conda environment lock respectively. Both are listed as follow-ups.

## What the proofs taught, and what changed because of it

1. **GitHub commit archives contain Git LFS pointers, not binaries.** The
   first CE_QUAL_W2 proof recorded a 132-byte pointer as the "executable".
   The runner now refuses any product or closure member that is an LFS
   pointer, and any `.exe`/`.dll` without an `MZ` header. The lock pins the
   LFS objects by the `oid sha256` and size the pointers declare.
2. **Unversioned URLs are not lockable.** `7-zip.org/a/7zr.exe` served
   different bytes than the hash in the recipe prose. The locks pin the
   versioned GitHub release assets of 7-Zip 26.03 instead.
3. **pip rejects a renamed wheel.** Cached wheels are presented under their
   original filename before `pip install --no-deps --no-index`.
4. **Toolchain `PATH` is recomputed per build step**, since a kept `.7z`
   toolchain exists only after the first step unpacks it; compilers are also
   passed to cmake by full path.
5. **Zip directory entries without a trailing slash** (SourceForge, MODFLOW)
   are honoured by their attribute bits.
6. **Probe banners differ from documentation**: Octave prints
   `GNU Octave (x86_64-w64-mingw32) version 11.3.0`; HYPE prints nothing to
   stdout; DSSAT prints its usage screen and `STOP 99` when run without
   inputs. Locks record the real banner and match on it.
7. **Locks never carry this machine's paths**: recorded probe output is
   redacted to `$PREFIX`; all seven lock files were checked.
8. **A gfortran build is not byte-reproducible across prefixes.** Four
   DSSAT build pairs produced identical sizes but different bytes. The PE
   timestamp was removed with `--no-insert-timestamp`; the remaining 5,295
   differing bytes were the absolute source paths that gfortran embeds in
   its runtime location strings. A direct test showed gfortran 16.2 ignores
   `-ffile-prefix-map` for those strings (a relative source path embeds
   nothing), and CMake always passes absolute paths. The lock format gained
   an explicit, validated way to say so: `build.reproducible: false` with a
   `reason`, and `product.verify: probe`, allowed only for build locks and
   only with a version probe and expected output. Such a lock still pins
   every input; it accepts the product by PE header, closure and probe, and
   the proof tool records the observed hash as an audit example rather than
   a requirement. A byte-pinned DSSAT needs a prebuilt artifact from the
   forge stage, which is exactly what stage 4 is for.

Schema additions this round: artifact `into` (extract below a prefix
subdirectory), `place` (copy inside the prefix after staging), optional
artifact sizes in drafts, `$PREFIX`, `$PREFIX_POSIX` and `$PYTHON`
substitution in build steps, `build.reproducible`/`build.reason`, and
`product.verify`. The acceptance matrix shows `route: lock` and a `lock`
column; Windows now reads lock proven 7, none 122.

## Tests and evidence

Lock suites grew to 68 checks (`test_ki_lock.py` 27, `test_lock_install.py`
25 covering into/place, tokens, LFS and PE guards, wheel naming, per-step
toolchain `PATH`, probe-verified builds; `test_lock_runner_integration.py` 3;
`test_setup_lock_first.py` 5). Evidence directory:
`D:/GFRelease0659/validation/stage2-locks-20261117`.

| Label | Selection | Result |
| --- | --- | --- |
| `consolidated-03` | 53 files: the stage 0/1 selection, the lock suites and every recipe-runner suite (the environment-bound `test_stop_sync_work.py` excluded, see the stage 2 report) | 1636 passed, 44 subtests |
| `locks-03` | lock, gate, host-handoff and setup-job suites on the final lock code | 105 passed |
| `prove/<MODEL>/run-NN.json` | every proof attempt, including the failed ones that led to the changes above | seven locks proven and reproduced |
| `python-pins/<MODEL>.json` | the pip dry-run reports behind the pinned requirements | 7 models |

The artifact cache holds every verified upstream file (about 1 GB; the
Octave archive is 481 MB). Extracted proof prefixes were trimmed to one per
model after reproduction; the reports and logs of every run are kept.

## Limits that stay explicit

1. Probe-verified build locks (DSSAT) pin inputs, not product bytes. They
   are honest about it, and the matrix will distinguish them once the forge
   stage supplies prebuilt artifacts.
2. TopoFlow and ESMF have no locks; the reasons and the needed lock kinds
   are stated above.
3. Python pins are the closure resolved today for CPython 3.11 win-amd64.
   A workspace created with another interpreter version may resolve
   differently; the forge stage should pin per interpreter.
4. A proof verifies acquisition and the product in a scratch prefix. It is
   not a Desktop end-to-end installation and not scientific acceptance; the
   KI contract and the host's preflight still decide those, and the matrix's
   `software`/`science` columns were not changed by these proofs.
5. The Setup page still has no lock-first affordance or `agent_after_lock`
   button; the server behaviour is implemented and tested.
