#!/usr/bin/env python3
"""Build a small MODFLOW 6 model with FloPy, run mf6, read heads and budget, check expected.json.

Foundation case for the FloPy KI. FloPy is a package KI (the `flopy` package in the interpreter
that runs this script) whose lock also installs the MODFLOW 6 distribution; the mf6 executable
is the engine that computes. Model (inputs/model.json): one confined layer, 10 x 10 cells of
100 m, K = 10 m/d, constant heads 12 m along the west column and 8 m along the east column, one
well pumping 500 m3/d at the centre cell (row 5, column 5), one steady-state stress period.
Anchors: heads at three cells, head range, the well and CHD budget terms and the percent
discrepancy from the listing file, plus mf6's "Normal termination" line.

mf6 lookup: --mf6-bin, $MF6_BIN, `mf6` on PATH, then an mf6 executable under the "binaries"
directory beside the interpreter's workspace (Path(sys.executable).parents[2] / "binaries",
the KISS workspace layout), then the lock's literal default path.
Exit 0 PASS, 2 checks failed, 3 flopy package or mf6 executable missing.
"""
import argparse, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
EXP = json.loads((HERE / "expected.json").read_text())
_DEF = "KISSPATH_BINARIES/FloPy/mf6/mf6.6.3_win64/bin/mf6"
MODEL = "model.json"


def find_mf6(cli):
    for c in (cli, os.environ.get("MF6_BIN"), shutil.which("mf6")):
        if c and Path(c).is_file():
            return str(Path(c).resolve())
    try:
        bins = Path(sys.executable).resolve().parents[2] / "binaries"
        if bins.is_dir():
            for p in sorted(bins.rglob("mf6*")):
                if p.is_file() and p.name.lower() in ("mf6", "mf6.exe"):
                    return str(p)
    except IndexError:
        pass
    return _DEF if Path(_DEF).is_file() else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mf6-bin", help="MODFLOW 6 executable (default: $MF6_BIN, PATH, workspace binaries/)")
    a, _ = ap.parse_known_args()
    try:
        import flopy
    except ImportError as e:
        print(f"MISSING DEPENDENCY: flopy package not importable ({e}). NOT run.", file=sys.stderr)
        return 3
    mf6 = find_mf6(a.mf6_bin)
    if not mf6:
        print("MISSING DEPENDENCY: mf6 executable not found (set MF6_BIN or --mf6-bin). NOT run.", file=sys.stderr)
        return 3
    print(f"  engine: flopy {flopy.__version__}, mf6 at {mf6}")
    run = Path(tempfile.mkdtemp(prefix="flopy_chdwell_"))
    fails, got = [], {}
    try:
        shutil.copy(HERE / "inputs" / MODEL, run / MODEL)
        os.chdir(run)
        M = json.loads((run / MODEL).read_text())
        name = M["name"]
        nrow, ncol = M["nrow"], M["ncol"]
        sim = flopy.mf6.MFSimulation(sim_name=name, sim_ws=str(run), exe_name=mf6, version="mf6")
        flopy.mf6.ModflowTdis(sim, time_units="DAYS", nper=1, perioddata=[(1.0, 1, 1.0)])
        flopy.mf6.ModflowIms(sim, print_option="SUMMARY", complexity="SIMPLE", linear_acceleration="CG",
                             outer_dvclose=M["dvclose"], inner_dvclose=M["dvclose"])
        gwf = flopy.mf6.ModflowGwf(sim, modelname=name, save_flows=True)
        flopy.mf6.ModflowGwfdis(gwf, nlay=1, nrow=nrow, ncol=ncol, delr=M["delr_m"], delc=M["delc_m"],
                                top=M["top_m"], botm=M["botm_m"])
        flopy.mf6.ModflowGwfic(gwf, strt=M["strt_m"])
        flopy.mf6.ModflowGwfnpf(gwf, icelltype=0, k=M["k_m_d"], save_specific_discharge=True)
        chd = [[(0, i, 0), M["chd_west_m"]] for i in range(nrow)] + \
              [[(0, i, ncol - 1), M["chd_east_m"]] for i in range(nrow)]
        flopy.mf6.ModflowGwfchd(gwf, stress_period_data=chd)
        wr, wc = M["well_row"], M["well_col"]
        flopy.mf6.ModflowGwfwel(gwf, stress_period_data=[[(0, wr, wc), M["well_q_m3_d"]]])
        flopy.mf6.ModflowGwfoc(gwf, head_filerecord=f"{name}.hds", budget_filerecord=f"{name}.cbc",
                               saverecord=[("HEAD", "ALL"), ("BUDGET", "ALL")], printrecord=[("BUDGET", "ALL")])
        sim.write_simulation(silent=True)
        # run mf6 ourselves: cwd = the temp dir, no stdin, bounded time
        cp = subprocess.run([mf6], cwd=run, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300)
        got["mf6_rc"] = cp.returncode
        got["normal_termination"] = "Normal termination of simulation" in cp.stdout
        if not got["normal_termination"]:
            fails.append(f"mf6 did not report normal termination (rc={cp.returncode}): {cp.stdout[-400:]}")
        else:
            print("  OK mf6 says: Normal termination of simulation")
            hds = flopy.utils.HeadFile(str(run / f"{name}.hds")).get_data()
            got["head_well_cell_m"] = float(hds[0, wr, wc])
            got["head_r1_c6_m"] = float(hds[0, 0, 5])
            got["head_r10_c3_m"] = float(hds[0, 9, 2])
            got["head_min_m"] = float(hds.min())
            got["head_max_m"] = float(hds.max())
            got["n_cells"] = int(hds.size)
            inc, _cum = flopy.utils.Mf6ListBudget(str(run / f"{name}.lst")).get_budget()
            got["wel_out_m3_d"] = float(inc["WEL_OUT"][-1])
            got["chd_in_m3_d"] = float(inc["CHD_IN"][-1])
            got["chd_out_m3_d"] = float(inc["CHD_OUT"][-1])
            got["percent_discrepancy"] = float(inc["PERCENT_DISCREPANCY"][-1])
    except Exception as e:  # engine failure is a FAIL, never a fake pass
        fails.append(f"flopy/mf6 run failed: {type(e).__name__}: {e}")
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
    print("PASS: FloPy chd_well_10x10 reproduced the expected results.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
