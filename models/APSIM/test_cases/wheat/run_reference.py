#!/usr/bin/env python3
"""Run the official APSIM Next Generation example Examples/Wheat.apsimx (continuous wheat at Dalby,
Queensland, 1900-2000, daily Clock, SoilWater/Nutrient, sow-on-rule and harvest managers, Report on
[Wheat].Harvesting) with the installed apsim command-line tool and check expected.json.
Wheat.apsimx names its weather file as %%root%%/Examples/WeatherFiles/Dalby.met (relative to an
APSIM installation tree); the runner copies Wheat.apsimx and AU_Dalby.met into the work dir and sets
the Weather model's FileName to AU_Dalby.met in the copy; inputs/ stay unmodified.
Foundation case for the APSIM KI. Exit 0 PASS, 2 checks failed, 3 apsim binary missing."""
import argparse, json, os, shutil, sqlite3, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
HERE = Path(__file__).resolve().parent; EXP = json.loads((HERE / "expected.json").read_text())
_DEF = "KISSPATH_BINARIES/APSIM/source/repo/bin/Release/net8.0/apsim.exe"
EXE = ".exe" if os.name == "nt" else ""

def patch_weather(src, dst, met):
    d = json.loads(Path(src).read_text(encoding="utf-8")); n = 0
    def walk(node):
        nonlocal n
        if isinstance(node, dict):
            if str(node.get("$type", "")).startswith("Models.Climate.Weather"): node["FileName"] = met; n += 1
            for v in node.values(): walk(v)
        elif isinstance(node, list):
            for v in node: walk(v)
    walk(d); Path(dst).write_text(json.dumps(d, indent=2), encoding="utf-8"); return n

def dotnet_env(exe):
    """apsim.exe is a .NET apphost: DOTNET_ROOT must name a runtime. The lock keeps the SDK at
    <prefix>/.toolchain/dotnet; find it by walking up from the executable (kept if already set)."""
    env = dict(os.environ)
    handed = env.get("DOTNET_ROOT")
    if handed and not (Path(handed) / ("dotnet" + EXE)).exists():
        env.pop("DOTNET_ROOT")  # a caller may hand a guessed tree; only a folder that holds dotnet counts
    if not env.get("DOTNET_ROOT"):
        for p in Path(exe).resolve().parents:
            if (p / ".toolchain" / "dotnet" / ("dotnet" + EXE)).exists():
                env["DOTNET_ROOT"] = str(p / ".toolchain" / "dotnet"); break
    env.setdefault("DOTNET_CLI_TELEMETRY_OPTOUT", "1"); env.setdefault("DOTNET_NOLOGO", "1")
    return env

def observe(run, cp):
    obs = {"apsim_rc": cp.returncode, "db_exists": int((run / "Wheat.db").is_file())}
    if obs["db_exists"]:
        con = sqlite3.connect(str(run / "Wheat.db")); cur = con.cursor()
        tables = [r[0] for r in cur.execute("select name from sqlite_master where type='table'")]
        obs["report_table"] = int("Report" in tables)
        if obs["report_table"]:
            rows = cur.execute('select [Clock.Today], Yield, [Wheat.AboveGround.Wt], [Wheat.Grain.Protein] from Report order by [Clock.Today]').fetchall()
            y = np.array([r[1] for r in rows], dtype=float)
            obs["harvests"] = len(rows); obs["yield_mean_kg_ha"] = float(y.mean()); obs["yield_max_kg_ha"] = float(y.max())
            obs["yield_min_kg_ha"] = float(y.min()); obs["yield_first_kg_ha"] = float(y[0]); obs["yield_last_kg_ha"] = float(y[-1])
            obs["first_harvest"], obs["last_harvest"] = rows[0][0][:10], rows[-1][0][:10]
            obs["aboveground_wt_mean_g_m2"] = float(np.mean([r[2] for r in rows])); obs["grain_protein_mean_pct"] = float(np.mean([r[3] for r in rows]))
        con.close()
    else:
        obs["report_table"] = 0
    return obs

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--apsim-bin"); ap.add_argument("--dump", action="store_true")
    a = ap.parse_args()
    b = next((c for c in (a.apsim_bin, os.environ.get("APSIM_BIN"), shutil.which("apsim" + EXE), _DEF)
              if c and Path(c).exists()), None)
    if not b:
        print("MISSING DEPENDENCY: apsim binary not found (set APSIM_BIN). NOT run.", file=sys.stderr); return 3
    run = Path(tempfile.mkdtemp(prefix="apsim_wheat_"))
    shutil.copy(HERE / "inputs" / "AU_Dalby.met", run / "AU_Dalby.met")
    patched = patch_weather(HERE / "inputs" / "Wheat.apsimx", run / "Wheat.apsimx", "AU_Dalby.met")
    try:
        cp = subprocess.run([str(Path(b).resolve()), "run", "--single-threaded", "Wheat.apsimx"], cwd=run, env=dotnet_env(b),
                            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=600)
        obs = observe(run, cp); obs["weather_nodes_patched"] = patched
    finally:
        shutil.rmtree(run, ignore_errors=True)
    if a.dump: print(json.dumps(obs, indent=2)); return 0
    fails = []
    if cp.returncode != 0: fails.append(f"apsim run exit code {cp.returncode}: {(cp.stderr or cp.stdout)[-400:]!r}")
    if not obs["report_table"]: fails.append("Wheat.db has no Report table")
    for k in ("first_harvest", "last_harvest"):
        if obs.get(k) != EXP[k]: fails.append(f"{k}: {obs.get(k)} vs {EXP[k]}")
    for chk in EXP["numeric_checks"]:
        v = obs.get(chk["name"]); e = chk["expected"]; tol = chk.get("tol", 0)
        if v is None or v != v or abs(v - e) > tol: fails.append(f"{chk['name']}: {v} vs {e}+/-{tol}")
        else: print(f"  OK {chk['name']}: {v}")
    if fails:
        print("FAIL:", file=sys.stderr); [print("  -", f, file=sys.stderr) for f in fails]; return 2
    print("PASS: APSIM wheat reproduced the expected results."); return 0

if __name__ == "__main__": raise SystemExit(main())
