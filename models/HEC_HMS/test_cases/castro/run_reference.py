#!/usr/bin/env python3
"""Compute the official HEC-HMS sample project "castro" (Castro Valley urban study, storm of
16 January 1973, run "Current": 4 subbasins, 2 reaches, junction Outlet with an observed-flow gage)
headlessly with the real HEC-HMS 4.14 engine and check expected.json.
The engine is the package's own JRE running hms.Hms with a Jython script (Project.open ->
computeRun("Current") -> read the Outlet FLOW series from Current.dss); the runner reproduces the
JVM arguments, class path and native library paths of the package's HEC-HMS.cmd / the lock's
run_hms_headless.cmd, so only the java.exe path is needed.
Foundation case for the HEC_HMS KI. Exit 0 PASS, 2 checks failed, 3 engine missing."""
import argparse, json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
HERE = Path(__file__).resolve().parent; EXP = json.loads((HERE / "expected.json").read_text())
_DEF = "KISSPATH_BINARIES/HEC_HMS/HEC-HMS-4.14/jre/bin/java.exe"
EXE = ".exe" if os.name == "nt" else ""
CFS_TO_M3S = 0.028316846592

JYTHON = r'''
from hms.model import Project
from hms import Hms
from hec.heclib.dss import HecDss
MARKS = open(%(marks)s, 'w')
def mark(s):
    MARKS.write(s + '\n'); MARKS.flush(); print(s)
try:
    p = Project.open(%(project)s)
    p.computeRun('Current')
    p.close()
    mark('HMS_RUN_RETURNED')
    d = HecDss.open(%(dss)s, True)
    paths = [x for x in d.getCatalogedPathnames(True) if x.upper().startswith('//OUTLET/FLOW/')]
    for x in paths:
        tsc = d.get(x, True)
        f = open(%(csv)s, 'w')
        f.write('minutes,value,units=%%s\n' %% tsc.units)
        for i in range(tsc.numberValues):
            f.write('%%d,%%r\n' %% (tsc.times[i], tsc.values[i]))
        f.close()
        mark('HMS_EXPORT_OK %%s %%d' %% (x, tsc.numberValues))
    d.done()
except Exception, e:
    mark('HMS_FAIL %%s' %% e)
MARKS.close()
Hms.shutdownEngine()
'''

def jy(s):
    """Quote a path for Jython 2.7 (ASCII only; forward slashes)."""
    s = Path(s).as_posix()
    if any(ord(c) > 127 for c in s): raise SystemExit("non-ASCII path not supported by the Jython script: %r" % s)
    return repr(str(s))

def java_cmd(java):
    java = Path(java).resolve(); root = java.parents[2]       # HEC-HMS-4.14/jre/bin/java.exe -> HEC-HMS-4.14
    jars = os.pathsep.join([str(root / "hms.jar"), str(root / "lib" / "*")])
    libp = os.pathsep.join(str(root / "bin" / p) if p else str(root / "bin") for p in ("", "gdal", "hdf"))
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join([str(root / "bin"), str(root / "bin" / "gdal"), str(root / "bin" / "taudem"),
                                   str(root / "bin" / "netcdf"), env.get("PATH", "")])
    env["PROJ_LIB"] = str(root / "bin" / "gdal" / "projlib"); env["GDAL_DATA"] = str(root / "bin" / "gdal" / "gdal-data")
    cmd = [str(java), "-Djava.awt.headless=true", "-Dsun.java2d.d3d=false", "-DMapPanel.NoVolatileImage=true",
           "-Dpython.import.site=false", "-Xms32M", "-Djavax.net.ssl.trustStore=NONE"]
    if os.name == "nt": cmd.append("-Djavax.net.ssl.trustStoreType=Windows-ROOT")
    cmd += ["-Dpython.path=" + jars, "-Djava.library.path=" + libp, "-classpath", jars, "hms.Hms"]
    return cmd, env, root

