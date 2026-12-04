# Stabilisation stage 7, part 1: one installation engine

Date: 2026-11-21, Asia/Shanghai. Continues the
[stage 6 report](STABILISATION-STAGE-6-MANUAL-ROUTE-2026-11-21.md) in
`D:/GFRelease0659/source`. Nothing was committed, pushed, built as an
executable or launched as the Desktop app; no AI provider ran; no user
workspace was touched and the pending RZWQM2 request is byte-identical. One
ESMF installation ran locally through the new engine into a scratch
workspace, from the artifact cache proven in stage 3.

## Two installers became one

The Desktop's Setup job ran `gui._run_install`; `kiss init` ran its own copy
of the same eight steps in `cli.py`. They had already drifted (the CLI lacked
the host verdict's detail, the lock product record, the manual route's
request, the existing-distribution placement). Section 3.6 of the assessment
asks for one module with one policy.

`kiss/kiss_cli/installer.py` is that module. The engine moved out of
`gui.py` verbatim with the helpers it owns (configuration after setup, the
runtime binding and projection checks, existing-install placement, the
verification start and job cleanup); `gui.py` keeps the same names as
aliases so every caller and every test monkeypatch still works, and lost
about 560 lines. `cli.cmd_init` now resolves the workspace, the registration
and the lock as before and then calls `installer.run` with the command line's
explicit interpreter and relocation, which seed a fresh configuration but
never rewrite a saved one. Same steps, same lock runner, same manual-route
request, same host verdict, same `status.json`, in both products. The engine
returns the status it wrote, so the CLI's exit code is the status's `ok`.

One behaviour was unified rather than preserved: for a registered
existing-installation workspace, `kiss init` used to refuse to connect the
user's selected distribution ("use the GUI"); it now places it exactly as
the Desktop does. Placement copies or aliases what the user selected; it
never downloads or builds. The test that pinned the old refusal was updated.

## A lock's own interpreter binds the workspace

ESMF's lock provides a conda environment with its own `python.exe`; the KI's
preflight imports `esmpy` with the workspace interpreter. Until now the
engine materialised the KI with a venv before acquisition, so such a lock was
"proven by the tool, not offered by Setup". The engine now acquires an
interpreter lock first, binds the workspace runtime to the environment's
interpreter (and its root as `python_env`), saves the configuration, and
then runs the usual chain as it does for a read-only existing interpreter:
no venv, helpers projected rather than installed, declared Python
dependencies checked by import inside the environment, the acquisition step
recorded from the early run. The runtime identity, projection and binding
checks all see the bound interpreter. `Lock.host_installable` is therefore
true for every usable lock; the matrix's `proven-tool-only` state is empty.

### ESMF through the engine

`kiss init ESMF` ran through the engine into a scratch workspace with the 57 conda packages and micromamba taken from the stage 3 artifact cache (no download). The log shows the new order: `lock interpreter: env/python.exe; acquiring the environment before the runtime is bound`, the 57 packages placed and linked offline, `runtime bound to the lock's interpreter: …/binaries/ESMF/env/python.exe`, then `[1/8] python env ok` through `[8/8] preflight ok` and `host verdict ok`, in 91 seconds. `kiss.toml` records the environment's `python.exe` and the environment root as `python_env`. The status reads `software: verified-native` (the byte-pinned `ESMF_RegridWeightGen.exe`), `contract: passed` (the KI's own preflight imported `esmpy` with the bound interpreter and found the executable), `science: untested`, label **Installed**. ESMF is the first KI on this machine whose software and contract both hold through a lock, with no agent anywhere in the run.

## The provider is an explicit choice

`/api/setup-agent` without a provider used to pick the first CLI found on
`PATH`. It now answers 400 ("pick a provider explicitly; a proven lock
installs without one"). The default-provider setting and the Setup page's
selector remain the explicit, recorded choices.

## Tests and evidence

Changed tests: the engine's helper patch moved to `installer`; the CLI
host-verdict test reads the engine's output and status; the implicit-provider
test expects the explicit-choice refusal; the interpreter-lock tests now
expect Setup to offer such a lock; the step list after a final pass includes
`host-verdict` (a stage 3 effect in a suite outside the earlier selections);
the CLI existing-workspace test expects the unified placement.

| Label | Selection | Result |
| --- | --- | --- |
| `consolidated-01` | the stage 6 selection (61 files) plus `test_setup_status_current.py` and `test_setup_existing_placement.py` | first run 1828 passed, 3 failed: two tests still patched engine helpers through `gui` (moved to `installer`, both pass), plus `test_real_child_process_tree_ends_after_its_request`, the environmental `tasklist` decoding failure under the runner's UTF-8 mode recorded since stage 3; `consolidated-02` after the test fixes: 1830 passed, 44 subtests, only the environmental failure remains |
| `esmf-init.log`, `esmf-engine-summary.json` | `kiss init ESMF` through the engine into a scratch workspace | all 12 steps ok in 91 s; verdict verified-native / passed / untested; label Installed |

Evidence directory: `D:/GFRelease0659/validation/stage7-engine-20261121`.

## Left for the rest of stage 7

1. Job state consistency (`state` and `phase` cannot disagree), disk headroom
   per lock, a final verdict written once, no PASS line before the final check.
2. Per-package acceptance in the KI library update.
3. Further `gui.py` splits along the seams the earlier stages exposed
   (status reads, the setup job, the agent prompt).
4. Nothing is committed or built; the pending RZWQM2 request is untouched.
