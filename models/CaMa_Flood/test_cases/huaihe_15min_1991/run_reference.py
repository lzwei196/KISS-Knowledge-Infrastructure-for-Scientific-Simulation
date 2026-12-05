#!/usr/bin/env python3
"""Run CaMa-Flood v4.20 on the regional Huaihe 15-arcmin map for 1991 (daily runoff, cold start) in a clean dir
and check expected.json. Foundation case for the CaMa_Flood KI. Exit 0 PASS, 2 checks failed, 3 engine missing.

Engine lookup: --cama_flood-bin -> $CAMA_FLOOD_BIN -> `MAIN_cmf` on PATH -> KI default (the lock's src/MAIN_cmf).
The namelist is the one the package's gosh/run_huaihe_1d.sh writes (same &NRUNVER/&NPARAM/&NMAP/&NFORCE blocks,
bifurcation channels on, PMANFLD 0.26), with paths relative to the run dir and LOUTCDF = .FALSE. so the daily
output maps are plain direct-access float32 files that numpy reads without a netCDF library.
"""
import argparse, json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
EXP_PATH = HERE / "expected.json"
_DEF = "KISSPATH_BINARIES/cmf_v420_pkg/src/MAIN_cmf" + (".exe" if os.name == "nt" else "")  # as the KI preflight
NX, NY = 44, 28            # diminfo_huaihe_025deg.txt
RMIS = 1.0e20              # CaMa missing value in binary output
VARS = ("outflw", "rivdph", "sfcelv", "flddph", "fldfrc")
NAMELIST = """&NRUNVER
LADPSTP  = .TRUE.
LPTHOUT  = .TRUE.
LRESTART = .FALSE.
/
&NDIMTIME
CDIMINFO = './map/diminfo_huaihe_025deg.txt'
DT       = 86400
IFRQ_INP = 24
/
&NPARAM
PMANRIV  = 0.03D0
PMANFLD  = 0.26D0
PCADP    = 0.7
PDSTMTH  = 10000.D0
/
&NSIMTIME
SYEAR = 1991
SMON  = 1
SDAY  = 1
SHOUR = 0
EYEAR = 1992
EMON  = 1
EDAY  = 1
EHOUR = 0
/
&NMAP
LMAPCDF  = .FALSE.
CNEXTXY  = './map/nextxy.bin'
CGRAREA  = './map/ctmare.bin'
CELEVTN  = './map/elevtn.bin'
CNXTDST  = './map/nxtdst.bin'
CRIVLEN  = './map/rivlen.bin'
CFLDHGT  = './map/fldhgt.bin'
CRIVWTH  = './map/rivwth_gwdlr.bin'
CRIVHGT  = './map/rivhgt.bin'
CRIVMAN  = './map/rivman.bin'
CPTHOUT  = './map/bifprm.txt'
/
&NRESTART
CRESTSTO = ''
CRESTDIR = './'
CVNREST  = 'restart'
LRESTCDF = .FALSE.
IFRQ_RST = 0
/
&NFORCE
LINPCDF  = .TRUE.
LINTERP  = .TRUE.
CINPMAT  = './map/inpmat_huaihe_025deg.bin'
CROFCDF  = './runoff/huaihe_runoff_1d_1991.nc'
CVNROF   = 'Runoff'
SYEARIN  = 1991
SMONIN   = 1
SDAYIN   = 1
SHOURIN  = 0
/
&NOUTPUT
COUTDIR  = './'
CVARSOUT = 'outflw,rivdph,sfcelv,flddph,fldfrc'
COUTTAG  = '1991'
LOUTCDF  = .FALSE.
NDLEVEL  = 0
IFRQ_OUT = 24
/
&NBOUND
/
&NDAMOUT
/
&NLEVEE
/
"""
WATBAL = re.compile(r"^(\d{4})/(\d\d)/(\d\d)_(\d\d):(\d\d)\s+\d+ flx:(.*) stg:(.*)$")


def find_engine(arg):
    for c in (arg, os.environ.get("CAMA_FLOOD_BIN"), shutil.which("MAIN_cmf"), _DEF):
        if c and Path(c).is_file():
            return Path(c).resolve()
    return None


def read_maps(fp):
    """CaMa binary output (LOUTCDF = .FALSE.): one float32 NX*NY record per output step -> array [t, NY, NX]."""
    a = np.fromfile(fp, "<f4")
    if a.size % (NX * NY):
        raise ValueError(f"{fp.name}: {a.size} values is not a multiple of {NX}x{NY}")
    return a.reshape(-1, NY, NX)


def last_watbal(log):
    """Last water-balance line of log_CaMa.txt -> dict of global storages [1e9 m3] and flooded area [1e9 m2]."""
    last = None
    for line in log.read_text(errors="replace").splitlines():
        m = WATBAL.match(line.strip())
        if m:
            last = m
    if last is None:
        raise ValueError("no water-balance (flx:/stg:) line in log_CaMa.txt")
    stg = [float(x) for x in last.group(7).split()]
    return {"date": "/".join(last.group(1, 2, 3)), "rivsto": stg[3], "fldsto": stg[4], "fldare": stg[5]}


