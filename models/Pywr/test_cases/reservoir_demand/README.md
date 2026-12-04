# Pywr — foundation test case: "reservoir_demand"

Synthetic foundation case (no small public Pywr sample ships with the package; the
network was written for this case in Pywr's documented JSON format). A catchment feeds a
reservoir (`Storage`, max 20, initial 15) that supplies a demand (`Output`, max 10 per day,
cost -100) and can spill (`Output`, cost 5). Daily timestepper, 2020-01-01 to 2020-01-31;
the inflow (`inputs/inflow.csv`, total 222) recedes from 12 to 2, so the store empties and
a deficit builds, then a flood (peak 18) refills it and forces 2 units of spill.
Recorders: `TotalDeficitNodeRecorder`, `TotalFlowNodeRecorder` (demand and spill),
`NumpyArrayStorageRecorder`, `NumpyArrayNodeRecorder`.

| | |
|---|---|
| Engine | pywr 1.30.0 (GLPK solver bundled in the wheel), a Python package: the engine is the interpreter that runs the script |
| Source | `inputs/model.json` and `inputs/inflow.csv` written for this case (synthetic, public domain); format: https://pywr.github.io/pywr/json.html |
| Licence | inputs public domain; Pywr GPL-3.0 |
| KI | `Pywr` |

## Run
```
python run_reference.py        # the python must carry pywr; 0=PASS 2=FAIL 3=pywr missing
```
The script copies `inputs/` to a fresh temp dir, loads the model there (`Model.load`),
runs it, writes the storage recorder table with Pywr's own `to_dataframe().to_csv()`
(the output file), reads the recorder totals, closes the water balance, compares with
`expected.json`, and deletes the temp dir. `--pywr-bin` / `PYWR_BIN` are accepted for the
harness but only reported: a package KI is run by its own interpreter.

## PASS criteria (recorded 2026-12-03 with the Windows x86_64 lock build; the Linux server has not run this case yet)
31 daily rows in the recorder table; total deficit 75, total supplied 235, total spill 2,
final storage 0, maximum storage 20 (= full), smallest daily supply 2; water balance
inflow - supplied - spill - storage change = 0. The LP has a unique optimum, so all
values are exact (tolerance 1e-6). Two clean runs gave identical numbers. Missing package
is reported (exit 3), never faked.
