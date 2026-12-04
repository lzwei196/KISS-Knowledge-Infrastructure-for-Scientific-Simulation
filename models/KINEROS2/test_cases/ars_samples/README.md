# KINEROS2 — foundation test case: "ars_samples"

Authentic foundation case: the two **official USDA-ARS sample events** distributed with KINEROS2
(Samples.zip, readme dated 3/2002, also shipped with this KI as `examples/ars_samples/`):

* **EX1** — one plane draining laterally into one channel, erosion and sediment transport on,
  200 min at 1 min, metric units (`EX1.PAR`, `EX1.PRE`).
* **WG11** — Walnut Gulch subwatershed 11 (17 elements, 10 rain gauges), storm of 4 August 1980,
  360 min at 3 min with Courant adjustment, runoff only, the readme's parameter multipliers
  (Ks 0.5, G 1.5, others 1.0) via `wg11_mult.txt` (`wg11.par`, `4Aug80.pre`).

`inputs/` are the unmodified sample files plus the ARS `readme.txt`. The runner writes the two batch
control files (`kin_wg11.fil`, `kin_ex1.fil`) from the readme's interactive answers and runs
`k2_x64.exe -b <fil>` for each.

| | |
|---|---|
| Engine | KINEROS2 `k2_x64.exe`, ARS-SWRC/KINEROS2 commit f0bbae2a19238fe98d5b42fbc9e55a993bfbba41 (MIT) |
| Source | USDA-ARS SWRC KINEROS2 Samples.zip (sha256 4842737128bb1409fbd8d2eaa9f9e9e8f4b3c086dc34ca151e25c95eb950dc7c), public ARS sample data |
| KI | `KINEROS2` |

## Run
```
python run_reference.py    # finds k2_x64.exe (or $KINEROS2_BIN, --kineros2-bin); 0=PASS 2=checks failed 3=binary missing
# equivalently, in a dir with the inputs:  k2_x64.exe -b kin_wg11.fil   /   k2_x64.exe -b kin_ex1.fil
```
PASS = "Event Volume Summary" on stdout for both events and the anchors in `expected.json`:
WG11 outlet peak 668.40 ft3/s at 64.7 min, rainfall 1.3642 in (7 680 759 ft3), outflow 0.2922 in
(1 645 204 ft3), area 1551.03 ac; EX1 rainfall 77.0 mm, outflow 35.30 mm (705.97 m3), sediment
yield 5.172 t/ha. Both events run in well under a second.

Values recorded on 2026-12-03 with the Windows x86_64 lock build (`kiss/locks/KINEROS2/windows-x86_64.yaml`);
the Linux server has not run this case yet. They agree with the KI's `examples/ars_samples/expected_results.json`
(gfortran build, 2026-10-06) to the 6th-7th significant digit. Missing binary is reported (exit 3), never faked.
