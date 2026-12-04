# SNOWPACK — foundation test case: "res1exp"

Authentic foundation case: the **`res1exp` example** of the SNOWPACK distribution (`doc/examples/`,
"simulation in research mode on the flat"): the Weissfluhjoch MST96 study plot (2540 m, SLF Davos)
driven by the half-hourly `MST96.smet` meteorology of winter 1995/96, started from the `MST96.sno`
initial profile. The upstream script runs to 1996-06-17; this case stops at **1995-12-15T00:00**
(`-e`, 45 days) so the engine finishes in a few seconds while building a real snowpack (HS 67 cm,
SWE 135 kg/m2). `inputs/` are the unmodified upstream files.

| | |
|---|---|
| Engine | SNOWPACK 3.7.0 (WSL Institute for Snow and Avalanche Research SLF), binary `snowpack` |
| Source | `doc/examples/cfgfiles/io_res1exp.ini`, `doc/examples/input/MST96.smet`, `doc/examples/input/MST96.sno` of Snowpack-3.7.0-x86_64.exe (gitlabext.wsl.ch snowpack packages) |
| Licence | LGPL-3 (`doc/License.txt` of the distribution) |
| KI | `SNOWPACK` |

## Run
```
python run_reference.py    # finds snowpack (or $SNOWPACK_BIN, --snowpack-bin); 0=PASS 2=checks failed 3=binary missing
# equivalently, in a dir with cfgfiles/ input/ and an empty output/:  snowpack -c cfgfiles/io_res1exp.ini -e 1995-12-15T00:00
```
PASS = "FINISHED running SLF RESEARCH Snowpack Model", `output/MST96_res.smet` with 353 3-hourly
records, peak HS_mod 66.82 cm, HS_mod 53.49 cm and SWE 134.53 kg/m2 on 1995-12-15, surface
temperature -14.9 degC, and 354 profile records in `output/MST96_res.pro`. Engine run time about 3 s.

Values recorded on 2026-12-03 with the Windows x86_64 lock build (`kiss/locks/SNOWPACK/windows-x86_64.yaml`);
the Linux server has not run this case yet. Missing binary is reported (exit 3), never faked.
