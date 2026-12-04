# FSM2 — foundation test case: "alptal"

Authentic foundation case: the **Alptal 2004-2005 example** that the FSM2 repository ships for its
quick-start (`FSM2 < nlst_Alptal.txt`): hourly driving data for winter 2004-10-01 .. 2005-05-31 at
Alptal, Switzerland (Staehli and Gustafsson, 2006), simulated for two points at once — an open site
and a site under a 25 m spruce canopy (VAI 3.96). `inputs/` are the unmodified upstream files
`nlst_Alptal.txt` (namelists) and `met_Alptal_0405.txt` (5832 hourly records).

| | |
|---|---|
| Engine | FSM2 (Flexible Snow Model 2), RichardEssery/FSM2 commit f0c86be12274354c958c2b71661cefefd6ae79f3, binary `FSM2` |
| Source | https://github.com/RichardEssery/FSM2 (repository root files `nlst_Alptal.txt`, `met_Alptal_0405.txt`) |
| Licence | MIT (repository `LICENSE.md`) |
| KI | `FSM2` |

## Run
```
python run_reference.py    # finds FSM2 (or $FSM2_BIN, --fsm2-bin); 0=PASS 2=checks failed 3=binary missing
# equivalently, in a dir with the two inputs:  FSM2 < nlst_Alptal.txt
```
FSM2 reads its namelists from standard input, so the runner hands it `nlst_Alptal.txt` on stdin
(the one deviation from the stdin=DEVNULL convention). PASS = the four `Alptal_*` output files,
5832 hourly rows in `Alptal_stat.txt` (22 columns) and `Alptal_flux.txt`, peak snow depth 1.138 m
(open) / 0.579 m (forest), peak SWE 348.2 / 155.7 kg/m2, peak canopy snow 17.35 kg/m2. Engine run
time about 0.3 s.

Values recorded on 2026-12-03 with the Windows x86_64 lock build (`kiss/locks/FSM2/windows-x86_64.yaml`);
the Linux server has not run this case yet. Missing binary is reported (exit 3), never faked.
