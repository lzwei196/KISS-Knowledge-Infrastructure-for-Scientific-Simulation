# Stabilisation stages 0 and 1: honest acceptance matrix and platform lint

Date: 2026-11-17, Asia/Shanghai. Implements the first two stages of the
[stability assessment](DESKTOP-INSTALL-STABILITY-ASSESSMENT-2026-11-17.md)
in `D:/GFRelease0659/source` on the dirty checkout. Nothing was committed,
pushed, built or launched; no provider, download or scientific run was
started; the user's pending RZWQM2 job was not touched.

## Stage 0: the acceptance matrix

[`tools/acceptance_matrix.py`](../tools/acceptance_matrix.py) regenerates
[`docs/acceptance-matrix.json`](acceptance-matrix.json) and
[`docs/ACCEPTANCE-MATRIX.md`](ACCEPTANCE-MATRIX.md): one row per KI and
platform (129 × 3) with four separate columns that are never added together.

| Column | Values | Source |
| --- | --- | --- |
| route | recipe, manual, stub, none | the manifest the host would pick on that platform (`kiss.<os>.<arch>.yaml`, `kiss.<os>.yaml`, `kiss.yaml`, legacy `kiss/manifests`), else the inferred stub |
| contract | declared, undeclared, unsupported | `ki_platform_lint` (stage 1) |
| software | verified-native, probe-only, interpreter-only, label-only, needs-user, failed, not-installed, untested | `docs/acceptance-evidence.yaml` first, then the 2026-09-07 Windows stress snapshot, then the 2026-08-27 batch results, then the KI's own install note |
| science | reproduced, not-reproduced, untested | `docs/acceptance-evidence.yaml` only |

Windows today, from the generated matrix:

| Column | Counts |
| --- | --- |
| route | recipe 43, manual 1, stub 80, none 5 |
| contract | declared 42, undeclared 70, unsupported 17 |
| software | verified-native 4, probe-only 63, interpreter-only 24, needs-user 33, failed 1, not-installed 2, untested 2 |
| science | not-reproduced 1, untested 128 |

So the "91 installed" of September becomes 4 independently verified native
installations (EPANET, SHAW, MODFLOW6, VIC, each with a named source and its
own caveat in `acceptance-evidence.yaml`), 63 passed probes and 24 Python
interpreters starting. No KI has a reproduced scientific reference on Windows;
SHAW's is explicitly not reproduced. macOS has 42 label-only rows and no
native evidence at all; Linux has no recipes and no evidence.

`acceptance-evidence.yaml` is hand-maintained and the only way to enter
`verified-native` or `reproduced`; every entry names its source document and
date. The matrix records, per platform, how many rows carry a recorded pass
and lists any conflict between an `unsupported` contract and verified or
probed software (currently none).

## Stage 1: the platform lint and its gate

[`kiss/kiss_cli/ki_platform_lint.py`](../kiss/kiss_cli/ki_platform_lint.py)
reads a KI's `preflight_check.py` and the manifest the host would use on a
given platform, runs nothing, and classifies the KI for that platform.
Blocking rules (with the line that triggered them): `ldd` probes, POSIX
shared libraries or loader paths, hand-assembled `bin/python`-style
interpreter paths (the mapped `KISSPATH_PYTHON_ENV/bin/python` token is
fine), POSIX site-packages layouts, ELF expectations, `wine`, `/proc`, and
manifests declaring an ELF/Mach-O product or a Linux archive. Author-local
paths (`KISSPATH_HOME`, `KISSPATH_INTERNAL_NOT_SHIPPED`), POSIX shell scripts
and extensionless executables are warnings; portability stays doctor's gate.

Three things downgrade a static block to a warning, because only a real run
can then decide: a platform guard within twelve lines; a Windows alternative
in the same file (`Scripts/python`, `Lib/site-packages`, `.dll`); and a
recorded pass on that platform, meaning the KI's own `docs/install.<os>.md`
records an installed attempt or is a hand-written build record, or its
platform-specific manifest is marked `observed` or `partial`. This rule
mattered: the first draft flagged 82 Windows KIs, half of which had already
passed their preflight on Windows in the stress runs. The final lint flags
17 on Windows, every one of them already `needs-user` or not installed here,
and 10 on macOS.

