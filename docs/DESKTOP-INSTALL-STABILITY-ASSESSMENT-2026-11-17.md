# Why KI-based software installation is unstable, and how to make it stable

Date: 2026-11-17, Asia/Shanghai. Read-only assessment of GeoForge Desktop's
software provisioning, written from the recorded evidence on this machine and
the current source in `D:/GFRelease0659/source`. No code was changed for this
document. It is the design reference for the stabilisation increments that
follow; each increment still needs its own tested report.

## 1. What the evidence says

### Real outcomes on this machine

| Workspace (`C:/Users/Administrator/kiss/`) | Recorded result | What actually happened |
| --- | --- | --- |
| ce_qual_w2 | PASS | The preflight "binary" check resolved to a PDF manual (`ki/docs/reference/W2_Manual_v45_Part1.pdf`). |
| apex | PASS | Preflight gates on a Linux ELF; the agent ran it under WSL. The KI's own run script calls a `wine` binary that is not shipped. `status.json` records v0806 while 1501 was installed. |
| aquacrop | PASS | Preflight required `models/AquaCrop/run_and_score.py`, which did not exist; the agent wrote a stub to satisfy it. The log then says "PASS" followed by "The check still fails". |
| wflow | no status | Julia and Wflow.jl were installed and the Moselle example reproduced; to satisfy a Linux `bin/julia` expectation the agent created hard links and junctions; the session died with WinError 10053. |
| topmodel | FAIL | Kimi refused on Windows twice, Claude hit a weekly limit; preflight expects `source/repo/run_bmi` and a Linux tools path. |
| alpine3d | FAIL | 40-step cap; the allowlist rejected `cmake.exe`, `mingw32-make`, `ar`; `zlib.h` absent; eight throw-away search scripts re-searching the same places. |
| rzwqm2 | waiting | USDA page needs reCAPTCHA; the only local engine copies are OneDrive placeholders; preflight wants a Linux ELF and an author-local template. |
| vic | never started | "corrupted paths" in the KI workspace (calibration.yaml / config_paths.py no longer parse). |

None of the three "PASS" results is an installation a user could run.

### Batch runs and labels

| Figure | Source | Meaning |
| --- | --- | --- |
| 49 verified / 66 needs-user / 7 failed / 5 timeout of 127 | `_stress_deepseek_windows_20260827/results.jsonl` | One DeepSeek pass per model; host preflight, no native run. 30 of the needs-user were downloads, 20 were permission requests. Four timeouts were a version label used as a git branch (`Remote branch 2.3.1 not found`). |
| 91 installed / 35 needs-user / 1 failed | `docs/WINDOWS_INSTALL_STRESS_2026-09-07.json` | "Installed is startup/import verification"; 25 of the 91 are only a Python interpreter starting. Stitched from about 30 runs. |
| 88 installed / 34 needs-user | labels in `models/*/docs/install.windows.md` | Labels, not verified installations (confirmed by the RZWQM2 audit). |
| 254 passing catalogue cases | `validation/ki-handoff-contract-20261116` | Synthetic request routing; every row says `real_installation: not_tested`. |
| EPANET 13/0, SHAW 36/0 | `docs/MULTIMODEL_WINDOWS_GUI_TEST_2026-10-17.md` | The only independently checked native end-to-end results, both after KDT repairs. |

### What the manifests declare

Of 129 KIs, 85 have no Windows or generic install manifest at all and receive
`Manifest.stub_for` ("obtain the model, then make `preflight_check.py` pass").
Only 24 have a Windows recipe; of those the `verified` field says `observed`
for 8. Structured `sha256` exists in 4 Windows recipes; eleven more carry a
hash only inside `agent_hint` prose. Toolchains (WinLibs, MSYS2, Octave,
dotnet) exist only in prose. Median Windows `agent_hint` is 1,410 characters;
RAPID's is 8,245. Pip packages are mostly unpinned. No lockfile, no record of
the toolchain actually used, no cache of built binaries.

### What the code does

`_stream_agent_setup` (gui.py) prepares a workspace deterministically, then
hands acquisition, version choice, compilation, binary placement and config
writing to an LLM, with the prompt (`setup.agent_task`, about 240 lines of
accumulated remedies) as the policy surface. Success is decided by the KI's
own `preflight_check.py`, authored on Linux, plus a `--version` startup probe.
The deterministic recipe runner (`_run_install`) exists but is reachable only
as an optional tool for API providers; native CLIs never use it. Guardrails
differ per CLI (Claude: exact tool allowlist; Codex: sandbox; Gemini/Qwen:
all-or-nothing). Two command allowlists have drifted apart. The provider that
installs the software defaults to whatever CLI is first on PATH.

