#!/usr/bin/env python3
"""Run the official OpenFOAM cavity tutorial in a clean dir and check expected.json.

Foundation case for the OpenFOAM KI. Steps are what OpenFOAM's own
bin/foamRunTutorials does for a tutorial without an Allrun script:
`blockMesh`, then the application named in controlDict (`foamRun`,
solver module incompressibleFluid). foamRun is run through the KI's own
tools/run_openfoam.py; the fields are read with the KI's own
tools/parse_openfoam_output.py. Exit 0 PASS, 2 checks failed, 3 engine missing.

OpenFOAM lookup (the engine needs its etc/bashrc environment):
--foam-bashrc -> $OPENFOAM_BASHRC -> --openfoam-bin / $OPENFOAM_BIN (foamRun;
etc/bashrc is three levels up) -> $WM_PROJECT_DIR/etc/bashrc (env already
sourced) -> dir of `which foamRun` (../../../etc/bashrc) -> the default engine
(server build on Linux; on Windows the OpenFOAM lock's blueCFD-Core foamRun.exe).
On Windows the KI run tool's build_env gives the environment blueCFD-Core's
setvars_OF12.bat sets (no bash), and blockMesh.exe/foamRun.exe run with it.
"""
import argparse, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = json.loads((HERE / "expected.json").read_text())
# an engine variant (expected.json engine_variants) must also stay this close to the main (OpenFOAM-dev) values
REL_TOL_DEV = EXP.get("engine_variant_max_rel_deviation", 0.01)
TOOLS = HERE.parents[1] / "tools"
RUN_TOOL = TOOLS / "run_openfoam.py"
PARSE_TOOL = TOOLS / "parse_openfoam_output.py"
_DEF = "KISSPATH_INTERNAL_NOT_SHIPPED/auto_dissect/_work/OpenFOAM/source/repo/etc/bashrc"
# the Windows lock product (blueCFD-Core 2024-1 = OpenFOAM 12); its etc/bashrc is <tree>/OpenFOAM-12/etc/bashrc
_DEF_BIN = "KISSPATH_BINARIES/OpenFOAM/blueCFD-Core-2024-1/OpenFOAM-12/platforms/mingw_w64Gcc122DPInt32Opt/bin/foamRun.exe"
sys.path.insert(0, str(TOOLS))
from run_openfoam import build_env  # noqa: E402  the KI's own (Windows-aware) etc/bashrc sourcing


def bashrc_of_binary(binary):
    """<root>/platforms/<arch>/bin/foamRun[.exe] -> <root>/etc/bashrc, or None."""
    if not binary:
        return None
    parents = Path(binary).resolve().parents
    return str(parents[3] / "etc" / "bashrc") if len(parents) > 3 else None


def env_has_engine(bashrc):
    """Windows: the KI run tool's environment for this bashrc; both programs must then be on PATH."""
    env = build_env(bashrc)
    return bool(shutil.which("foamRun", path=env.get("PATH")) and shutil.which("blockMesh", path=env.get("PATH")))


def engine_variant(version):
    """expected.json engine_variants entry for this OpenFOAM version (WM_PROJECT_VERSION), or None.

    The main values were recorded with OpenFOAM-dev on Linux; OpenFOAM 12 (the Windows lock's
    blueCFD-Core 2024-1) solves the same unmodified tutorial a few tenths of a percent differently.
    """
    for variant in EXP.get("engine_variants", []):
        if version and variant.get("when", {}).get("WM_PROJECT_VERSION") == version:
            return variant
    return None


def find_bashrc(arg, arg_bin=None):
    cands = [arg, os.environ.get("OPENFOAM_BASHRC"), bashrc_of_binary(arg_bin),
             bashrc_of_binary(os.environ.get("OPENFOAM_BIN"))]
    if os.environ.get("WM_PROJECT_DIR"):
        cands.append(os.path.join(os.environ["WM_PROJECT_DIR"], "etc", "bashrc"))
    fr = shutil.which("foamRun")
    if fr:  # <root>/platforms/<arch>/bin/foamRun
        cands.append(bashrc_of_binary(fr))
    cands.append(bashrc_of_binary(_DEF_BIN) if os.name == "nt" else _DEF)
    for c in cands:
        if not c or not Path(c).is_file():
            continue
        if os.name == "nt":
            if env_has_engine(c):
                return c
            continue
        cp = subprocess.run(["bash", "-c", f'source "{c}" >/dev/null 2>&1; '
                             "command -v foamRun && command -v blockMesh"],
                            capture_output=True, text=True, timeout=60)
        if cp.returncode == 0 and cp.stdout.count("\n") >= 2:
            return c
    return None


