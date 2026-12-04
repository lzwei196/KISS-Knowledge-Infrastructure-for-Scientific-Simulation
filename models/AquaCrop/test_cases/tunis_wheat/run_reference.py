#!/usr/bin/env python3
"""Run one AquaCrop-OSPy wheat season on the package's bundled Tunis climate and check expected.json.

Foundation case for the AquaCrop KI. AquaCrop is a package KI: the engine is the `aquacrop`
package inside the interpreter that runs this script (the harness runs it with the workspace
interpreter). inputs/tunis_climate.txt is the unmodified file aquacrop ships as
aquacrop/data/tunis_climate.txt (Tunis daily weather 1979-2002).

Season: wheat planted 1979-10-01 on a SandyLoam profile at field capacity, soil-moisture
threshold irrigation (70 % TAW), simulated 1979-10-01 .. 1980-05-31 (one season, 244 days).
Exit 0 PASS, 2 checks failed, 3 aquacrop package missing.
"""
import argparse, json, os, shutil, sys, tempfile, warnings
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = json.loads((HERE / "expected.json").read_text())
WEATHER = "tunis_climate.txt"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--aquacrop-bin", help="ignored: package KI, the interpreter running this script is the engine")
    ap.parse_known_args()
    try:
        import importlib.metadata as md
        from aquacrop import AquaCropModel, Crop, InitialWaterContent, IrrigationManagement, Soil
        from aquacrop.utils import prepare_weather
    except ImportError as e:
        print(f"MISSING DEPENDENCY: aquacrop package not importable ({e}). NOT run.", file=sys.stderr)
        return 3
    print(f"  engine: aquacrop {md.version('aquacrop')} in {sys.executable}")
    warnings.filterwarnings("ignore")
    S = EXP["simulation"]
    run = Path(tempfile.mkdtemp(prefix="aquacrop_tunis_"))
    fails, got = [], {}
    try:
        shutil.copy(HERE / "inputs" / WEATHER, run / WEATHER)
        os.chdir(run)
        wdf = prepare_weather(str(run / WEATHER))
        got["weather_rows"] = len(wdf)
        model = AquaCropModel(
            sim_start_time=S["sim_start"], sim_end_time=S["sim_end"], weather_df=wdf,
            soil=Soil(soil_type=S["soil"]), crop=Crop(S["crop"], planting_date=S["planting_date"]),
            initial_water_content=InitialWaterContent(value=[S["initial_water_content"]]),
            irrigation_management=IrrigationManagement(irrigation_method=1, SMT=[S["smt_pct"]] * 4))
        model.run_model(till_termination=True)
        res = model.get_simulation_results()
        growth = model.get_crop_growth()
        flux = model.get_water_flux()
        if res is False or len(res) != 1:
            fails.append("model did not finish a season (get_simulation_results empty)")
        else:
            row = res.iloc[0]
            got["harvest_date"] = str(row["Harvest Date (YYYY/MM/DD)"])[:10]
            got["harvest_step"] = int(row["Harvest Date (Step)"])
            got["dry_yield_t_ha"] = float(row["Dry yield (tonne/ha)"])
            got["fresh_yield_t_ha"] = float(row["Fresh yield (tonne/ha)"])
            got["yield_potential_t_ha"] = float(row["Yield potential (tonne/ha)"])
            got["seasonal_irrigation_mm"] = float(row["Seasonal irrigation (mm)"])
            got["n_days"] = len(growth)
            got["biomass_max"] = float(growth["biomass"].max())
            got["canopy_cover_max"] = float(growth["canopy_cover"].max())
            got["transpiration_total_mm"] = float(flux["Tr"].sum())
            got["irrigation_days"] = int((flux["IrrDay"] > 0).sum())
            print(f"  ran one {S['crop']} season: harvest {got['harvest_date']} (step {got['harvest_step']})")
    except Exception as e:  # engine failure is a FAIL, never a fake pass
        fails.append(f"aquacrop run failed: {type(e).__name__}: {e}")
    finally:
        os.chdir(HERE)
        shutil.rmtree(run, ignore_errors=True)
    if not fails:
        if got.get("harvest_date") != EXP["harvest_date"]:
            fails.append(f"harvest_date: {got.get('harvest_date')} vs {EXP['harvest_date']}")
        else:
            print(f"  OK harvest_date: {got['harvest_date']}")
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
    print("PASS: AquaCrop tunis_wheat reproduced the expected results.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
