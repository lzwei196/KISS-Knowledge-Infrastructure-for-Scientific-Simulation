#!/usr/bin/env python3
"""Run PCSE/WOFOST 7.2 (water-limited) on the PCSE demo database and check expected.json.

Foundation case for the WOFOST KI. WOFOST is a package KI: the engine is the `pcse` package
inside the interpreter that runs this script (the harness runs it with the workspace
interpreter). inputs/pcse_dump.sql is the unmodified SQLite dump pcse ships as
pcse/tests/test_data/pcse_dump.sql (the "PCSE demo database": grid 31031 in Spain, winter
wheat, year 2000, plus the wofost_unittest_benchmarks table pcse's own tests check against).

The dump is loaded into a fresh pcse.db in a temp dir and the run is the one pcse's own
tests perform (pcse/tests/run_wofost.py, TestWaterlimitedWinterWheat: crop 1, grid 31031,
year 2000, mode wlp = Wofost72_WLP_CWB). Anchors: number of simulated days, final TWSO,
TAGP, LAI max, anthesis/maturity dates, and zero mismatches against the bundled benchmark
table at pcse's own precision. Exit 0 PASS, 2 checks failed, 3 pcse package missing.
"""
import argparse, json, os, shutil, sqlite3, sys, tempfile
from collections import namedtuple
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = json.loads((HERE / "expected.json").read_text())
DUMP = "pcse_dump.sql"
GRID, CROP, YEAR = 31031, 1, 2000


def namedtuple_factory(cursor, row):
    fields = [column[0] for column in cursor.description]
    return namedtuple("Row", fields)._make(row)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wofost-bin", help="ignored: package KI, the interpreter running this script is the engine")
    ap.parse_known_args()
    try:
        import importlib.metadata as md
        import pcse
        from pcse.base import ParameterProvider
        from pcse.models import Wofost72_WLP_CWB
        from pcse.tests.db_input import (AgroManagementDataProvider, GridWeatherDataProvider,
                                         fetch_cropdata, fetch_sitedata, fetch_soildata)
        from pcse.util import load_SQLite_dump_file
    except ImportError as e:
        print(f"MISSING DEPENDENCY: pcse package not importable ({e}). NOT run.", file=sys.stderr)
        return 3
    print(f"  engine: pcse {md.version('pcse')} in {sys.executable}")
    run = Path(tempfile.mkdtemp(prefix="wofost_demo_"))
    fails, got = [], {}
    try:
        shutil.copy(HERE / "inputs" / DUMP, run / DUMP)
        os.chdir(run)
        db = run / "pcse.db"
        load_SQLite_dump_file(str(run / DUMP), str(db))
        conn = sqlite3.connect(str(db))
        conn.row_factory = namedtuple_factory
        agro = AgroManagementDataProvider(conn, GRID, CROP, YEAR)
        sited = fetch_sitedata(conn, GRID, YEAR)
        cropd = fetch_cropdata(conn, GRID, YEAR, CROP)
        soild = fetch_soildata(conn, GRID)
        params = ParameterProvider(sitedata=sited, soildata=soild, cropdata=cropd)
        wdp = GridWeatherDataProvider(conn, grid_no=GRID)
        model = Wofost72_WLP_CWB(params, wdp, agro)
        model.run_till_terminate()
        out = model.get_output()
        summ = model.get_summary_output()
        if not out or not summ:
            fails.append("no WOFOST output produced")
        else:
            s = summ[0]
            got["n_days"] = len(out)
            got["first_day"] = str(out[0]["day"])
            got["last_day"] = str(out[-1]["day"])
            got["TWSO_kg_ha"] = float(s["TWSO"])
            got["TAGP_kg_ha"] = float(s["TAGP"])
            got["LAIMAX"] = float(s["LAIMAX"])
            got["CTRAT_cm"] = float(s["CTRAT"])
            got["DOA"] = str(s["DOA"])
            got["DOM"] = str(s["DOM"])
            # pcse's own benchmark (tests/test_wofost72.py): compare the daily series against the
            # wofost_unittest_benchmarks table at the precision pcse uses (decimals per variable).
            bench_vars = [("DVS", 3), ("TRA", 3), ("RD", 3), ("SM", 3), ("LAI", 2),
                          ("TAGP", 1), ("TWLV", 1), ("TWST", 1), ("TWSO", 1), ("TWRT", 1)]
            conn.row_factory = None
            cur = conn.execute("select * from wofost_unittest_benchmarks where crop_no=? and grid_no=? "
                               "and simulation_mode=? and member_id=?", (CROP, GRID, "wlp", 0))
            cols = [d[0] for d in cur.description]
            bench = {str(r[cols.index("day")]): dict(zip(cols, r)) for r in cur.fetchall()}
            sim = {str(r["day"]): r for r in out}
            n_cmp, n_bad = 0, 0
            for day, b in bench.items():
                if day not in sim:
                    continue
                for var, dec in bench_vars:
                    bv, sv = b.get(var), sim[day].get(var)
                    if bv is None or sv is None:
                        continue
                    n_cmp += 1
                    if round(abs(float(sv) - float(bv)), dec) != 0.0:
                        n_bad += 1
            got["benchmark_values_compared"] = n_cmp
            got["benchmark_mismatches"] = n_bad
            print(f"  ran Wofost72_WLP_CWB grid {GRID} crop {CROP} {YEAR}: {got['first_day']} .. {got['last_day']}")
        conn.close()
    except Exception as e:  # engine failure is a FAIL, never a fake pass
        fails.append(f"pcse run failed: {type(e).__name__}: {e}")
    finally:
        os.chdir(HERE)
        shutil.rmtree(run, ignore_errors=True)
    if not fails:
        for key in ("first_day", "last_day", "DOA", "DOM"):
            if got.get(key) != EXP["dates"][key]:
                fails.append(f"{key}: {got.get(key)} vs {EXP['dates'][key]}")
            else:
                print(f"  OK {key}: {got[key]}")
        for c in EXP["numeric_checks"]:
            v = got.get(c["name"])
            if v is None:
                fails.append(f"{c['name']}: not produced")
            elif abs(v - c["expected"]) > c["tol"]:
                fails.append(f"{c['name']}: {v:.8g} vs {c['expected']}+-{c['tol']}")
            else:
                print(f"  OK {c['name']}: {v:.8g}")
    if fails:
        print("FAIL:", file=sys.stderr)
        for f in fails:
            print("  -", f, file=sys.stderr)
        return 2
    print("PASS: WOFOST demo_db_winterwheat reproduced the expected results.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
