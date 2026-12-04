# GR4J___airGR — foundation test case: "l0123001_gr4j"

Authentic foundation case: airGR's **bundled example catchment L0123001** (Blue River at
Nourlangie Rock, 360 km2; daily precipitation, potential evaporation and discharge 1984-2012,
distributed inside the airGR package as `data(L0123001)`) run through `RunModel_GR4J` with the
parameter set the airGR documentation uses (X1 = 257.238, X2 = 1.012, X3 = 88.235, X4 = 2.208),
run period 1990-01-01 .. 1991-12-31 after the default one-year warm-up, scored with
`ErrorCrit_NSE` against the observed discharge. `inputs/gr4j_l0123001.R` is the R script
(the `?RunModel_GR4J` example with a two-year run period and key=value output). About 1.5 s.

| | |
|---|---|
| Engine | Rscript (R 4.4.3, conda-forge) with airGR 1.7.8 (CRAN Windows binary) in the lock's R environment |
| Source | dataset L0123001 inside the airGR 1.7.8 package the lock pins (https://cran.r-project.org/package=airGR, https://gitlab.irstea.fr/HYCAR-Hydro/airgr) |
| Licence | GPL-2 (airGR, including its data) |
| KI | `GR4J___airGR` |

## Run
```
python run_reference.py [--gr4j-bin PATH]   # 0=PASS 2=FAIL 3=Rscript missing
# equivalently, in a dir with the script:  Rscript gr4j_l0123001.R
```
Rscript is found from `--gr4j-bin`, `$GR4J___AIRGR_BIN`, `$RSCRIPT_BIN`, `Rscript` on PATH,
then the lock's literal default; the first candidate whose R can load airGR is used (a system R
without airGR is reported as a missing dependency, exit 3). The R environment's `Lib/R/bin/x64`, `Lib/R/bin`,
`Library/bin`, `Scripts` and root are prepended to PATH (the lock's probe environment; Rscript
fails to load its DLLs without them). The script runs in a fresh temp dir with no stdin and a
600 s limit; the temp dir is deleted afterwards. No network, no downloads.

## PASS criteria (recorded 2026-12-03 with the Windows x86_64 lock build; the Linux server has not run this case yet)
- the script prints `GR4J_RUN_COMPLETE` and `airgr_version=1.7.8`, exit code 0
- 730 simulated days; mean Qsim 1.6994 mm/d, peak Qsim 7.3185 mm/d, last-day Qsim 7.0481 mm/d,
  mean Qobs 1.5628 mm/d, NSE 0.7584 (absolute bands of 0.001)
Two clean runs gave identical values. A missing Rscript is reported (exit 3), never faked.
