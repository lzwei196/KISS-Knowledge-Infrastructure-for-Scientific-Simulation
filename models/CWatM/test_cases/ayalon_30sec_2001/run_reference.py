#!/usr/bin/env python3
"""Run CWatM on a 30-arcsec clip of the Ayalon basin (Israel) for 2001 and check expected.json.

Reference case for the CWatM KI. Inputs are clipped from the CC-BY-4.0 CWatM Israel/Ayalon input
set (Zenodo 10.5281/zenodo.14929981): the 120 x 120 cell (1 km) Ayalon mask window of every static
map, the 2001 land-cover fractions and 2001 daily GSWP3-W5E5 forcing on the 4 x 4 half-degree
cells around the basin (see README). inputs/settings_ayalon_2001.ini is a natural run (no water
demand, irrigation, reservoirs or MODFLOW), cold start, 2001-01-01 to 2001-12-31, with the
calibrated parameters of the upstream ayalon_s0 settings; the runner fills @CASE_IN@/@CASE_OUT@.

CWatM is a Python KI: the engine is the interpreter running this script (it must import cwatm and
netCDF4). The launcher run_cwatm.py is taken from --cwatm-dir -> $CWATM_DIR -> the folder that
holds the imported cwatm package (the lock layout <prefix>/source/repo).
Inputs are copied to a fresh temp dir; stdin is closed.
Exit 0 reproduced, 2 differs (or the model failed), 3 engine missing.
"""
import argparse, csv, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = json.loads((HERE / "expected.json").read_text(encoding="utf-8"))
INI = "settings_ayalon_2001.ini"


def find_launcher(arg):
    cands = [arg, os.environ.get("CWATM_DIR")]
    try:
        import cwatm
        cands.append(Path(cwatm.__file__).resolve().parent.parent)
    except ImportError:
        pass
    return next((Path(c) / "run_cwatm.py" for c in cands if c and (Path(c) / "run_cwatm.py").is_file()), None)


def model_env():
    env = dict(os.environ)
    root = Path(sys.executable).resolve().parent
    extra = [root, root / "Library" / "bin", root / "Scripts", root / "bin"]
    env["PATH"] = os.pathsep.join([str(p) for p in extra if p.is_dir()] + [env.get("PATH", "")])
    return env


def run_case(launcher):
    """Run the model on a temp copy of inputs/; return (got, fails)."""
    import numpy as np
    import netCDF4 as nc
    run = Path(tempfile.mkdtemp(prefix="cwatm_ayalon_"))
    got, fails = {}, []
    try:
        shutil.copytree(HERE / "inputs", run / "in")
        out = run / "out"
        out.mkdir()
        ini = (run / "in" / INI).read_text(encoding="utf-8")
        ini = ini.replace("@CASE_IN@", (run / "in").as_posix()).replace("@CASE_OUT@", out.as_posix())
        (run / INI).write_text(ini, encoding="utf-8")
        cp = subprocess.run([sys.executable, str(launcher), INI, "-l"], cwd=run, env=model_env(),
                            stdin=subprocess.DEVNULL, capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=3600)
        log = cp.stdout + cp.stderr
        tss = out / "discharge_daily.csv"
        if cp.returncode != 0 or EXP["log_contains"] not in log or not tss.is_file():
            fails.append(f"CWatM run failed (rc={cp.returncode}): {log.strip()[-800:]}")
            return got, fails
        print("  ran run_cwatm.py 01/01/2001 .. 31/12/2001")
        with open(tss, newline="", encoding="utf-8", errors="replace") as f:
            rows = list(csv.reader(f))
        head = next(i for i, r in enumerate(rows) if r and r[0].strip() == "Date")
        q = np.array([float(r[1]) for r in rows[head + 1:] if len(r) > 1 and r[1].strip()])
        got["gauge_n_days"] = float(q.size)
        got["gauge_discharge_mean"] = float(q.mean())
        got["gauge_discharge_max"] = float(q.max())
        got["gauge_discharge_argmax_day"] = float(int(np.argmax(q)))
        got["gauge_discharge_day_024"] = float(q[24])
        got["gauge_zero_flow_days"] = float(int((q < 0.005).sum()))

        def field(name, var=None):
            with nc.Dataset(out / name) as d:
                v = var or name[:-3]
                return np.ma.masked_invalid(d[v][:])

        p = field("Precipitation_annualavg.nc")
        got["n_cells"] = float(p[0].count())
        got["precipitation_mean_2001"] = float(p[0].mean())
        got["totalET_mean_2001"] = float(field("totalET_annualavg.nc")[0].mean())
        got["runoff_mean_2001"] = float(field("runoff_annualavg.nc")[0].mean())
        et_m = field("totalET_monthavg.nc")
        got["totalET_mean_2001_03"] = float(et_m[2].mean())
        got["totalET_mean_2001_08"] = float(et_m[7].mean())
        qd = field("discharge_daily.nc", "discharge")
        got["domain_discharge_mean"] = float(qd.mean())
        got["domain_discharge_max"] = float(qd.max())
    except Exception as e:  # engine failure is a FAIL, never a fake pass
        fails.append(f"run failed: {type(e).__name__}: {e}")
    finally:
        shutil.rmtree(run, ignore_errors=True)
    return got, fails


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cwatm-dir", help="CWatM source folder holding run_cwatm.py")
    a = ap.parse_args()
    try:
        import cwatm  # noqa: F401
        import netCDF4  # noqa: F401
        import numpy  # noqa: F401
    except ImportError as e:
        print(f"MISSING DEPENDENCY: this interpreter cannot import the CWatM runtime ({e}). NOT run.",
              file=sys.stderr)
        return 3
    launcher = find_launcher(a.cwatm_dir)
    if not launcher:
        print("MISSING DEPENDENCY: CWatM run_cwatm.py not found (set CWATM_DIR or --cwatm-dir). NOT run.",
              file=sys.stderr)
        return 3
    print(f"  engine: {Path(sys.executable).name} + CWatM run_cwatm.py")
    got, fails = run_case(launcher)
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
    print("PASS: CWatM ayalon_30sec_2001 reproduced the expected results.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
