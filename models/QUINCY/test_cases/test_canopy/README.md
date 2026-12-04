# QUINCY — foundation test case: "test_canopy"

Authentic foundation case: the **built-in canopy self-test** of the QUINCY standalone model
(`quincy_model_name = 'test_canopy'`, the test that the engine source ships as
`engine/run_builtin_test_canopy`). qs.bin runs its canopy photosynthesis / stomatal conductance
scheme over prescribed PAR, VPD, soil-water and plant-functional-type sweeps and writes response
tables of assimilation A, canopy conductance GC and ci/ca CI to `fort.10` .. `fort.17`. No forcing
data and no random numbers are involved, so the outputs are byte-deterministic.

| | |
|---|---|
| Engine | QUINCY standalone `qs.bin`, qs-open-access commit 2851ba3120a268fbdf7947537c12c071493b1735 (MPI-BGC Jena) |
| Source | https://git.bgc-jena.mpg.de/quincy-model/qs-open-access (the lock's pinned archive); `inputs/lctlib_quincy_nlct14.def` is the unmodified `src/data/lctlib_quincy_nlct14.def` of that commit, `inputs/qs.namelist` the 3-line namelist that selects the test |
| Licence | BSD-3-Clause (ICON-Land licence, `src/LICENSE.md` of the engine) |
| KI | `QUINCY` |

## Run
```
python run_reference.py    # finds qs.bin (or $QUINCY_BIN, --quincy-bin); 0=PASS 2=checks failed 3=binary missing
# equivalently, in a dir holding qs.namelist + lctlib_quincy_nlct14.def:  qs.bin
```
PASS = "End QUINCY model" on stdout, the eight `fort.1x` files, 16 PAR rows in `fort.10` with
A = 15.497 umol/m2/s, GC = 7.617, CI = 0.789 at PAR 1600, 8 PFT rows in `fort.17` (A(PFT 8) = 27.53),
A = 17.65 at VPD 1 kPa in `fort.13`. Engine run time well under a second.

Values recorded on 2026-12-03 with the Windows x86_64 lock build (`kiss/locks/QUINCY/windows-x86_64.yaml`);
the Linux server has not run this case yet. Missing binary is reported (exit 3), never faked.
The existing `co2_record` folder beside this case is unrelated and untouched.