def observe(run, cp, marks, csv):
    obs = {"java_rc": cp.returncode}
    m = marks.read_text(errors="replace") if marks.is_file() else ""
    obs["run_returned"] = int("HMS_RUN_RETURNED" in m); obs["export_ok"] = int("HMS_EXPORT_OK" in m); obs["jython_fail"] = int("HMS_FAIL" in m)
    log = run / "castro" / "Current.log"; lt = log.read_text(errors="replace") if log.is_file() else ""
    obs["log_finished"] = int('Finished computing simulation run "Current"' in lt)
    obs["log_errors"] = len(re.findall(r"ERROR \d+:", lt))
    obs["results_file"] = int((run / "castro" / "results" / "RUN_Current.results").is_file())
    if csv.is_file():
        rows = [ln.split(",") for ln in csv.read_text().splitlines()[1:] if ln.strip()]
        v = np.array([float(r[1]) for r in rows]); obs["outlet_values"] = int(len(v))
        obs["outlet_peak_cfs"] = float(v.max()); obs["outlet_peak_m3s"] = float(v.max() * CFS_TO_M3S)
        obs["outlet_peak_index"] = int(v.argmax()); obs["outlet_sum_cfs"] = float(v.sum()); obs["outlet_last_cfs"] = float(v[-1])
    else:
        obs["outlet_values"] = 0
    return obs

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--hec-hms-bin", help="the package's jre/bin/java.exe"); ap.add_argument("--dump", action="store_true")
    a = ap.parse_args()
    cands = [a.hec_hms_bin, os.environ.get("HEC_HMS_BIN"), os.environ.get("JAVA_BIN"), _DEF]
    b = next((c for c in cands if c and Path(c).exists() and (Path(c).parents[2] / "hms.jar").exists()), None)
    if not b:
        print("MISSING DEPENDENCY: HEC-HMS 4.14 engine (HEC-HMS-4.14/jre/bin/java.exe beside hms.jar) not found (set HEC_HMS_BIN). NOT run.", file=sys.stderr); return 3
    run = Path(tempfile.mkdtemp(prefix="hms_castro_"))
    shutil.copytree(HERE / "inputs" / "castro", run / "castro")
    marks, csv, script = run / "marks.txt", run / "outlet_flow.csv", run / "compute_castro.py"
    script.write_text(JYTHON % {"marks": jy(marks), "project": jy(run / "castro" / "castro.hms"),
                                "dss": jy(run / "castro" / "Current.dss"), "csv": jy(csv)})
    try:
        cmd, env, root = java_cmd(b)
        cp = subprocess.run(cmd + ["-script", str(script)], cwd=run, env=env, stdin=subprocess.DEVNULL,
                            capture_output=True, text=True, timeout=600)
        obs = observe(run, cp, marks, csv)
    finally:
        shutil.rmtree(run, ignore_errors=True)
    if a.dump: print(json.dumps(obs, indent=2)); return 0
    fails = []
    if not obs["run_returned"]: fails.append(f"computeRun did not return (java rc={cp.returncode}); stderr tail: {cp.stderr[-400:]!r}")
    if obs["jython_fail"]: fails.append("Jython script reported HMS_FAIL")
    if not obs["log_finished"]: fails.append("Current.log has no 'Finished computing simulation run \"Current\"'")
    if obs["log_errors"]: fails.append(f"Current.log has {obs['log_errors']} ERROR lines")
    if not obs["results_file"]: fails.append("results/RUN_Current.results missing")
    for chk in EXP["numeric_checks"]:
        v = obs.get(chk["name"]); e = chk["expected"]; tol = chk.get("tol", 0)
        if v is None or v != v or abs(v - e) > tol: fails.append(f"{chk['name']}: {v} vs {e}+/-{tol}")
        else: print(f"  OK {chk['name']}: {v}")
    if fails:
        print("FAIL:", file=sys.stderr); [print("  -", f, file=sys.stderr) for f in fails]; return 2
    print("PASS: HEC_HMS castro reproduced the expected results."); return 0

if __name__ == "__main__": raise SystemExit(main())
