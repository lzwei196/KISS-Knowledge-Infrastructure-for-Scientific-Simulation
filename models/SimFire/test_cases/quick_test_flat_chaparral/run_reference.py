#!/usr/bin/env python3
"""Run SimFire's procedural quick-test fire through the KI's own run_simfire.py and check expected.json.

Foundation case for the SimFire KI. SimFire is a package KI: the engine is the `simfire`
package inside the interpreter that runs this script (the harness runs it with the workspace
interpreter), so --simfire-bin is accepted and ignored.
inputs/quick_test_config.yml is the config that tools/run_simfire.py --quick-test generates
(generate_quick_test_config): flat functional terrain, chaparral fuel (seed 42), simple wind
7 mph toward 90 deg, ignition at pixel (25, 25), a 50 x 50 grid of 50 ft pixels, 30 minutes of
simulated time, headless. Nothing is downloaded. The script copies it to a fresh temp dir, sets
simulation.sf_home to a folder inside that dir, runs `tools/run_simfire.py --config ...` (the KI
tool, found next to this case as ki/tools when the case sits in ki/test_cases/<case>) with stdin
closed, and reads the final fire map and the statistics the tool writes.
Exit 0 PASS, 2 checks failed, 3 simfire package missing.
"""
import argparse, hashlib, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = json.loads((HERE / "expected.json").read_text(encoding="utf-8"))
RUN_TOOL = HERE.parents[1] / "tools" / "run_simfire.py"
CFG = "quick_test_config.yml"
SF_HOME_LINE = 'sf_home: "{sf_home}"'


def fire_map_summary(fire_map):
    """Counts, burned-area extent and centroid, plus a sha256 of the map as C-order uint8 bytes."""
    import numpy as np
    m = np.ascontiguousarray(np.asarray(fire_map).astype(np.uint8))
    out = {"fire_map_sha256": hashlib.sha256(m.tobytes()).hexdigest()}
    rows, cols = np.nonzero(m > 0)  # burning or burned
    out["fire_rows_min"], out["fire_rows_max"] = float(rows.min()), float(rows.max())
    out["fire_cols_min"], out["fire_cols_max"] = float(cols.min()), float(cols.max())
    out["fire_centroid_row"], out["fire_centroid_col"] = float(rows.mean()), float(cols.mean())
    out["fire_map_sum"] = float(m.sum())
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--simfire-bin", help="ignored: package KI, the interpreter running this script is the engine")
    ap.parse_known_args()
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")  # simfire imports pygame
    try:
        import importlib.metadata as md
        import numpy as np
        import simfire  # noqa: F401
        from simfire.sim.simulation import FireSimulation  # noqa: F401
    except ImportError as e:
        print(f"MISSING DEPENDENCY: simfire package not importable ({e}). NOT run.", file=sys.stderr)
        return 3
    print(f"  engine: simfire {md.version('simfire')} in {sys.executable}")
    if not RUN_TOOL.is_file():
        print(f"FAIL: KI tool tools/run_simfire.py not found next to this case ({RUN_TOOL})", file=sys.stderr)
        return 2
    run = Path(tempfile.mkdtemp(prefix="simfire_quick_"))
    fails, got, sha = [], {}, None
    try:
        text = (HERE / "inputs" / CFG).read_text(encoding="utf-8")
        if text.count(SF_HOME_LINE) != 1:
            raise RuntimeError(f"inputs/{CFG} must hold exactly one line {SF_HOME_LINE}")
        # forward slashes: a Windows path in a double-quoted YAML scalar is an escape error
        sf_home = (run / ".simfire").as_posix()
        (run / CFG).write_text(text.replace(SF_HOME_LINE, f'sf_home: "{sf_home}"'), encoding="utf-8")
        out = run / "simfire_output"
        env = dict(os.environ, SDL_VIDEODRIVER="dummy", PYTHONUTF8="1", PYTHONWARNINGS="ignore",
                   TMPDIR=str(run), TEMP=str(run), TMP=str(run))
        cmd = [sys.executable, str(RUN_TOOL), "--config", str(run / CFG), "--runtime", "30m",
               "--headless", "--output-dir", str(out)]
        cp = subprocess.run(cmd, cwd=run, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=1800, env=env)
        print(f"  ran KI tools/run_simfire.py --config {CFG} --runtime 30m --headless: rc={cp.returncode}")
        stats_p, map_p = out / "simulation_stats.json", out / "fire_map_final.npy"
        if cp.returncode != 0 or not stats_p.is_file() or not map_p.is_file():
            raise RuntimeError(f"run_simfire.py rc={cp.returncode}: {(cp.stderr or cp.stdout)[-800:]}")
        stats = json.loads(stats_p.read_text(encoding="utf-8"))
        fire_map = np.load(str(map_p))
        for k in ("total_pixels", "burned_pixels", "burning_pixels", "unburned_pixels",
                  "burned_fraction", "burned_area_acres", "burned_area_ha", "pixel_scale_ft"):
            got[k] = float(stats[k])
        got["grid_rows"], got["grid_cols"] = (float(n) for n in stats["grid_shape"])
        # the saved map must agree with the tool's own counts
        got["map_matches_stats"] = float(int((fire_map == 2).sum()) == stats["burned_pixels"]
                                         and int((fire_map == 1).sum()) == stats["burning_pixels"]
                                         and int((fire_map == 0).sum()) == stats["unburned_pixels"])
        summ = fire_map_summary(fire_map)
        sha = summ.pop("fire_map_sha256")
        got.update(summ)
        print(f"  burned={stats['burned_pixels']} burning={stats['burning_pixels']} "
              f"fraction={stats['burned_fraction']} fire_map sha256={sha}")
    except Exception as e:  # engine failure is a FAIL, never a fake pass
        fails.append(f"simfire run failed: {type(e).__name__}: {e}")
    finally:
        os.chdir(HERE)
        shutil.rmtree(run, ignore_errors=True)
    if not fails:
        for c in EXP["numeric_checks"]:
            v = got.get(c["name"])
            if v is None:
                fails.append(f"{c['name']}: not produced")
            elif abs(v - c["expected"]) > c["tol"]:
                fails.append(f"{c['name']}: {v:.10g} vs {c['expected']}+-{c['tol']}")
            else:
                print(f"  OK {c['name']}: {v:.10g}")
        # the recorded map is bit-identical run to run on the lock build; another CPU's numpy
        # math dispatch may move a last bit, so a hash mismatch alone is a note (the bands decide)
        want = EXP.get("fire_map_sha256")
        if want and sha == want:
            print(f"  OK fire_map_sha256: {sha} (bit-identical to the recorded map)")
        elif want:
            print(f"  NOTE fire_map_sha256: {sha} differs from the recorded {want}; "
                  "the numeric bands above decide the result")
    if fails:
        print("FAIL:", file=sys.stderr)
        for f in fails:
            print("  -", f, file=sys.stderr)
        return 2
    print("PASS: SimFire quick_test_flat_chaparral reproduced the expected results.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
