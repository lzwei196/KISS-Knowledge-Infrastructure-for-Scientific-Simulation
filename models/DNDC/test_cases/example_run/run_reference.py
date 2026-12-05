#!/usr/bin/env python3
"""Run the DNDCv.CAN example (exampleRun.dnd, 13 years) in a clean dir and check expected.json.

Foundation case for the DNDC KI. inputs/ are the example files that Agriculture and
Agri-Food Canada ship in the DNDCv.CAN 9.6.0 distribution (DNDC-Nov2024.zip): the site
file exampleRun.dnd, its soil profile exampleSoil.spf, 13 years of daily weather and the
CO2 series, plus the two Library files this run reads (Lib_soil/soil_4 and
Lib_crop/Crop_Parameters.txt). The only change to the official files: the D-drive folder
the example was written for is replaced by the token @DNDC_CASE@ (15 paths in
exampleRun.dnd, and the file's own path on the last line of exampleSoil.spf).

The engine is the console build of DNDC95.exe with its DNDCgo.dll beside it (both from
the distribution's exe/console folder, installed by the DNDC manual lock). The run uses
the command line of the KI's tools/run_dndc.py (DNDC95.exe -s <batch> -daily 0 -output
<dir>\\, working directory = the exe folder, which DNDC also takes as the root holding
Library\\), with one difference: every path DNDC sees is relative to that folder
(@DNDC_CASE@ becomes "case", the batch file names case\\exampleRun.dnd, output goes to
out\\). DNDCv.CAN 9.6.0 crashes on exit (0xC000041D, after writing all results) when the
-output path is longer than 47 characters, which an absolute temp path always is, and
relative paths also keep spaces or non-ASCII letters in the temp path away from the
program's ANSI file handling.

Exit 0 reproduced, 2 results differ (or the run failed), 3 engine missing.
Binary lookup: --dndc-bin -> $DNDC_BIN -> DNDC95.exe on PATH -> the KI's install default.
"""
import argparse
import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
_DEF = "KISSPATH_BINARIES/DNDC/DNDC95.exe"
TOKEN = "@DNDC_CASE@"
DND = "exampleRun.dnd"
SITE_DIR = "Case1-Example"          # DNDC names the batch result folder Case<n>-<site name>
TIMEOUT = 600                       # the run takes about 10 s; a missing file opens a modal dialog instead


def find_binary(arg):
    for c in (arg, os.environ.get("DNDC_BIN"), shutil.which("DNDC95.exe"), _DEF):
        if c and Path(c).is_file():
            return Path(c)
    return None


def read_table(path: Path, header_row: int, first_data_row: int):
    rows = list(csv.reader(path.open(newline="", encoding="latin-1")))
    header = [h.strip() for h in rows[header_row]]
    data = []
    for r in rows[first_data_row:]:
        cells = [c.strip() for c in r]
        if cells and cells[0].isdigit():
            data.append(cells)
    return header, data


def column(header, data, name):
    i = header.index(name)               # first occurrence (the summary repeats the SOC layer names)
    return [float(r[i]) for r in data]


def results(out: Path) -> dict:
    """Values from the run's own result files (Record/Batch)."""
    batch = out / "Record" / "Batch"
    h, d = read_table(batch / SITE_DIR / "Multi_year_summary.csv", 2, 4)
    got = {"years": len(d), "year_first": int(d[0][0]) if d else -1, "year_last": int(d[-1][0]) if d else -1}
    series = {
        "grain_c_kgC_ha": "GrainC1", "n2o_kgN_ha": "N2O_flux", "ch4_kgC_ha": "CH4", "dsoc_kgC_ha": "dSOC",
        "soil_co2_kgC_ha": "Soil-CO2", "no3_leach_kgN_ha": "Leach_NO3", "crop_n_uptake_kgN_ha": "Crop_N_uptake",
    }
    for key, name in series.items():
        got[key] = column(h, d, name)
    for key, name in {"no_kgN_ha": "NO_flux", "n2_kgN_ha": "N2_flux", "nh3_kgN_ha": "NH3_flux",
                      "transpiration_mm": "Transpiration", "evaporation_mm": "Evaporation",
                      "water_leach_mm": "WaterLeach", "runoff_mm": "Runoff", "precipitation_mm": "Precipitation"}.items():
        got[key + "_total"] = sum(column(h, d, name))
    got["n2o_kgN_ha_total"] = sum(got["n2o_kgN_ha"])
    got["ch4_kgC_ha_total"] = sum(got["ch4_kgC_ha"])
    got["grain_c_kgC_ha_mean"] = sum(got["grain_c_kgC_ha"]) / max(1, len(d))
    got["soc_initial_kgC_ha"] = column(h, d, "IniSOC")[0] if d else float("nan")
    got["soc_final_kgC_ha"] = column(h, d, "End_SOC")[-1] if d else float("nan")
    got["dsoc_kgC_ha_total"] = sum(got["dsoc_kgC_ha"])
    # the batch-level table reports the same fluxes rounded to 2 decimals: they must agree
    bh, bd = read_table(batch / "BatchSummary.csv", 1, 3)
    got["batch_rows"] = len(bd)
    pairs = (("Field-N2O", "n2o_kgN_ha"), ("Field-CH4", "ch4_kgC_ha"), ("dSOC", "dsoc_kgC_ha"), ("Grain1-C", "grain_c_kgC_ha"))
    got["batch_vs_site_maxdiff"] = max(
        (abs(a - b) for bname, key in pairs for a, b in zip(column(bh, bd, bname), got[key])), default=float("inf"))
    # annual water budget written next to the summary
    water = [l.split(",") for l in (batch / SITE_DIR / "Multi_year_water.csv").read_text(encoding="latin-1").splitlines()]
    water = [r for r in water if r and r[0].strip().isdigit()]
    got["water_rows"] = len(water)
    got["water_precip_mm_total"] = sum(float(r[6]) for r in water)
    return got


