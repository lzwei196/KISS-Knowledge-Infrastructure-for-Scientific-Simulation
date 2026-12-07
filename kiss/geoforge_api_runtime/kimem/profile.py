"""Memory profile: one per KI, built by code from the KI's own files (HANDOFF section 5.2).

Sources (read only; the KI folder is never written):
  knowledge_infrastructure.yaml  pipeline.stages, tools.files
  dag.yaml                       inputs (units, trap notes), outputs (unit, file, metric), influence edges
  diagnostics/triplets.yaml      failure patterns (id, stage, failure_domain, error_pattern)
  calibration.yaml               parameters and targets (only some KIs have one)

Every gap is recorded in `fallbacks`, so a profile always says what it had to guess.

    python -m kimem.profile <KI dir or models root> [--out DIR]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

from . import taxonomy as tx

SCHEMA_VERSION = "kimem-profile-0.1"
DEFAULT_OUT = Path(__file__).resolve().parent.parent / "profiles"

_CODE = re.compile(r"\b[A-Z][A-Z0-9_]{1,11}\b")


def _load(path: Path):
    try:
        with path.open(encoding="utf-8") as fh:
            return yaml.safe_load(fh)
    except FileNotFoundError:
        return None
    except Exception as e:  # noqa: BLE001 — a broken KI file is a recorded gap, not a crash
        return {"__error__": f"{type(e).__name__}: {e}"[:300]}


def _d(x) -> dict:
    return x if isinstance(x, dict) else {}


def _l(x) -> list:
    return x if isinstance(x, list) else []


_NAME_KEYS = ("name", "var", "variable", "short_name", "symbol", "id", "format")


def _name(it: dict) -> str:
    for k in _NAME_KEYS:
        if isinstance(it.get(k), str) and it[k].strip():
            return it[k]
    return ""


def split_name(raw: str) -> tuple[list[str], str]:
    """'SRAD (solar radiation)' -> (['SRAD'], 'solar radiation');
    'Fertilizer events {FDATE, FAMN N rate}' -> (['FDATE', 'FAMN'], 'Fertilizer events');
    'TDEW / DEWP (dew-point temperature)' -> (['TDEW', 'DEWP'], 'dew-point temperature')."""
    raw = str(raw or "").strip()
    label = ""
    m = re.search(r"\(([^)]*)\)", raw)
    if m:
        label = m.group(1).strip()
    braces = re.search(r"\{([^}]*)\}", raw)
    head = re.split(r"[({]", raw, 1)[0]
    codes: list[str] = []
    if braces:
        for part in braces.group(1).split(","):
            c = _CODE.match(part.strip())
            if c:
                codes.append(c.group(0))
        label = label or head.strip()
    for part in re.split(r"[/,]", head):
        part = part.strip()
        if _CODE.fullmatch(part.split(" ")[0] or "-") and part.split(" ")[0] not in codes:
            codes.append(part.split(" ")[0])
    if m and re.match(r"\s*e\.g\.", m.group(1)):    # "CERES grain coefficients (e.g., P1, P2/P2O)"
        codes = []
    if not codes and m:                             # codes listed in brackets
        for part in re.split(r"[/,]", re.sub(r"^\s*e\.g\.,?", "", m.group(1))):
            word = part.strip().split(" ")[0]
            if _CODE.fullmatch(word or "-") and word not in codes:
                codes.append(word)
        if codes:
            label = head.strip()
    return codes, label or head.strip() or raw


def _stage_key(stage: str) -> str:
    return re.sub(r"_skill$", "", str(stage))


def _tool_stage(path: str, stages: list[str]) -> str | None:
    """tools/s2_weather_prep/convert.py -> the stage starting with 's2_' (or the folder's name)."""
    parts = Path(path).parts
    for part in parts[1:-1] if len(parts) > 2 else ():
        m = re.match(r"(s\d+)_", part)
        if m:
            for s in stages:
                if s.startswith(m.group(1) + "_"):
                    return s
            return part
    m = re.match(r"(s\d+)_", Path(path).name)
    if m:
        for s in stages:
            if s.startswith(m.group(1) + "_"):
                return s
    return None


def build_profile(ki_dir: str | Path) -> dict:
    ki = Path(ki_dir)
    if ki.name != "knowledge_infrastructure" and (ki / "knowledge_infrastructure").is_dir():
        ki = ki / "knowledge_infrastructure"
    fallbacks: list[str] = []
    sources: dict[str, bool] = {}

    manifest = _load(ki / "knowledge_infrastructure.yaml")
    sources["knowledge_infrastructure.yaml"] = isinstance(manifest, dict) and "__error__" not in manifest
    manifest = manifest if sources["knowledge_infrastructure.yaml"] else {}
    dag = _load(ki / "dag.yaml")
    sources["dag.yaml"] = isinstance(dag, dict) and "__error__" not in dag
    dag = dag if sources["dag.yaml"] else {}
    trip = _load(ki / "diagnostics" / "triplets.yaml")
    if trip is None:
        trip = _load(ki / "triplets.yaml")
    sources["triplets.yaml"] = isinstance(trip, (list, dict)) and not (isinstance(trip, dict) and "__error__" in trip)
    calib = _load(ki / "calibration.yaml")
    sources["calibration.yaml"] = isinstance(calib, dict) and "__error__" not in calib

    model = (_d(manifest.get("package")).get("name") or _d(dag.get("identity")).get("model_id")
             or ki.parent.name)

    # ---- stages
    stages = [_stage_key(s) for s in _l(_d(manifest.get("pipeline")).get("stages")) if isinstance(s, str)]
    if not stages:
        docs = sorted(p.stem for p in (ki / "docs").glob("s[0-9]*_*.md")) if (ki / "docs").is_dir() else []
        stages = [_stage_key(s) for s in docs]
        fallbacks.append("stages: from docs/s*_*.md file names" if stages else "stages: none found")
    stages.sort(key=lambda s: int(m.group(1)) if (m := re.match(r"s(\d+)_", s)) else 999)

    # ---- operators
    files = [f for f in _l(_d(manifest.get("tools")).get("files")) if isinstance(f, str)]
    if not files and (ki / "tools").is_dir():
        files = sorted(str(p.relative_to(ki)) for p in (ki / "tools").rglob("*.py")
                       if "__pycache__" not in p.parts and ".bak" not in p.name)
        fallbacks.append("operators: from tools/ folder listing")
    operators = []
    for f in files:
        st = _tool_stage(f, stages)
        operators.append({"path": f, "stage": st, "function": tx.operator_function(ki / f, f)})

    # ---- tracked variables + decision handles
    tracked, handles = [], {}
    inputs = dag.get("inputs") if isinstance(dag.get("inputs"), dict) else {}
    if not inputs:
        inputs = {g: v for g, v in _d(manifest.get("inputs")).items() if isinstance(v, list)}
        if inputs:
            fallbacks.append("inputs: from the manifest (no dag.yaml inputs)")
    for group, items in inputs.items():
        for it in _l(items):
            if not isinstance(it, dict) or not _name(it):
                continue                                # e.g. a "_reason" note: the KI has no such input
            codes, label = split_name(_name(it))
            # the category comes from the item's head words, not from codes listed in its braces
            head = re.split(r"\{", _name(it), 1)[0]
            cat = tx.decision_category(group, str(it.get("category") or ""), head, str(it.get("unit") or ""))
            if tx.is_unit_trap(str(it.get("notes") or "")):
                handles.setdefault("UNIT_SYSTEM", []).extend(codes or [label])
            row = {"name": codes[0] if codes else label, "aliases": codes[1:], "label": label,
                   "unit": it.get("unit"), "role": "input", "group": group, "decision_category": cat}
            braces = re.search(r"\{([^}]*)\}", _name(it))
            if braces:                          # "{FDATE, FAMN N rate, ...}": each code's own words
                cl = {}
                for part in braces.group(1).split(","):
                    mm = re.match(r"\s*([A-Z][A-Z0-9_]{1,11})\s+(.+)", part)
                    if mm:
                        cl[mm.group(1)] = mm.group(2).strip()
                if cl:
                    row["code_labels"] = cl
            if it.get("notes"):
                row["trap"] = str(it["notes"])[:300]
            if it.get("source_kind"):
                row["source_kind"] = it["source_kind"]
            tracked.append(row)
            handles.setdefault(cat, []).extend(codes or [label])
    outs = dag.get("outputs") if isinstance(dag.get("outputs"), list) else []
    for o in outs:
        if not isinstance(o, dict) or not _name(o):
            continue
        codes, label = split_name(_name(o))
        metric = None
        for shape in _l(_d(o.get("observability")).get("comparable_obs_shapes")):
            if isinstance(shape, dict) and shape.get("determining_metric"):
                metric = shape["determining_metric"]
                break
        tracked.append({"name": codes[0] if codes else label, "aliases": codes[1:], "label": label,
                        "unit": o.get("unit"), "role": "output", "file": o.get("emitted_in"),
                        "metric": metric, "rank": o.get("validation_rank")})
    if not outs:
        for o in _l(_d(manifest.get("outputs")).get("observable")):
            codes, label = split_name(o)
            tracked.append({"name": codes[0] if codes else label, "aliases": codes[1:], "label": label,
                            "unit": None, "role": "output"})
        if tracked:
            fallbacks.append("outputs: from the manifest (no dag.yaml outputs; no units)")
    handles = {k: sorted(set(v)) for k, v in handles.items()}

    # ---- dependencies (dag influence edges: from -> to)
    deps: dict[str, list[str]] = {}
    for e in _l(_d(dag.get("influence")).get("edges")):
        if not isinstance(e, dict):
            continue
        a, _ = split_name(e.get("from"))
        b, _ = split_name(e.get("to"))
        for x in a:
            deps.setdefault(x, [])
            for y in b:
                if y not in deps[x]:
                    deps[x].append(y)
    if not deps:
        fallbacks.append("dependencies: no influence edges; stage order only")

    # ---- failure patterns
    rows = trip if isinstance(trip, list) else (trip.get("triplets") if isinstance(trip, dict) else None) or []
    if isinstance(rows, dict):
        rows = [dict(v, id=k) for k, v in rows.items() if isinstance(v, dict)]
    patterns, bad = [], 0
    for t in rows:
        if not isinstance(t, dict):
            continue
        sym = t.get("symptom") or {}
        rx = sym.get("error_pattern") if isinstance(sym, dict) else None
        if rx:
            try:
                re.compile(rx)
            except re.error:
                bad += 1
                rx = None
        patterns.append({"id": str(t.get("id")), "stage": _stage_key(t.get("stage") or "") or None,
                         "failure_domain": t.get("failure_domain"),
                         "root_cause": tx.root_cause(t),
                         "regex": rx, "severity": t.get("severity")})
    if bad:
        fallbacks.append(f"failure_patterns: {bad} regex(es) did not compile and are left out")

    # ---- calibration
    calibration = None
    if sources["calibration.yaml"]:
        calibration = {
            "params": [p.get("name") for p in _l(calib.get("parameters")) if isinstance(p, dict)],
            "targets": [split_name(t.get("var"))[0][:1][0] if split_name(t.get("var"))[0] else t.get("var")
                        for t in _l(calib.get("targets")) if isinstance(t, dict)],
            "case_id": _d(calib.get("identity")).get("case_id"),
            "dup_tol": 0.01,
        }
    else:
        cal_params = [r["name"] for r in tracked if r.get("source_kind") == "calibrated"]
        if cal_params:
            calibration = {"params": cal_params, "targets": [r["name"] for r in tracked
                                                             if r["role"] == "output" and r.get("rank") == 1],
                           "case_id": None, "dup_tol": 0.01}
            fallbacks.append("calibration: from dag source_kind 'calibrated' (no calibration.yaml)")

    # ---- open choices: knobs the KI does not settle (heuristic; checked in the pilot)
    open_words = ("cultivar", "variety", "genotype", "ingeno", "scenario")
    open_choices = sorted({r["name"] for r in tracked if r["role"] == "input"
                           and any(w in f"{r['name']} {r['label']}".lower() for w in open_words)})

    return {
        "schema": SCHEMA_VERSION, "model": model, "ki_dir": str(ki),
        "stages": stages, "operators": operators, "tracked_vars": tracked,
        "decision_handles": handles, "dependencies": deps, "failure_patterns": patterns,
        "calibration": calibration, "open_choices": open_choices,
        "core_files": [f for f in ("SKILL.md",) if (ki / f).is_file()],
        "sources": sources, "fallbacks": fallbacks,
    }


# ----------------------------------------------------------------------------- validation

_REQUIRED = {"schema": str, "model": str, "stages": list, "operators": list, "tracked_vars": list,
             "decision_handles": dict, "dependencies": dict, "failure_patterns": list,
             "open_choices": list, "sources": dict, "fallbacks": list}


def validate_profile(p: dict) -> list[str]:
    """Problems with a profile ([] = valid)."""
    errs = [f"{k}: missing or not {t.__name__}" for k, t in _REQUIRED.items() if not isinstance(p.get(k), t)]
    if errs:
        return errs
    for o in p["operators"]:
        if o.get("function") not in tx.OPERATOR_FUNCTIONS:
            errs.append(f"operator {o.get('path')}: unknown function {o.get('function')}")
    for f in p["failure_patterns"]:
        if f.get("root_cause") not in tx.ROOT_CAUSES:
            errs.append(f"failure {f.get('id')}: unknown root cause {f.get('root_cause')}")
        if f.get("regex"):
            try:
                re.compile(f["regex"])
            except re.error as e:
                errs.append(f"failure {f.get('id')}: bad regex ({e})")
    for k in p["decision_handles"]:
        if k not in tx.DECISION_CATEGORIES:
            errs.append(f"decision category {k}: unknown")
    for v in p["tracked_vars"]:
        if not v.get("name") or v.get("role") not in ("input", "output"):
            errs.append(f"tracked var {v}: needs name and role input/output")
    return errs


def load_profile(path: str | Path) -> dict:
    with Path(path).open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def profile_for(ki_dir: str | Path, cache: Path | None = None) -> dict:
    """The profile for a KI, from the cache folder if built already, else built now (not saved)."""
    ki = Path(ki_dir)
    name = (ki.parent if ki.name == "knowledge_infrastructure" else ki).name
    if cache and (cache / f"{name}.yaml").is_file():
        return load_profile(cache / f"{name}.yaml")
    return build_profile(ki)


# ----------------------------------------------------------------------------- CLI


def _ki_dirs(root: Path) -> list[Path]:
    if (root / "knowledge_infrastructure").is_dir() or root.name == "knowledge_infrastructure":
        return [root]
    return sorted(p for p in root.glob("*/knowledge_infrastructure") if p.is_dir())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build KI memory profiles")
    ap.add_argument("root", help="a KI folder, or a models root holding <MODEL>/knowledge_infrastructure")
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    report = {"profiles": 0, "invalid": {}, "missing": {}, "fallbacks": {}}
    for ki in _ki_dirs(Path(a.root)):
        p = build_profile(ki)
        errs = validate_profile(p)
        name = ki.parent.name if ki.name == "knowledge_infrastructure" else ki.name
        with (out / f"{name}.yaml").open("w", encoding="utf-8") as fh:
            yaml.safe_dump(p, fh, sort_keys=False, allow_unicode=True, width=110)
        report["profiles"] += 1
        if errs:
            report["invalid"][name] = errs[:5]
        for src, ok in p["sources"].items():
            if not ok:
                report["missing"][src] = report["missing"].get(src, 0) + 1
        for fb in p["fallbacks"]:
            key = fb.split(":")[0] + ": " + fb.split(":", 1)[1].strip()[:60]
            report["fallbacks"][key] = report["fallbacks"].get(key, 0) + 1
    (out / "_report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps({k: (v if k == "profiles" else (len(v) if k == "invalid" else v))
                      for k, v in report.items()}, indent=1))
    return 1 if report["invalid"] else 0


if __name__ == "__main__":
    sys.exit(main())
