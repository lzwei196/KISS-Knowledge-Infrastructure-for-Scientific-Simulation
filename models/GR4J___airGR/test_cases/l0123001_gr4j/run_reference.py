#!/usr/bin/env python3
"""Run airGR's GR4J on its bundled L0123001 catchment with Rscript and check expected.json.

Foundation case for the GR4J___airGR KI. The engine is Rscript from the lock's R environment
with the airGR package installed. inputs/gr4j_l0123001.R loads airGR's bundled dataset
L0123001 (Blue River at Nourlangie Rock, 360 km2, daily P/E/Q 1984-2012; part of the airGR
package, GPL-2) and runs the airGR documentation example: CreateInputsModel, CreateRunOptions
(default one-year warm-up), RunModel_GR4J with the documented parameter set
X1 = 257.238, X2 = 1.012, X3 = 88.235, X4 = 2.208 over 1990-01-01 .. 1991-12-31 (730 days),
then ErrorCrit_NSE against the observed discharge. The script prints key=value lines; this
runner compares them with expected.json.

Lookup: --gr4j-bin, $GR4J___AIRGR_BIN, $RSCRIPT_BIN, Rscript on PATH, then the lock's literal
default; the first candidate whose R can load airGR is used (a system R without airGR is not
the engine). The R environment's directories are prepended to PATH (Rscript needs
env/Lib/R/bin/x64 and env/Library/bin on Windows).
Exit 0 PASS, 2 checks failed, 3 Rscript with airGR missing.
"""
import argparse, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = json.loads((HERE / "expected.json").read_text())
_DEF = "KISSPATH_BINARIES/GR4J___airGR/env/Lib/R/bin/Rscript"
SCRIPT = "gr4j_l0123001.R"


def r_env(exe):
    """PATH additions for the conda R environment holding Rscript (the lock's probe_env)."""
    bindir = Path(exe).resolve().parent
    pre = [bindir / "x64", bindir]
    for p in bindir.parents:
        if (p / "Library" / "bin").is_dir() or (p / "lib" / "R").is_dir():
            pre += [p / "Library" / "bin", p / "Scripts", p / "bin", p]
            break
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join([str(d) for d in pre if d.is_dir()] + [env.get("PATH", "")])
    return env


def has_airgr(exe):
    """True when this Rscript can load the airGR package."""
    try:
        cp = subprocess.run([exe, "-e", "cat(requireNamespace('airGR', quietly = TRUE))"], env=r_env(exe),
                            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=180)
        return cp.returncode == 0 and "TRUE" in cp.stdout
    except (OSError, subprocess.SubprocessError):
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gr4j-bin", help="Rscript executable of the airGR R environment")
    a, _ = ap.parse_known_args()
    found = [str(Path(c).resolve()) for c in (a.gr4j_bin, os.environ.get("GR4J___AIRGR_BIN"),
             os.environ.get("RSCRIPT_BIN"), shutil.which("Rscript"), _DEF) if c and Path(c).is_file()]
    exe = next((c for c in found if has_airgr(c)), None)
    if not exe:
        what = f"Rscript found ({found[0]}) but it cannot load airGR" if found else "Rscript not found"
        print(f"MISSING DEPENDENCY: {what} (set GR4J___AIRGR_BIN or --gr4j-bin). NOT run.", file=sys.stderr)
        return 3
    print(f"  engine: {exe}")
    run = Path(tempfile.mkdtemp(prefix="gr4j_l0123001_"))
    fails, got = [], {}
    try:
        shutil.copy(HERE / "inputs" / SCRIPT, run / SCRIPT)
        cp = subprocess.run([exe, SCRIPT], cwd=run, env=r_env(exe), stdin=subprocess.DEVNULL,
                            capture_output=True, text=True, timeout=600)
        got["rc"] = cp.returncode
        for line in cp.stdout.splitlines():
            if "=" in line and " " not in line.strip():
                k, v = line.strip().split("=", 1)
                try:
                    got[k] = float(v)
                except ValueError:
                    got[k] = v
        if EXP["stdout_contains"] not in cp.stdout or cp.returncode != 0:
            fails.append(f"no '{EXP['stdout_contains']}' (rc={cp.returncode}): {(cp.stdout + cp.stderr)[-600:]}")
        else:
            print(f"  OK script says: {EXP['stdout_contains']} (airGR {got.get('airgr_version')})")
    finally:
        shutil.rmtree(run, ignore_errors=True)
    if not fails:
        if str(got.get("airgr_version")) != EXP["airgr_version"]:
            fails.append(f"airgr_version: {got.get('airgr_version')} vs {EXP['airgr_version']}")
        for c in EXP["numeric_checks"]:
            v = got.get(c["name"])
            if not isinstance(v, float):
                fails.append(f"{c['name']}: not printed by the R script")
            elif abs(v - c["expected"]) > c["tol"]:
                fails.append(f"{c['name']}: {v:.8g} vs {c['expected']}+-{c['tol']}")
            else:
                print(f"  OK {c['name']}: {v:.8g}")
    if fails:
        print("FAIL:", file=sys.stderr)
        for f in fails:
            print("  -", f, file=sys.stderr)
        return 2
    print("PASS: GR4J___airGR l0123001_gr4j reproduced the expected results.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