The KI library pull is a separate, mostly sound pipeline, but any single
package failing published KDT rejects the whole snapshot, and its
"signatures" are local HMAC receipts, not publisher signatures.

## 2. Root causes, from first principles

1. **The installation contract is prose executed by a language model on the
   user's machine.** A package manager has a declared artifact (URL, hash,
   version), a declared toolchain and a declared product. GeoForge has these
   for a handful of models; for most it has a hint and a hope. Every install
   is therefore a fresh, unreproducible build whose outcome depends on the
   model, the provider, the network, the host compiler and the day.
2. **The success criterion is the KI author's own script, so the agent
   optimises the script, not the software.** A stub entry file, a hard link
   named `julia`, a Linux ELF under WSL and a PDF all "pass". The host has
   no independent definition of "installed" beyond "preflight passed and
   something answered `--version`".
3. **Platform is not part of the contract.** KIs were authored on Linux;
   their preflight scripts encode `ldd`, ELF binaries, `bin/python`,
   `bin/julia`, `.so` files, `wine`, Linux layouts. On Windows these are not
   installation failures, they are contract errors, yet they are reported as
   the former and the agent is asked to repair them.
4. **"Installed", "KI contract satisfied" and "science reproduced" are one
   status.** The 91/88/49 numbers each mean something different, and none
   means "a user can run this model".
5. **Orchestration has too many ways to lie.** PASS followed by "still
   fails", `waiting_for_user` with `phase: preparing`, a 64 MiB disk reserve
   on builds that fill the disk, corrupted workspace paths, a 7,900-line
   `gui.py` with duplicated install flows and a dead chat path.

Adding more prose to `agent_task` cannot fix any of these. Every remedy added
since September is evidence that the approach has reached its limit.

## 3. Target architecture

**Principle: provisioning is deterministic and reproducible; the agent
authors and repairs recipes offline, it never improvises on the user's
machine; the host alone decides what "installed" means.**

### 3.1 A per-platform lock is the unit of installation

`kiss.lock.<os>.<arch>.yaml`, generated once and shipped with the KI:

- `artifacts[]`: url, sha256, size, kind (archive | installer | wheel |
  git@commit), extraction rules.
- `toolchain[]`: the exact compiler/runtime archives with hashes (WinLibs,
  MSYS2 subset, Julia, Octave, .NET), or `prebuilt: true`.
- `build.steps[]`: the exact commands, with environment, that produced the
  product; empty for prebuilt.
- `product`: relative path, sha256, `version_probe` and its expected output.
- `python.lock`: resolved `pip freeze` output when the model is Python.
- `runtime_closure[]`: DLLs or shared libraries that must sit beside the
  product.
- `acceptance`: a minimal reference run (inputs hash, command, output hash or
  tolerance) proving the product is the model, not merely an executable.
- `provenance`: who/what produced the lock, date, and the forge job id.

The deterministic runner consumes locks for every provider, including native
CLIs. When a valid lock exists, no agent runs. Agent setup becomes a fallback
that may only produce a **candidate lock**, which must then pass the same
deterministic runner from a clean workspace before it is accepted.

### 3.2 Prebuilt binaries replace on-device compilation

The repository already has Windows CI (`windows-release.yml`). A "forge"
workflow builds each model's Windows product once per release, publishes it
as a release asset with hashes, and emits the lock. The desktop downloads
and verifies; it does not compile. Compilation on the user's machine remains
possible for licence-restricted sources, but as an explicit, declared build
lock, not an improvisation.

### 3.3 Manual acquisition is a first-class, verifiable route

For licence- or registration-gated software (APEX, RZWQM2, HEC-RAS,
DSSAT cultivars): `strategy: manual` with the official page, the exact file
names the user must supply, and either their hashes or a structural check
(PE header, embedded version string). The user supplies the file; the host
verifies it; the agent is not involved and must not claim the release
contains anything the lock does not list.

### 3.4 Host-owned definition of installed, in three separate statuses

- **software**: product present, hash matches lock, version probe matches.
- **contract**: the KI's platform-specific preflight passes from the pristine
  KI copy; agent-written files are never allowed to satisfy a required path.
