#!/usr/bin/env python3
"""Run CLASSIC v1.0 at the FLUXNET site FI-Hyy (Hyytiala) for 2005-2006 and check expected.json.

Reference case for the CLASSIC KI. Inputs are CLASSIC's own v1.0 site-level benchmarking inputs
for FI-Hyy (Zenodo 10.5281/zenodo.3525336, CC-BY-4.0): the seven half-hourly meteorology files
clipped to 2005-2006, the site init file, the TRENDY CO2 record, and the v1.0 run-parameter and
output-descriptor files. job_options_file.txt is CLASSIC's template edited the way
tools/siteLevelFLUXNET/prep_jobopts.sh does it (fire, land use and competition off; IDISP=1,
IZREF=1, ZRFH=ZRFM=23.3 m from siteinfo.yaml), with case-relative paths, metLoop=1 and daily output.

Engine lookup: --classic-bin -> $CLASSIC_BIN -> CLASSIC_serial on PATH. The outputs are read with
ncdump: --ncdump -> beside the engine -> PATH -> the Windows lock's MSYS2 toolchain above the
engine. Inputs are copied to a fresh temp dir; stdin is closed.
Exit 0 reproduced, 2 differs (or the engine failed), 3 engine or ncdump missing.
"""
import argparse, json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = json.loads((HERE / "expected.json").read_text(encoding="utf-8"))
EXE = ".exe" if os.name == "nt" else ""
SITE_COORDS = "24.2950/61.8475"   # FI-Hyy lon/lat from inputs/siteinfo.yaml


def find_engine(arg):
    for c in (arg, os.environ.get("CLASSIC_BIN"), shutil.which("CLASSIC_serial")):
        if c and Path(c).is_file():
            return Path(c).resolve()
    return None


def find_ncdump(arg, engine):
    cands = [arg, str(engine.parent / ("ncdump" + EXE)), shutil.which("ncdump")]
    for anc in engine.parents:  # the Windows lock keeps ncdump in its MSYS2 UCRT64 toolchain
        cands.append(str(anc / ".toolchain" / "msys2" / "root" / "ucrt64" / "bin" / ("ncdump" + EXE)))
    return next((Path(c) for c in cands if c and Path(c).is_file()), None)


def nc_values(ncdump, path, var):
    out = subprocess.run([str(ncdump), "-v", var, str(path)], capture_output=True, text=True, encoding="utf-8", errors="replace",
                         stdin=subprocess.DEVNULL, timeout=120, check=True).stdout
    body = out.split("data:", 1)[1]
    m = re.search(r"\b%s\s*=\s*(.*?);" % re.escape(var), body, re.S)
    return [None if t.strip() == "_" else float(t) for t in m.group(1).replace("\n", " ").split(",")]


def run_case(engine, ncdump):
    """Run the engine on a temp copy of inputs/; return (got, fails)."""
    run = Path(tempfile.mkdtemp(prefix="classic_fihyy_"))
    got, fails = {}, []
    try:
        for f in (HERE / "inputs").iterdir():
            shutil.copy(f, run / f.name)
        shutil.copy(run / "FI-Hyy_init.nc", run / "rsfile.nc")   # CLASSIC overwrites the restart copy
        (run / "outputFiles").mkdir()
        cp = subprocess.run([str(engine), "job_options_file.txt", SITE_COORDS], cwd=run,
                            stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                            errors="replace", timeout=3600)
        log = cp.stdout + cp.stderr
        if cp.returncode != 0 or EXP["stdout_contains"] not in log:
            fails.append(f"CLASSIC run failed (rc={cp.returncode}): {log.strip()[-600:]}")
            return got, fails
        print(f"  ran CLASSIC_serial at {SITE_COORDS} for 2005-2006")
        out = run / "outputFiles"
        got["n_output_files"] = float(len(list(out.glob("*.nc"))))
        for c in EXP["numeric_checks"]:
            if c["name"] == "n_output_files":
                continue
            vals = nc_values(ncdump, out / c["file"], c["var"])
            if c.get("reduce") == "mean":
                good = [v for v in vals if v is not None]
                got[c["name"]] = sum(good) / len(good) if good else None
            elif c.get("reduce") == "count":
                got[c["name"]] = float(len(vals))
            else:
                got[c["name"]] = vals[c["index"]]
    except Exception as e:  # engine failure is a FAIL, never a fake pass
        fails.append(f"run failed: {type(e).__name__}: {e}")
    finally:
        shutil.rmtree(run, ignore_errors=True)
    return got, fails


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--classic-bin", help="CLASSIC_serial executable")
    ap.add_argument("--ncdump", help="ncdump executable used to read the outputs")
    a = ap.parse_args()
    engine = find_engine(a.classic_bin)
    if not engine:
        print("MISSING DEPENDENCY: CLASSIC_serial not found (set CLASSIC_BIN or --classic-bin). NOT run.",
              file=sys.stderr)
        return 3
    ncdump = find_ncdump(a.ncdump, engine)
    if not ncdump:
        print("MISSING DEPENDENCY: ncdump (netCDF tools) not found (--ncdump or PATH). NOT run.",
              file=sys.stderr)
        return 3
    print(f"  engine: {engine.name}")
    got, fails = run_case(engine, ncdump)
    if not fails:
        for c in EXP["numeric_checks"]:
            v = got.get(c["name"])
            tol = max(c.get("abs_tol", 0.0), c.get("rel_tol", 0.0) * abs(c["expected"]))
            if v is None:
                fails.append(f"{c['name']}: not produced")
            elif abs(v - c["expected"]) > tol:
                fails.append(f"{c['name']}: {v:.10g} vs {c['expected']:.10g} +- {tol:.3g}")
            else:
                print(f"  OK {c['name']}: {v:.8g}")
    if fails:
        print("FAIL:", file=sys.stderr)
        for f in fails:
            print("  -", f, file=sys.stderr)
        return 2
    print("PASS: CLASSIC fi_hyy_2005_2006 reproduced the expected results.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
