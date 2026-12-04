# Raven — foundation test case: "Irond"

Authentic foundation case: the **Irondequoit Creek** model from Raven Tutorial #1
(`RavenTutorialFiles/Irond`), a GR4J emulation of Irondequoit Creek, NY (one subbasin,
one HRU, 366 daily steps from 2000-01-01, daily gauge forcing + observed flow).
`inputs/` are the seven unmodified tutorial model files (.rvi/.rvh/.rvp/.rvt/.rvc + the two
redirected .rvt data files).

| | |
|---|---|
| Engine | Raven 4.1 (official Win64 release, build Dec 8 2025), binary `Raven` |
| Source | `RavenTutorialFiles.zip` from https://raven.uwaterloo.ca/Downloads.html (sha256 `0544b97e394d077f0d8cf614def2af41f47f78d8cf3eec89829b5ca57fec91bd`), folder `Irond/` |
| Licence | Raven is released under the Artistic License 2.0; the tutorial files are distributed freely by the Raven Development Team for Raven training |
| KI | `Raven` |

## Run
```
python run_reference.py    # finds Raven (or $RAVEN_BIN, --raven-bin); 0=PASS 2=checks failed 3=binary missing
# equivalently, in a dir with the seven Irond files + an empty output/:  Raven Irond -o output/
```
PASS = "Successful Simulation" on stdout, `output/run1_Hydrographs.csv` with 367 data rows
(t = 0..366), peak simulated flow ~ 33.16 m3/s, mean ~ 4.37 m3/s, final watershed storage
total ~ 860.9 mm, cumulative outflow ~ 425.0 mm, mass-balance error ~ 0 (recorded 2026-12-03
with the Windows x86_64 lock build, `kiss/locks/Raven/windows-x86_64.yaml`; the Linux server
has not run this case yet). Deterministic: two runs give identical CSVs. Missing binary is
reported (exit 3), never faked.
