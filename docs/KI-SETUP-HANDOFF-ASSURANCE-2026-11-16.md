# Shared KI setup handoff assurance

Date: 2026-11-16. This extends the Desktop download handoff repair with a
catalogue-wide contract check and a host-path correction.

## What is enforced centrally

Every KI uses the host's structured request and response contract. A waiting
progress claim alone cannot pause API setup. A valid pending request stops the
API batch and, after the provider returns, pauses the host before installation
placement, startup probes or final scientific preflight. This now includes both
full setup and installation-only setup. Cancellation and current project,
installation-folder and managed-KI integrity checks still take precedence.

This inspection found a real gap: installation-only finalization previously
returned completed/failed before reaching the shared pending-request check.
Fourteen focused tests reproduced the problem; the correction makes the
26-case host suite pass.

## What the checks prove

| Layer | Evidence | Limit |
| --- | --- | --- |
| Catalogue routing | All 127 model KIs, upload and files-already-placed responses: 254 passing cases | Synthetic handoffs, not 127 installations |
| Workspace isolation | Real catalogue names/aliases, saved custom folders, CSRF-protected HTTP, neighboring-KI tokens and duplicate rejection | KI admission and software status are explicitly replaced with inert fixtures |
| Host lifecycle | API/CLI return paths, full/install-only modes, cancellation, malformed/ready/historical requests and changed bindings | CLI providers are simulated and return after writing their request |
| Desktop UI | Full-script popup/connection tests; retained inputs, polling races and one continuation | Real external download/provider services are not contacted |
| Regression result | 669 Python checks and 27 Node checks passed; no external network/credential access | Local validation; remote CI has not been dispatched |

The catalogue test discovers model directories automatically, so future shipped
models enter the same routing matrix. It does not require model-specific handoff
code or changes to the scientific KI files. Its source assertions cover each
KI's SKILL.md and dag.yaml; they are not a complete scientific-tree audit.

Both release workflows now explicitly provision Node and run the handoff UI
tests before builds, in addition to their existing Python suites. The narrowly
bound legacy 0.6.58 packaging-only validation reuse is unchanged. These local
workflow edits have not been committed, pushed or executed remotely.

## Remaining acceptance work

1. Run provider-adapter acceptance for native CLI agents that keep running after
   writing a request. The host currently recognizes that request after the CLI
   turn exits; immediate interruption is not established by this increment.
2. Verify each model's platform-specific acquisition recipe and installer. A
   shared transport pass says nothing about upstream registration, licences,
   unavailable binaries, Windows/Linux differences or stale download links.
3. For each supported model/platform, record a real setup and its declared
   validation evidence. Keep unsupported/unverified rows explicit; never turn
   a successful file handoff into model readiness or scientific validity.

## Windows preview

Executable:
`D:/GFRelease0659/validation/ki-handoff-contract-20261116/frozen/dist/GeoForge Desktop 0.6.61 Windows/GeoForge Desktop.exe`.

SHA-256: `41fdce0cca44853ff8fa560ca21469ab9754d3e5a2e10801819b259ca591a707`.
The separate build passed frozen raster/NetCDF checks in both import orders and
the actual Desktop entry smoke. The desktop preview shortcut targets this
artifact; the previous shortcut and earlier bundles are retained.
The normal user profile was reopened after confirming its setup was inactive.
The same RZWQM2 job/request remains waiting, with the popup and handoff controls
visible. All 8,658 recorded chat and RZWQM2 workspace/job files retained their
pre-restart hashes. No live continuation, download or provider call was started.

Evidence directory:
`D:/GFRelease0659/validation/ki-handoff-contract-20261116`.
The machine-readable `catalogue-matrix.json` separates shared handoff results
from untested installations. The existing dirty checkout was snapshotted before
this increment; scientific KI packages and the user's setup are not test inputs
for execution.