Where the lint is used:

- **Setup start** (`gui.py`, `_stream_agent_setup_pinned`): an unsupported
  verdict returns HTTP 409 with the explanation and findings before any
  provider is chosen or job started. A verified installation on this machine
  (`can_run`) is never refused, and `allow_unsupported_platform: true` in the
  request overrides the gate for a deliberate KI-repair attempt. The Setup
  page already shows the server's error text, so the user sees why.
- **Status** (`_software_status`): a KI that would otherwise read "Setup
  needed", "Ready to set up" or "No install route" reads "Not available on
  Windows" (Chinese added to `i18n.js`), with `platform_support` and a
  `primary_error` naming the lines. Verified, running or integrity states are
  unchanged, and supported KIs' status dictionaries are byte-identical.
- **doctor** (`check_ki`): blocking findings for the host platform are
  recorded as INFO `platform-<os>` findings, so update validation reports
  carry them without a Linux-only KI ever rejecting a library snapshot.

## Tests and evidence

New suites: [`test_ki_platform_lint.py`](../kiss/tests/test_ki_platform_lint.py)
(21 checks: every rule, guards, Windows alternatives, recorded passes,
manifest precedence, cache invalidation, no host paths in explanations),
[`test_setup_platform_gate.py`](../kiss/tests/test_setup_platform_gate.py)
(8 checks: refusal before provider or job, override, verified exemption,
status label, lint failure tolerance, doctor severity, the Demo fixture's
own contract) and [`test_acceptance_matrix.py`](../kiss/tests/test_acceptance_matrix.py)
(2 checks on a synthetic library).

Evidence directory: `D:/GFRelease0659/validation/stage01-platform-20261117`,
each label an isolated run of the recorded `run_checks.py`; counts are per
run, never summed.

| Label | Selection | Result |
| --- | --- | --- |
| `consolidated-01` | the November 17 selection plus the four new suites and every suite touching status or doctor (43 files) | 1463 passed, 1 failed: a fixture race in `test_setup_cli_request_handoff.py` (its "ready" case wrote a waiting request and then marked it ready in two steps; the host correctly treated the intermediate waiting file as a handoff). The fixture now writes the answered request atomically; production code was not changed for this. |
| `cli-handoff-02` | the four new suites after the fixture fix | 39 passed |
| `consolidated-02` | same 43 files as `consolidated-01` | 1464 passed, 44 subtests passed, in 256 s |
| `node-01.log` | `setup_download_handoff`, `setup_connections`, `ki_scope` | 39 passed |

`before.json`/`after.json` hash every dirty entry before and after;
`preservation-audit.json` lists the changed and added paths.

## Limits that stay explicit

1. The lint is a static text reading. It cannot see which branch a script
   takes at run time; that is why guards, alternatives and recorded passes
   downgrade it, and why a verified installation bypasses the gate.
   Precision was checked against the stress evidence (no conflicts), not
   against fresh runs.
2. A "recorded pass" is a record, not a current verification: a stale note
   keeps a KI out of `unsupported` even if its contract later regressed.
   Stage 3's anti-Goodhart verification is where records get re-earned.
3. The matrix inherits the quality of its inputs. The stress snapshot is a
   September stitching of about thirty runs; the hand-maintained evidence
   file holds five Windows entries. "untested" dominates macOS and Linux
   because nothing was ever recorded there, not because anything failed.
4. The gate changes user-facing behaviour for the 17 Windows KIs it refuses;
   the override flag exists for a deliberate KI-repair attempt but no button
   sends it yet. Those KIs need contract repairs (stage 6 for the manual
   ones such as APEX, HEC-RAS and RZWQM2; KDT repairs for the `ldd`/`.so`
   ones).
5. Nothing here installs anything. Stage 2 (lock schema and deterministic
   runner) is the first stage that changes how software reaches a machine.
