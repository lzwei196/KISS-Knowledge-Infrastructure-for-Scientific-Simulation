#!/usr/bin/env python3
"""Run a small Landlab landscape-evolution model (20x20 RasterModelGrid, D8
FlowAccumulator with depression routing, FastscapeEroder stream-power erosion plus
uniform uplift, 50 steps of 1000 yr) and check expected.json.

Foundation case for the Landlab KI. The engine is the landlab package in the Python
interpreter that runs this script, so the engine check is the import: landlab not
importable -> exit 3. inputs/initial_topography.txt holds the 400 starting elevations
(one per node, Landlab node order), inputs/params.json the run parameters. Only the
middle node of the bottom edge is open; every core node must drain to it.
Exit 0 PASS, 2 checks failed, 3 landlab missing."""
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
    ap.add_argument("--landlab-bin", help="interpreter that carries landlab (informational: "
                    "this script must be run by that interpreter)")
    a = ap.parse_args()
    eng = a.landlab_bin or os.environ.get("LANDLAB_BIN") or sys.executable
    try:
        import importlib.metadata as md
        import numpy as np
        import landlab
        from landlab import RasterModelGrid
        from landlab.components import FlowAccumulator, FastscapeEroder
        from landlab.io import esri_ascii
    except ImportError as e:
        print(f"MISSING DEPENDENCY: landlab not importable from {sys.executable} ({e}); "
              f"engine hint: {eng}. NOT run.", file=sys.stderr)
        return 3
    print(f"  engine: landlab {md.version('landlab')} in {sys.executable}")

    run = Path(tempfile.mkdtemp(prefix="landlab_fastscape_"))
    cwd0 = os.getcwd()
    fails, got = [], {}
    try:
        shutil.copytree(HERE / "inputs", run, dirs_exist_ok=True)
        os.chdir(run)
        p = json.loads(Path("params.json").read_text())
        z0 = np.loadtxt("initial_topography.txt", dtype=float)
        grid = RasterModelGrid((p["nrows"], p["ncols"]), xy_spacing=p["dx_m"])
        z = grid.add_field("topographic__elevation", z0.copy(), at="node")
        grid.status_at_node[grid.perimeter_nodes] = grid.BC_NODE_IS_CLOSED
        outlet = int(grid.nodes_at_bottom_edge[p["outlet_bottom_edge_index"]])
        grid.status_at_node[outlet] = grid.BC_NODE_IS_FIXED_VALUE
        fa = FlowAccumulator(grid, flow_director="D8",
                             depression_finder="DepressionFinderAndRouter")
        sp = FastscapeEroder(grid, K_sp=p["K_sp"], m_sp=p["m_sp"], n_sp=p["n_sp"])
        dt = float(p["dt_yr"])
        for _ in range(int(p["n_steps"])):
            z[grid.core_nodes] += p["uplift_m_per_yr"] * dt
            fa.run_one_step()
            sp.run_one_step(dt)
        # Landlab's own writer produces the output file; the anchors are read back from it.
        with open("final_topography.asc", "w") as fp:
            esri_ascii.dump(grid, stream=fp, at="node", name="topographic__elevation")
        out = Path("final_topography.asc")
        if not out.is_file():
            fails.append("landlab did not write final_topography.asc")
        else:
            rows = [ln for ln in out.read_text().splitlines()
                    if ln.strip() and not ln.split()[0][0].isalpha()]  # skip the ESRI header
            zf = np.array([[float(v) for v in ln.split()] for ln in rows])
            print(f"  ran {p['n_steps']} steps; wrote final_topography.asc ({zf.shape[0]}x{zf.shape[1]})")
            got["asc_rows"] = float(zf.shape[0])
            got["asc_cols"] = float(zf.shape[1])
            core = zf[1:-1, 1:-1]
            got["z_max_core_m"] = float(core.max())
            got["z_mean_core_m"] = float(core.mean())
            got["z_min_core_m"] = float(core.min())
        da = grid.at_node["drainage_area"]
        got["n_core_nodes"] = float(grid.number_of_core_nodes)
        got["drainage_area_outlet_m2"] = float(da[outlet])
        got["drainage_area_max_m2"] = float(da.max())
        got["n_core_nodes_routed"] = float(
            (grid.at_node["flow__receiver_node"][grid.core_nodes] != grid.core_nodes).sum())
        got["mean_erosion_m"] = float(
            (z0[grid.core_nodes] + p["uplift_m_per_yr"] * dt * p["n_steps"]
             - z[grid.core_nodes]).mean())
        check(got, fails)
    finally:
        os.chdir(cwd0)
        shutil.rmtree(run, ignore_errors=True)

    if fails:
        print("FAIL:", file=sys.stderr)
        for f in fails:
            print("  -", f, file=sys.stderr)
        return 2
    print("PASS: Landlab fastscape_20x20 reproduced the expected results.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
