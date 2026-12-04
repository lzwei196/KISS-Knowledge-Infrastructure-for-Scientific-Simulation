#!/usr/bin/env python3
"""Run OGGM's idealised constant-slope flowline glacier (no downloads) and check expected.json.

Foundation case for the OGGM KI. OGGM is a package KI: the engine is the `oggm` package inside
the interpreter that runs this script (the harness runs it with the workspace interpreter).
The set-up is the one OGGM's own numerics tests use (oggm/tests/funcs.py::dummy_constant_bed +
oggm/tests/test_numerics.py::test_constant_bed): a rectangular bed falling linearly from 3000 m
to 1000 m over 200 grid points of 100 m, 3-pixel-wide, a LinearMassBalance with the ELA at
2600 m, and the FluxBasedModel run from an ice-free state for 500 years with a fixed 10-day
time step. cfg.initialize_minimal() is used, so nothing is downloaded or written to the home
directory. inputs/idealised_bed.json carries the set-up parameters.
Exit 0 PASS, 2 checks failed, 3 oggm package missing.
"""
import argparse, json, os, shutil, sys, tempfile
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
EXP = json.loads((HERE / "expected.json").read_text())
BED = "idealised_bed.json"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--oggm-bin", help="ignored: package KI, the interpreter running this script is the engine")
    ap.parse_known_args()
    try:
        import importlib.metadata as md
        import oggm
        from oggm import cfg
        from oggm.core.flowline import FluxBasedModel, RectangularBedFlowline
        from oggm.core.massbalance import LinearMassBalance
    except ImportError as e:
        print(f"MISSING DEPENDENCY: oggm package not importable ({e}). NOT run.", file=sys.stderr)
        return 3
    print(f"  engine: oggm {md.version('oggm')} in {sys.executable}")
    run = Path(tempfile.mkdtemp(prefix="oggm_idealised_"))
    fails, got = [], {}
    try:
        shutil.copy(HERE / "inputs" / BED, run / BED)
        os.chdir(run)
        P = json.loads((run / BED).read_text())
        cfg.initialize_minimal(logging_level="CRITICAL")
        got["glen_a"] = float(cfg.PARAMS["glen_a"])
        # oggm/tests/funcs.py::dummy_constant_bed (Flowline builds its own line when line=None)
        surface_h = np.linspace(P["hmax_m"], P["hmin_m"], P["nx"])
        widths = np.full(P["nx"], float(P["width_pixels"]))
        fls = [RectangularBedFlowline(None, 1.0, P["map_dx_m"], surface_h, surface_h.copy(), widths)]
        mb = LinearMassBalance(P["ela_m"], grad=P["mb_gradient_mm_m"])
        model = FluxBasedModel(fls, mb_model=mb, y0=0.0, glen_a=got["glen_a"], fs=P["fs"],
                               fixed_dt=P["fixed_dt_days"] * cfg.SEC_IN_DAY)
        for y in P["checkpoint_years"]:
            model.run_until(y)
        fl = model.fls[-1]
        got["final_year"] = float(model.yr)
        got["length_m"] = float(fl.length_m)
        got["area_km2"] = float(fl.area_km2)
        got["volume_km3"] = float(fl.volume_km3)
        got["max_thickness_m"] = float(fl.thick.max())
        got["specific_mb_mm_we"] = float(mb.get_specific_mb(fls=model.fls))
        print(f"  ran FluxBasedModel to year {got['final_year']:g} (nx={P['nx']}, dt={P['fixed_dt_days']} d)")
    except Exception as e:  # engine failure is a FAIL, never a fake pass
        fails.append(f"oggm run failed: {type(e).__name__}: {e}")
    finally:
        os.chdir(HERE)
        shutil.rmtree(run, ignore_errors=True)
    if not fails:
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
    print("PASS: OGGM idealised_constant_bed reproduced the expected results.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
