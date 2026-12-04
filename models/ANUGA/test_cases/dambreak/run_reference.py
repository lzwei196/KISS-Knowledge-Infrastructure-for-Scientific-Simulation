#!/usr/bin/env python3
"""Run a small ANUGA dam-break (20 m x 10 m flat basin, rectangular_cross mesh of 800
triangles, 2 m of water behind x = 5 m over 0.5 m elsewhere, reflective walls, 5 s of
simulation in 0.5 s yield steps) and check expected.json.

Foundation case for the ANUGA KI. The engine is the anuga package in the Python
interpreter that runs this script, so the engine check is the import: anuga not
importable -> exit 3. inputs/dambreak.json holds the set-up parameters. Single process,
no MPI (anuga prints a warning that mpi4py is missing; that is expected). The .sww file
ANUGA writes gives the mesh and timestep counts; the final stage/momentum fields give the
water volume (must be conserved), the maximum depth and the maximum speed.
Exit 0 PASS, 2 checks failed, 3 anuga missing."""
import argparse, json, os, shutil, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = json.loads((HERE / "expected.json").read_text())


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
    ap.add_argument("--anuga-bin", help="interpreter that carries anuga (informational: "
                    "this script must be run by that interpreter)")
    a = ap.parse_args()
    eng = a.anuga_bin or os.environ.get("ANUGA_BIN") or sys.executable
    try:
        import numpy as np
        import anuga
        from anuga import Domain
    except ImportError as e:
        print(f"MISSING DEPENDENCY: anuga not importable from {sys.executable} ({e}); "
              f"engine hint: {eng}. NOT run.", file=sys.stderr)
        return 3
    print(f"  engine: anuga {anuga.__version__} in {sys.executable}")

    run = Path(tempfile.mkdtemp(prefix="anuga_dambreak_"))
    cwd0 = os.getcwd()
    fails, got = [], {}
    try:
        shutil.copytree(HERE / "inputs", run, dirs_exist_ok=True)
        os.chdir(run)
        p = json.loads(Path("dambreak.json").read_text())
        points, vertices, boundary = anuga.rectangular_cross(
            int(p["nx"]), int(p["ny"]), len1=float(p["len1_m"]), len2=float(p["len2_m"]))
        domain = Domain(points, vertices, boundary)
        domain.set_name("dambreak")
        domain.set_datadir(".")
        domain.set_store(True)
        domain.set_quantity("elevation", float(p["elevation_m"]))
        domain.set_quantity("friction", float(p["manning_n"]))
        dam_x, hi, lo = float(p["dam_x_m"]), float(p["stage_left_m"]), float(p["stage_right_m"])
        domain.set_quantity("stage", lambda x, y: np.where(x < dam_x, hi, lo))
        wall = anuga.Reflective_boundary(domain)
        domain.set_boundary({"left": wall, "right": wall, "top": wall, "bottom": wall})
        n_yields = 0
        for _ in domain.evolve(yieldstep=float(p["yieldstep_s"]), finaltime=float(p["finaltime_s"])):
            n_yields += 1
        print(f"  ran to t = {domain.get_time()} s in {n_yields} yield steps on "
              f"{domain.number_of_triangles} triangles")
        got["n_triangles"] = float(domain.number_of_triangles)
        got["n_yield_steps"] = float(n_yields)
        got["final_time_s"] = float(domain.get_time())
        stage = domain.get_quantity("stage")
        got["water_volume_m3"] = float(domain.get_water_volume())
        d = (stage.get_values(location="centroids")
             - domain.get_quantity("elevation").get_values(location="centroids"))
        xm = domain.get_quantity("xmomentum").get_values(location="centroids")
        ym = domain.get_quantity("ymomentum").get_values(location="centroids")
        wet = d > 1e-6
        speed = np.zeros_like(d)
        speed[wet] = np.hypot(xm[wet], ym[wet]) / d[wet]
        got["max_depth_m"] = float(d.max())
        got["min_depth_m"] = float(d.min())
        got["max_speed_m_per_s"] = float(speed.max())
        sww = Path("dambreak.sww")
        if not sww.is_file():
            fails.append("anuga did not write dambreak.sww")
        else:
            try:
                import netCDF4  # an anuga dependency; used only to read the engine's own output
                with netCDF4.Dataset(str(sww)) as ds:
                    got["sww_timesteps"] = float(len(ds.dimensions["number_of_timesteps"]))
                    got["sww_volumes"] = float(len(ds.dimensions["number_of_volumes"]))
                    got["sww_final_stage_max_m"] = float(np.asarray(ds["stage"][-1]).max())
                print(f"  OK dambreak.sww has {int(got['sww_timesteps'])} timesteps and "
                      f"{int(got['sww_volumes'])} triangles")
            except ImportError:
                print("  note: netCDF4 not importable; sww checks skipped")
        check(got, fails)
    finally:
        os.chdir(cwd0)
        shutil.rmtree(run, ignore_errors=True)

    if fails:
        print("FAIL:", file=sys.stderr)
        for f in fails:
            print("  -", f, file=sys.stderr)
        return 2
    print("PASS: ANUGA dambreak reproduced the expected results.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
