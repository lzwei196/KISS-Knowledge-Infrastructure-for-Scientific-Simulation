#!/usr/bin/env python3
"""Run pyswmm's bundled test model model_weir_setting.inp and check expected.json.

Foundation case for the SWMM KI. The engine is the pyswmm package (swmm-toolkit, EPA
SWMM 5.2.4) in the Python interpreter that runs this script, so the engine check is the
import: pyswmm not importable -> exit 3. inputs/model_weir_setting.inp is the unmodified
file pyswmm ships in pyswmm/tests/data/ (3 subcatchments, 4 junctions, 3 conduits, a
transverse weir, outfall J4, one rain gage with a 1 in SCS 24 h Type I storm, dynamic
wave routing at 1 s, 2015-11-01 14:00 to 2015-11-04 00:00).
Exit 0 PASS, 2 checks failed, 3 pyswmm missing."""
import argparse, json, os, re, shutil, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = json.loads((HERE / "expected.json").read_text())
INP = "model_weir_setting.inp"


def rpt_value(txt, pattern):
    m = re.search(pattern, txt)
    return float(m.group(1)) if m else None


def check(got, fails):
    dump = os.environ.get("REFERENCE_DUMP_JSON")
    if dump:
        Path(dump).write_text(json.dumps(got, indent=1))
    for c in EXP["numeric_checks"]:
        v = got.get(c["name"])
        if v is None or not abs(v - c["expected"]) <= c["tol"]:
            fails.append(f"{c['name']}: {v} vs {c['expected']} +/- {c['tol']}")
        else:
            print(f"  OK {c['name']}: {v:.8g}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--swmm-bin", help="interpreter that carries pyswmm (informational: "
                    "this script must be run by that interpreter)")
    a = ap.parse_args()
    eng = a.swmm_bin or os.environ.get("SWMM_BIN") or sys.executable
    try:
        import importlib.metadata as md
        import pyswmm
        from pyswmm import Simulation, Nodes, SystemStats
    except ImportError as e:
        print(f"MISSING DEPENDENCY: pyswmm not importable from {sys.executable} ({e}); "
              f"engine hint: {eng}. NOT run.", file=sys.stderr)
        return 3
    print(f"  engine: pyswmm {md.version('pyswmm')} + swmm-toolkit "
          f"{md.version('swmm-toolkit')} in {sys.executable}")

    run = Path(tempfile.mkdtemp(prefix="swmm_weir_setting_"))
    cwd0 = os.getcwd()
    fails, got = [], {}
    try:
        shutil.copy(HERE / "inputs" / INP, run / INP)
        os.chdir(run)
        with Simulation(INP, "model_weir_setting.rpt", "model_weir_setting.out") as sim:
            outfall = Nodes(sim)["J4"]
            n, peak = 0, 0.0
            for _ in sim:
                n += 1
                peak = max(peak, outfall.total_inflow)
            got["n_routing_steps"] = n
            got["J4_peak_flow_cfs"] = peak
            got["J4_total_inflow_cf"] = outfall.cumulative_inflow
            got["J4_mean_flow_cfs"] = outfall.outfall_statistics["average_flowrate"]
            ss = SystemStats(sim)
            got["routing_continuity_error_pct"] = ss.routing_stats["routing_error"]
            got["runoff_continuity_error_pct"] = ss.runoff_stats["routing_error"]
            got["total_rainfall_in"] = ss.runoff_stats["rainfall"]
            engine = sim.engine_version
        print(f"  ran SWMM engine {engine}: {n} routing steps")
        rpt = Path("model_weir_setting.rpt")
        if not rpt.is_file():
            fails.append("report file model_weir_setting.rpt missing")
        else:
            txt = rpt.read_text(errors="replace")
            if "Analysis begun on" not in txt or "Analysis ended on" not in txt:
                fails.append("report has no 'Analysis begun on' / 'Analysis ended on' lines")
            else:
                print("  OK report says: Analysis begun ... Analysis ended")
            if "ERROR" in txt:
                fails.append("report contains ERROR")
            got["rpt_flow_routing_continuity_error_pct"] = rpt_value(
                txt, r"Flow Routing Continuity[\s\S]*?Continuity Error \(%\) \.+\s+(-?[\d.]+)")
            got["rpt_J4_total_volume_Mgal"] = rpt_value(
                txt, r"\n\s+J4\s+[\d.]+\s+[\d.]+\s+[\d.]+\s+([\d.]+)")
        if not Path("model_weir_setting.out").is_file():
            fails.append("binary output model_weir_setting.out missing")
        check(got, fails)
    finally:
        os.chdir(cwd0)
        shutil.rmtree(run, ignore_errors=True)

    if fails:
        print("FAIL:", file=sys.stderr)
        for f in fails:
            print("  -", f, file=sys.stderr)
        return 2
    print("PASS: SWMM weir_setting reproduced the expected results.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
