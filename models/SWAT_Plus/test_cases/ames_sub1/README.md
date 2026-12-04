# SWAT_Plus — foundation test case: "ames_sub1"

Authentic foundation case: the **Ames_sub1 reference data set** of the SWAT+ source repository
(`refdata/Ames_sub1`, tag 62.0.1): one subbasin near Ames, Iowa, with 12 HRUs under corn/soybean
rotations, driven by the `ames.pcp` daily precipitation record and the weather generator for the other
variables (the upstream `diagnostics.out` shows the same "ames.tem file not found (tgage)" line, so
temperature is generated upstream as well). `inputs/` are the unmodified upstream TxtInOut files
(46 files) plus the repository `LICENSE`.

The upstream `time.sim` runs 1975-2020 and `print.prt` asks for daily and carbon outputs (gigabytes),
so the runner rewrites only those two control files: **1975-1977**, HRU water balance printed yearly
and as the average annual, everything else off. Every other file is used as shipped.

The engine is the **SWAT+ 62.0.1 release build**; the anchors are what that build produces. The
reference outputs in the upstream folder were made with revision 61.0.1 over 46 years and are not
comparable, which is why this case records its own values. (The KI's other folder `xixian_50225601`
is an older deck that revision 62.0.1 does not accept; it stays as is.)

| | |
|---|---|
| Engine | SWAT+ 62.0.1 (`swatplus`, "MODULAR Rev 2026.62.0.1"), swat-model/swatplus release swatplus-62.0.1-gnu-win_amd64-Rel.zip |
| Source | https://github.com/swat-model/swatplus commit 6f515368525e7d84089ae0f9d33f4c9115de5679 (tag 62.0.1), `refdata/Ames_sub1/` |
| Licence | LGPL-2.1 (repository `LICENSE`) |
| KI | `SWAT_Plus` |

## Run
```
python run_reference.py    # finds swatplus (or $SWAT_PLUS_BIN, --swat-plus-bin); 0=PASS 2=checks failed 3=binary missing
# equivalently, in a copy of inputs/ with time.sim / print.prt shortened as described:  swatplus
```
PASS = "Execution successfully completed" on stdout, `hru_wb_yr.txt` with 36 rows (12 HRUs x 3 years),
`hru_wb_aa.txt` with 12 rows; HRU 1 average annual precipitation 786.04 mm, ET 955.4 mm, surface runoff
14.82 mm, final soil water 137.47 mm; HRU 1 ET in 1975 1110.5 mm; average annual corn yield 2476 kg/ha
(HRU 1) and 2954 kg/ha (HRU 2) in `crop_yld_aa.txt`. Engine run time about 1 s.

Values recorded on 2026-12-03 with the Windows x86_64 lock build (`kiss/locks/SWAT_Plus/windows-x86_64.yaml`);
the Linux server has not run this case yet. Missing binary is reported (exit 3), never faked.