- **science**: the lock's acceptance run reproduces within tolerance.

The UI, the catalogue matrix and every report use these three words with
these meanings. "Installed" in prose means all three.

### 3.5 KI publication gate for platform honesty

A lint at KI publication (and in the update validator) rejects, for any
platform the KI claims to support: `ldd`, ELF-only binaries, `bin/python`,
`bin/julia`, `.so` expectations, `wine`, hard-coded Linux paths, required
files that are not shipped, and `verified` values that disagree with the
notes. A KI that supports only Linux says so, and the Windows UI says "not
available on Windows" instead of starting an agent.

### 3.6 One provisioning engine, one policy

Collapse `_run_install` (gui) and the copy in `cli.py` into a single module
with one command allowlist and one provider-independent policy. The agent
path, when used, runs through the same module in repair mode. Remove the
first-CLI-on-PATH default: the provider is an explicit, recorded choice.

### 3.7 Honest orchestration

One job record whose `state` and `phase` cannot disagree; disk headroom
estimated per lock in gigabytes, not a 64 MiB reserve; a final verdict that
is written once; no PASS line before the final check. Per-package acceptance
in the KI library update so one rejected package does not block 126 others.

## 4. Staged plan

Status (2026-11-17, later): stages 0 and 1 are implemented and tested; see [STABILISATION-STAGE-0-1-2026-11-17.md](STABILISATION-STAGE-0-1-2026-11-17.md). Stage 2's lock schema, runner and lock-first Setup are implemented, with seven proven Windows locks and pinned Python requirements; see [STABILISATION-STAGE-2-2026-11-17.md](STABILISATION-STAGE-2-2026-11-17.md) and [STABILISATION-STAGE-2B-LOCKS-2026-11-17.md](STABILISATION-STAGE-2B-LOCKS-2026-11-17.md). Stage 3 (host-owned three-status verdict, false passes refused) is implemented and tested; see [STABILISATION-STAGE-3-2026-11-18.md](STABILISATION-STAGE-3-2026-11-18.md). TopoFlow (package lock) and ESMF (conda environment lock, proven-tool-only until stage 7 rebinds the runtime) are locked and the Setup page offers a proven lock before any agent; see [STABILISATION-STAGE-3B-LOCKS-UI-2026-11-21.md](STABILISATION-STAGE-3B-LOCKS-UI-2026-11-21.md). Stage 4's forge (`tools/forge.py`, `forge-windows.yml`, prebuilt locks preferred by the host) is implemented and exercised locally on DSSAT; the CI run against a release tag is a maintainer action; see [STABILISATION-STAGE-4-FORGE-2026-11-21.md](STABILISATION-STAGE-4-FORGE-2026-11-21.md). Stage 5's repair mode (the agent authors a candidate lock; the host lints, proves from an empty prefix, records with a receipt and installs) is implemented and the Setup page defaults to it; see [STABILISATION-STAGE-5-REPAIR-MODE-2026-11-21.md](STABILISATION-STAGE-5-REPAIR-MODE-2026-11-21.md). Stage 6's manual route (manual lock artifacts the user supplies and the host verifies, with the host writing the request; APEX first) is implemented; see [STABILISATION-STAGE-6-MANUAL-ROUTE-2026-11-21.md](STABILISATION-STAGE-6-MANUAL-ROUTE-2026-11-21.md). Stage 7 part 1 (one installation engine for Setup and `kiss init`, runtime rebinding for interpreter locks, explicit provider choice) is done; see [STABILISATION-STAGE-7-ONE-INSTALLER-2026-11-21.md](STABILISATION-STAGE-7-ONE-INSTALLER-2026-11-21.md). Stage 7 part 2 (lock-aware headroom, job state/phase consistency, one lock-route verdict, per-package KI update acceptance) is done; see [STABILISATION-STAGE-7-HARDENING-2026-11-21.md](STABILISATION-STAGE-7-HARDENING-2026-11-21.md). Stage 8 (twelve more proven Windows locks, then batches 1 to 3 of the all-models campaign with twenty-two more: 63 proven + 5 manual in all after PRMS, GSFLOW, batch 5 (PorePy, GEOPHIRES, pySTEPS, pyBadlands), batch 6 (LISFLOOD, PCR_GLOBWB_2, PyAEZ, CWatM, SWAN, CRHM, SUMMA, VIC, CaMa_Flood, HexWatershed) and three one-by-one passes (ANUGA, KINEROS2, HEC_HMS, WASP; manual DNDC, RZWQM2, DayCent, VELMA) followed the deferred-list review, 68 of 129 Windows rows installable, the rest recorded in [LOCK-CAMPAIGN-DEFERRED-2026-11-21.md](LOCK-CAMPAIGN-DEFERRED-2026-11-21.md); batch 4 repaired fifteen KI contracts for native Windows and declared ten Linux-only models unsupported in `kiss/platform_support.yaml`; `tools/lock_pip_package.py` for package locks; no lock = unsupported in status reads, the Setup endpoint, the page and the matrix's `desktop` column) is done; see [STABILISATION-STAGE-8-SCALE-2026-11-21.md](STABILISATION-STAGE-8-SCALE-2026-11-21.md). Open: locks for the build-from-source models, the CLI gate, further gui.py splits, KI contract repairs. Science stays `untested` until an acceptance runner has reference outputs to compare.

Each stage is one tested increment with its own evidence directory, as in
the November 16–17 reports. Earlier stages make later ones measurable.

| Stage | Deliverable | Why first |
| --- | --- | --- |
| 0. Honest matrix | Per-model, per-platform table with the three statuses, derived from real records; reclassify the "91 installed". Machine-readable, regenerated by a script. | Without it every later claim is unmeasurable. |
| 1. Platform lint | Publication/update gate from 3.5; run it over all 129 KIs; publish the list of Windows-incompatible contracts. | Turns the largest failure class into declared "unsupported" rows instead of agent loops. |
| 2. Lock schema + runner | `kiss.lock.*` schema, loader, deterministic runner consuming it for all providers; agent disabled when a valid lock exists. Hand-write locks for the 8 `observed` Windows models and prove clean-machine installs. | The core change; small blast radius with 8 models. |
| 3. Anti-Goodhart verification | Preflight from pristine KI only; required paths must be shipped; product hash must match lock; acceptance run required for "science". | Stops false PASS results permanently. |
| 4. Forge CI | Windows build workflow producing locks and release assets for the 24 Windows-recipe models; desktop downloads prebuilt. | Removes compilation from the user's machine for most models. |
| 5. Agent in repair mode | Agent may only emit a candidate lock, validated by stage 2's runner from a clean workspace; one unified allowlist and policy. | Keeps the LLM's value (authoring recipes) without its failure mode. |
| 6. Manual route | Stage 3.3 for APEX, RZWQM2, HEC-RAS, DSSAT; the RZWQM2 Windows contract increment already proposed becomes the first instance. | Converts "needs-user" from a dead end into a verifiable step. |
| 7. Orchestration hardening | Job state consistency, headroom, single verdict, per-package KI update acceptance, gui.py split along the seams above. | Reliability of everything else. |
| 8. Scale | Forge locks for the remaining models in priority order; anything without a lock is shown as unsupported, never "installing". | Honest coverage growth. |

## 5. What not to do

- Do not add further remedies to `setup.agent_task` or `agent_hint`; move
  each existing remedy into a lock field or a lint rule, then delete it.
- Do not count a `--version` answer, an interpreter start or a passed
  preflight as "installed".
- Do not let an agent run on a platform the KI does not declare support for.
- Do not treat the handoff repairs of November 16–17 as provisioning fixes;
  they made pausing honest, not installation reliable.

## Sources

Evidence gathered read-only on 2026-11-17 from: `C:/Users/Administrator/kiss/*`
setup logs and job records; `D:/BaiduNetdiskDownload/kiss-source-v0.6.9-windows/kiss/_stress_deepseek_windows_*`;
`D:/GFRelease0659/audit/rzwqm-platform-audit-20261116.md`;
`docs/MULTIMODEL_WINDOWS_GUI_TEST_2026-10-17.md`,
`docs/WINDOWS_INSTALL_STRESS_2026-09-07.json`,
`docs/WINDOWS_SETUP_UPDATE_CHECKPOINT_2026-10-17.md`; and the source modules
`gui.py`, `api.py`, `setup.py`, `install.py`, `manifest.py`, `runnable.py`,
`providers.py`, `policy.py`, `ki_updates.py`, `ki_guard.py`,
`published_acceptance.py`, plus all `models/*/kiss*.yaml` and
`kiss/manifests/*.yaml`.