def count_cells(field_file):
    """Own check of the cell count: the number after 'internalField nonuniform'."""
    lines = Path(field_file).read_text().splitlines()
    for i, l in enumerate(lines):
        if l.startswith("internalField") and "nonuniform" in l:
            return int(lines[i + 1].strip())
    return -1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--foam-bashrc")
    ap.add_argument("--openfoam-bin", help="foamRun executable; etc/bashrc is taken three levels up")
    a = ap.parse_args()
    bashrc = find_bashrc(a.foam_bashrc, a.openfoam_bin)
    if not bashrc:
        print("MISSING DEPENDENCY: OpenFOAM etc/bashrc giving foamRun + blockMesh not found "
              "(set OPENFOAM_BASHRC/--foam-bashrc or OPENFOAM_BIN/--openfoam-bin). NOT run.", file=sys.stderr)
        return 3
    print(f"  OpenFOAM env: {bashrc}")

    tmp = Path(tempfile.mkdtemp(prefix="of_cavity_"))
    case = tmp / "cavity"
    shutil.copytree(HERE / "inputs", case)
    fails, got = [], {}
    try:
        # 1) blockMesh (no KI tool can run blockMesh on an existing blockMeshDict; see README)
        if os.name == "nt":   # the sourced environment from the KI run tool; blockMesh.exe run directly
            env = build_env(bashrc)
            with open(case / "log.blockMesh", "wb") as log:
                cp = subprocess.run([shutil.which("blockMesh", path=env.get("PATH")) or "blockMesh"],
                                    cwd=case, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=300)
        else:
            cp = subprocess.run(["bash", "-c", f'source "{bashrc}" && blockMesh > log.blockMesh 2>&1'],
                                cwd=case, timeout=300)
        bm_log = (case / "log.blockMesh").read_text()
        if cp.returncode != 0 or not bm_log.rstrip().endswith("End"):
            fails.append(f"blockMesh failed (rc={cp.returncode}): {bm_log[-400:]}")
        else:
            print("  ran blockMesh")

        # 2) foamRun through the KI run tool
        if not fails:
            res_json = tmp / "run_result.json"
            cp = subprocess.run([sys.executable, str(RUN_TOOL), "--case-dir", str(case),
                                 "--solver", "incompressibleFluid", "--np", "1",
                                 "--foam-bashrc", bashrc, "--output", str(res_json)],
                                cwd=tmp, capture_output=True, text=True, timeout=1200)
            if cp.returncode != 0 or not res_json.is_file():
                fails.append(f"run_openfoam.py failed (rc={cp.returncode}): {cp.stdout[-400:]}{cp.stderr[-400:]}")
            else:
                run = json.loads(res_json.read_text())
                ex = run.get("execution", {})
                if run.get("status") != "success" or ex.get("returncode") != 0:
                    fails.append(f"foamRun failed: {run.get('errors')}")
                elif not ex.get("stdout_tail", "").rstrip().endswith("End"):
                    fails.append("foamRun log does not end with 'End'")
                else:
                    print("  ran foamRun (KI tools/run_openfoam.py): rc=0, log ends with 'End'")
                    got["courant_max"] = run["courant"]["max"]
                    bad = {v: r["final"] for v, r in run["residuals"].items() if r["final"] > 1e-3}
                    if bad or not run["residuals"]:
                        fails.append(f"final residuals not converged: {bad}")
                    else:
                        print(f"  OK final residuals all < 1e-3 ({', '.join(sorted(run['residuals']))})")

        # 3) read fields with the KI parse tool
        if not fails:
            cp = subprocess.run([sys.executable, str(PARSE_TOOL), "--case-dir", str(case),
                                 "--extract-fields", "U,p,k,epsilon,nut"],
                                cwd=tmp, capture_output=True, text=True, timeout=300)
            par = json.loads(cp.stdout)
            fs = par["field_statistics"]
            last = {f: s[-1] for f, s in fs.items()}
            if any(v["time"] != 10.0 for v in last.values()):
                fails.append(f"last output time is not 10: {[v['time'] for v in last.values()]}")
            got.update({
                "n_output_times": par["n_output_times"],
                "n_cells": count_cells(case / "10" / "U"),
                "U_mag_mean": last["U"]["magnitude_mean"],
                "U_mag_max": last["U"]["magnitude_max"],
                "p_mean": last["p"]["mean"], "p_min": last["p"]["min"], "p_max": last["p"]["max"],
                "k_mean": last["k"]["mean"], "k_max": last["k"]["max"],
                "epsilon_mean": last["epsilon"]["mean"],
                "nut_mean": last["nut"]["mean"],
            })
            print("  observed: " + json.dumps(got, sort_keys=True))
            variant = engine_variant(build_env(bashrc).get("WM_PROJECT_VERSION"))
            if variant:
                print(f"  expected values for {variant['engine']} (recorded {variant['recorded_on']}); "
                      f"the {EXP['engine_version']} values must agree within {REL_TOL_DEV:.0%}")
            for c in EXP["numeric_checks"]:
                v = got.get(c["name"])
                want = variant["expected"].get(c["name"], c["expected"]) if variant else c["expected"]
                if v is None or abs(v - want) > c["tol"]:
                    fails.append(f"{c['name']}: {v} vs {want}+-{c['tol']}")
                elif variant and abs(v - c["expected"]) > REL_TOL_DEV * abs(c["expected"]):
                    fails.append(f"{c['name']}: {v} is more than {REL_TOL_DEV:.0%} from the "
                                 f"{EXP['engine_version']} value {c['expected']}")
                else:
                    print(f"  OK {c['name']}: {v:.6g}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    if fails:
        print("FAIL:", file=sys.stderr)
        for f in fails:
            print("  -", f, file=sys.stderr)
        return 2
    print("PASS: OpenFOAM cavity reproduced the expected results.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