def run_case(exe: Path, emit=print):
    """Copy engine, Library subset and inputs to a temp dir, run DNDC there, return (got, problems)."""
    wine = os.name != "nt"
    run = Path(tempfile.mkdtemp(prefix="dndc_example_"))
    problems, got = [], {}
    try:
        shutil.copy2(exe, run / "DNDC95.exe")
        shutil.copy2(exe.with_name("DNDCgo.dll"), run / "DNDCgo.dll")
        shutil.copytree(HERE / "inputs" / "Library", run / "Library")
        shutil.copytree(HERE / "inputs", run / "case", ignore=shutil.ignore_patterns("Library"))
        for f in (run / "case").glob("*.*"):      # exampleRun.dnd, and the path line at the end of exampleSoil.spf
            if f.suffix.lower() in (".dnd", ".spf"):
                f.write_bytes(f.read_bytes().replace(TOKEN.encode(), b"case"))
        (run / "case" / "batch.txt").write_bytes(b"1\r\ncase\\" + DND.encode() + b"\r\n")
        (run / "out").mkdir()
        cmd = (["wine"] if wine else []) + [str(run / "DNDC95.exe"), "-s", "case\\batch.txt",
                                            "-daily", "0", "-output", "out\\"]
        emit(f"  engine: {exe}")
        began = time.monotonic()
        try:
            p = subprocess.run(cmd, cwd=run, stdin=subprocess.DEVNULL, capture_output=True, timeout=TIMEOUT)
            rc, detail = p.returncode, (p.stdout + p.stderr).decode("latin-1", "replace").strip()[-300:]
        except subprocess.TimeoutExpired:
            rc, detail = None, f"no exit within {TIMEOUT} s"
        emit(f"  ran DNDC95.exe -s case\\batch.txt -daily 0 -output out\\ (rc={rc}, {time.monotonic() - began:.1f} s)")
        if rc != 0:
            problems.append(f"DNDC did not finish normally (rc={rc}): {detail or 'no output'}. A missing input or "
                            "Library file opens a modal 'Cannot open' dialog and the program never exits.")
        try:
            got = results(run / "out")
        except (OSError, ValueError, IndexError) as e:
            problems.append(f"result files missing or unreadable in out/Record/Batch: {e}")
    finally:
        shutil.rmtree(run, ignore_errors=True)
    return got, problems


def compare(expected, got):
    fails, oks = [], []
    for c in expected["numeric_checks"]:
        v, want, tol = got.get(c["name"]), c["expected"], c["tol"]
        if isinstance(want, list):
            ok = isinstance(v, list) and len(v) == len(want) and all(abs(a - b) <= tol for a, b in zip(v, want))
        else:
            ok = isinstance(v, (int, float)) and abs(v - want) <= tol
        if ok:
            oks.append(c["name"])
        else:
            fails.append(f"{c['name']}: {v} vs {want} +/- {tol}")
    return oks, fails


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dndc-bin", help="path to the DNDCv.CAN console DNDC95.exe (DNDCgo.dll beside it)")
    a = ap.parse_args()
    exe = find_binary(a.dndc_bin)
    if exe is None:
        print("MISSING DEPENDENCY: DNDC95.exe not found (use --dndc-bin or $DNDC_BIN). NOT run.", file=sys.stderr)
        return 3
    if not exe.with_name("DNDCgo.dll").is_file():
        print(f"MISSING DEPENDENCY: DNDCgo.dll is not beside {exe}; DNDC95.exe cannot start without it. NOT run.",
              file=sys.stderr)
        return 3
    if os.name != "nt" and not shutil.which("wine"):
        print("MISSING DEPENDENCY: wine not on PATH (DNDC95.exe is a Windows PE32 program). NOT run.", file=sys.stderr)
        return 3
    expected = json.loads((HERE / "expected.json").read_text(encoding="utf-8"))
    got, fails = run_case(exe)
    if got:
        oks, bad = compare(expected, got)
        for name in oks:
            v = got[name]
            print(f"  OK {name}: " + (f"{len(v)} values" if isinstance(v, list) else f"{v:.6g}"))
        fails += bad
    if fails:
        print("FAIL:", file=sys.stderr)
        for f in fails:
            print("  -", f, file=sys.stderr)
        return 2
    print("PASS: DNDCv.CAN example run reproduced the expected results.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
