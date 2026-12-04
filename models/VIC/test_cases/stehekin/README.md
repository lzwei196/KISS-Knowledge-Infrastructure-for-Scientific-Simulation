# VIC — foundation test case: "stehekin"

Authentic foundation case: the **Stehekin example** of the VIC classic driver — the 16-cell, 1/8 degree
Stehekin River basin (North Cascades, WA) sample that UW-Hydro publishes as `VIC_sample_data`
(`classic/Stehekin/`: 16 hourly ASCII forcing files `full_data_<lat>_<lon>`, soil, vegetation library,
vegetation parameters and 5 snow bands), run with the upstream test global file
`global_param.classic.STEHE.feb.txt` (full energy balance, 3 soil layers, hourly model steps,
**1949-01-01 .. 1949-01-10**, daily output). `inputs/` are the unmodified upstream files; the runner
only substitutes the template's `$test_data_dir` / `$result_dir` placeholders, exactly as VIC's own test
suite does.

| | |
|---|---|
| Engine | VIC 5.0.1 classic driver (`vic_classic`), UW-Hydro/VIC commit 14a371a8dbee7ea834152f8ac65e2d6d54a9c30a (git tag 5.1.0), MIT |
| Sample data | https://github.com/UW-Hydro/VIC_sample_data at commit 997fc6bdc423cba72dac7895098d636172179967, `classic/Stehekin/` (GPL-2; `LICENSE` and the forcings `README.md` are included) |
| Global file | `tests/examples/global_param.classic.STEHE.feb.txt` of the pinned VIC archive |
| KI | `VIC` |

## Run
```
python run_reference.py    # finds vic_classic (or $VIC_BIN, --vic-bin); 0=PASS 2=checks failed 3=binary missing
# equivalently, with the placeholders filled into global.txt and an empty out/:  vic_classic -g global.txt
```
PASS = 16 `out/fluxes_*.txt` files with 10 daily rows each; for cell 48.1875/-120.6875: precipitation
12.32 mm, evapotranspiration 1.47 mm, baseflow 3.63 mm over the 10 days, SWE 9.40 mm and snow depth
7.49 cm on 1949-01-10; precipitation over all 16 cells 452.73 mm. Engine run time about 2 s.

Values recorded on 2026-12-03 with the Windows x86_64 lock build (`kiss/locks/VIC/windows-x86_64.yaml`);
the Linux server has not run this case yet. Missing binary is reported (exit 3), never faked.