def metrics(run, cells):
    """All values the checks can name, from the outputs in run dir `run`; `cells` are expected.json's key cells."""
    got, maps = {}, {v: read_maps(run / f"{v}1991.bin") for v in VARS}
    q = maps["outflw"]
    valid = q[0] < 0.5 * RMIS                       # cells on the river network
    got["n_days"] = q.shape[0]
    got["n_river_cells"] = int(valid.sum())
    for v, a in maps.items():
        vals = a[:, valid]
        if not np.isfinite(vals).all() or (np.abs(vals) >= 0.5 * RMIS).any():
            raise ValueError(f"{v}: non-finite or missing values on river cells")
    got["domain_mean_outflw"] = float(q[:, valid].mean())
    got["domain_max_outflw"] = float(q[:, valid].max())
    got["domain_mean_rivdph"] = float(maps["rivdph"][:, valid].mean())
    got["domain_max_flddph"] = float(maps["flddph"][:, valid].max())
    got["domain_mean_fldfrc"] = float(maps["fldfrc"][:, valid].mean())
    got["domain_mean_sfcelv"] = float(maps["sfcelv"][:, valid].mean())
    for c in cells:
        s = q[:, c["iy"] - 1, c["ix"] - 1].astype(float)
        got[f"{c['name']}_mean_outflw"] = float(s.mean())
        got[f"{c['name']}_max_outflw"] = float(s.max())
        got[f"{c['name']}_peak_day"] = int(s.argmax()) + 1          # day of year 1991
        got[f"{c['name']}_outflw_jul31"] = float(s[211])            # day 212 = 31 July
        got[f"{c['name']}_max_rivdph"] = float(maps["rivdph"][:, c["iy"] - 1, c["ix"] - 1].max())
    wb = last_watbal(run / "log_CaMa.txt")
    got["final_rivsto_1e9m3"] = wb["rivsto"]
    got["final_fldsto_1e9m3"] = wb["fldsto"]
    return got


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cama_flood-bin", dest="cama_flood_bin")
    ap.add_argument("--keep", action="store_true", help="keep the temp run dir")
    a = ap.parse_args()
    try:
        exp = json.loads(EXP_PATH.read_text())
        assert exp["numeric_checks"] and exp["cells"] and exp["log_contains"]
    except Exception as e:
        print(f"FAIL: cannot read expected.json ({type(e).__name__}: {e})", file=sys.stderr)
        return 2
    exe = find_engine(a.cama_flood_bin)
    if not exe:
        print("MISSING DEPENDENCY: CaMa-Flood MAIN_cmf not found (set CAMA_FLOOD_BIN or --cama_flood-bin). NOT run.",
              file=sys.stderr)
        return 3
    env = dict(os.environ)
    env.setdefault("OMP_NUM_THREADS", "1")
    if os.name == "nt":
        # the lock copies MAIN_cmf.exe's DLL closure beside it; its MSYS2 runtime bin (if kept) goes on PATH as well
        for anc in exe.parents:
            tc = anc / ".toolchain" / "msys2" / "root" / "ucrt64" / "bin"
            if tc.is_dir():
                env["PATH"] = str(exe.parent) + os.pathsep + str(tc) + os.pathsep + env.get("PATH", "")
                break
    run = Path(tempfile.mkdtemp(prefix="cama_huaihe1991_"))
    fails = []
    try:
        shutil.copytree(HERE / "inputs", run, dirs_exist_ok=True)
        (run / "input_cmf.nam").write_text(NAMELIST, newline="\n")
        cp = subprocess.run([str(exe)], cwd=run, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                            timeout=1800)
        log = run / "log_CaMa.txt"
        done = log.is_file() and exp["log_contains"] in log.read_text(errors="replace")
        if cp.returncode != 0 or not done:
            tail = "\n".join((cp.stdout + cp.stderr).strip().splitlines()[-15:])
            fails.append(f"MAIN_cmf rc={cp.returncode}, log end line {'found' if done else 'MISSING'}: {tail}")
        else:
            print(f"  ran {exe.name}: rc 0, '{exp['log_contains']}' in log_CaMa.txt")
            got = metrics(run, exp["cells"])
            for c in exp["numeric_checks"]:
                v = got[c["name"]]
                lim = c["tol"] * abs(c["expected"]) if c.get("tol_type") == "rel" else c["tol"]
                if not (np.isfinite(v) and abs(v - c["expected"]) <= lim):
                    fails.append(f"{c['name']}: {v:.6g} vs {c['expected']} +- {lim:.3g}")
                else:
                    print(f"  OK {c['name']}: {v:.6g}")
    except Exception as e:  # unreadable or malformed output counts as a failed check
        fails.append(f"error: {type(e).__name__}: {e}")
    finally:
        if a.keep:
            print(f"run dir kept: {run}")
        else:
            shutil.rmtree(run, ignore_errors=True)
    if fails:
        print("FAIL:", file=sys.stderr)
        for f in fails:
            print("  -", f, file=sys.stderr)
        return 2
    print(f"PASS: CaMa-Flood huaihe_15min_1991 reproduced the expected results ({len(exp['numeric_checks'])} checks).")
    return 0



if __name__ == "__main__":
    raise SystemExit(main())
