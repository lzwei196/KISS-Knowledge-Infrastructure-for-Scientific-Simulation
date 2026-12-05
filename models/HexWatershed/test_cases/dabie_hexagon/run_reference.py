#!/usr/bin/env python3
"""Run HexWatershed 1.5.0 on a 1,173-cell hexagon mesh over an SRTM DEM clip (Dabie Shan foothills, Huaihe
basin) in a clean dir and check expected.json. Foundation case for the HexWatershed KI.
Exit 0 PASS, 2 checks failed, 3 hexwatershed binary missing.

The engine reads a plain "key value" configuration file (inputs/hexwatershed.cfg) whose paths are relative to
its working directory: sWorkspace_data/raster/dem/<DEM> and sWorkspace_data/vector/<polygon shapefile>
(iFile_type_io 1 = shapefile mesh). Results are ESRI shapefiles and watershed_characteristics.txt under
output/case1/. OMP_NUM_THREADS=1 because find_all_neighbors() shares a per-cell flag across OpenMP threads.
Stdlib only: the .dbf/.shp outputs are read with struct."""
import argparse, json, os, shutil, struct, subprocess, sys, tempfile
from pathlib import Path
HERE = Path(__file__).resolve().parent
EXP = json.loads((HERE / "expected.json").read_text(encoding="utf-8"))
_DEF = "KISSPATH_BINARIES/HexWatershed/build/hexwatershed" + (".exe" if os.name == "nt" else "")  # the lock's build


def dbf(fp):
    """dBase III table -> list of dicts (numeric fields as float, others as stripped str)."""
    b = Path(fp).read_bytes()
    n, hlen, rlen = struct.unpack("<IHH", b[4:12])
    fields, off = [], 32
    while b[off] != 0x0D:
        name = b[off:off + 11].split(b"\0")[0].decode("ascii")
        fields.append((name, chr(b[off + 11]), b[off + 16]))
        off += 32
    rows = []
    for r in range(n):
        rec, pos, row = b[hlen + r * rlen: hlen + (r + 1) * rlen], 1, {}
        for name, typ, size in fields:
            raw = rec[pos:pos + size].decode("latin-1").strip(); pos += size
            row[name] = float(raw) if typ in "NF" and raw else raw
        rows.append(row)
    return rows


def shp_points(fp):
    """ESRI point shapefile -> list of (x, y)."""
    b = Path(fp).read_bytes(); out, i = [], 100
    while i + 8 <= len(b):
        clen = struct.unpack(">i", b[i + 4:i + 8])[0] * 2
        if struct.unpack("<i", b[i + 8:i + 12])[0] == 1:
            out.append(struct.unpack("<dd", b[i + 12:i + 28]))
        i += 8 + clen
    return out


def characteristics(fp):
    """watershed_characteristics.txt ('Label: value' lines) -> {label: float}."""
    out = {}
    for line in Path(fp).read_text().splitlines():
        if ":" in line:
            k, v = line.rsplit(":", 1); out[k.strip()] = float(v)
    return out


def measure(out, c):
    fp = out / c["file"]
    if c["file"].endswith(".txt"):
        return characteristics(fp)[c["key"]]
    rows = dbf(fp.with_suffix(".dbf"))
    if c["reduce"] == "count":
        return len(rows)
    vals = [r[c["field"]] for r in rows]
    if c["reduce"] in ("argmax_x", "argmax_y"):
        k = max(range(len(vals)), key=lambda i: (vals[i], -i))   # first maximum, as std::max_element
        return shp_points(fp)[k][0 if c["reduce"] == "argmax_x" else 1]
    return {"max": lambda: max(vals), "min": lambda: min(vals), "sum": lambda: sum(vals),
            "mean": lambda: sum(vals) / len(vals), "nunique": lambda: len(set(vals))}[c["reduce"]]()


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--hexwatershed-bin"); a = ap.parse_args()
    b = next((c for c in (a.hexwatershed_bin, os.environ.get("HEXWATERSHED_BIN"), shutil.which("hexwatershed"), _DEF)
              if c and Path(c).is_file()), None)
    if not b:
        print("MISSING DEPENDENCY: hexwatershed binary not found (set HEXWATERSHED_BIN or --hexwatershed-bin). "
              "NOT run.", file=sys.stderr)
        return 3
    tmp = Path(tempfile.mkdtemp(prefix="hexwatershed_dabie_")); run = tmp / "run"
    shutil.copytree(HERE / "inputs", run)
    env = dict(os.environ, OMP_NUM_THREADS="1")
    # the engine's runtime DLLs (GDAL closure) sit beside the Windows build; it is run in place, cwd = the run dir
    cp = subprocess.run([str(Path(b).resolve()), "hexwatershed.cfg"], cwd=run, stdin=subprocess.DEVNULL,
                        capture_output=True, text=True, errors="replace", timeout=900, env=env)
    out = run / "output" / "case1"
    fails = [f"stdout lacks '{s}' (rc={cp.returncode})" for s in EXP["stdout_contains"] if s not in cp.stdout]
    for rf in EXP["result_files"]:
        if not (out / rf).is_file():
            fails.append(f"missing result {rf}")
    if not fails:
        for c in EXP["numeric_checks"]:
            try:
                v = measure(out, c)
            except (OSError, KeyError, ValueError, IndexError, struct.error) as e:
                fails.append(f"{c['name']}: cannot read {c['file']} ({e})"); continue
            if abs(v - c["expected"]) > c["tol"]:
                fails.append(f"{c['name']}: {v:.10g} vs {c['expected']}+-{c['tol']}")
            else:
                print(f"  OK {c['name']}: {v:.10g}")
    if fails:
        print(cp.stdout[-1500:], file=sys.stderr)
    shutil.rmtree(tmp, ignore_errors=True)
    if fails:
        print("FAIL:", file=sys.stderr); [print("  -", f, file=sys.stderr) for f in fails]; return 2
    print("PASS: HexWatershed dabie_hexagon reproduced the expected results."); return 0


if __name__ == "__main__":
    raise SystemExit(main())
