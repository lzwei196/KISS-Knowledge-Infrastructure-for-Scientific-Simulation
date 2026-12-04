#!/usr/bin/env python3
"""Generate the honest per-model, per-platform acceptance matrix.

Stage 0 of the stabilisation plan (docs/DESKTOP-INSTALL-STABILITY-ASSESSMENT-2026-11-17.md).
Every KI gets one row per platform with five separate columns:

  desktop   installable | unsupported (no lock) | unsupported (contract)
            what the Desktop shows there (stage 8: nothing is installed without a lock)
  route     lock | recipe | manual | stub | none what the library declares (lock = proven lock)
  lock      proven | proven-tool-only | draft | none   kiss/locks/<MODEL>/<platform>-<arch>.yaml
            (proven-tool-only: proven by lock_prove but Setup cannot run it yet)
  contract  declared | undeclared | unsupported what ki_platform_lint reads from the contract
  software  verified-native | lock-built | probe-only | interpreter-only | label-only |
            stub | needs-user | failed | not-installed | untested
  science   reproduced | not-reproduced | untested

A passed preflight or a `--version` answer is probe-only; a Python interpreter
starting is interpreter-only; an install note saying "installed" with no probe
is label-only; a preflight that accepted a non-executable is a stub (the host
refuses these since stage 3, kiss_cli/install_verdict.py). lock-built is a
product built on the machine from a lock's pinned inputs whose bytes are not
pinned. Only docs/acceptance-evidence.yaml can say verified-native or
reproduced, and each of its entries names its source. The matrix never adds
these columns together into one "installed" number.

Read-only: it runs nothing, downloads nothing and writes only its two outputs.
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "kiss"))

import yaml  # noqa: E402

from kiss_cli import ki_lock  # noqa: E402
from kiss_cli import ki_platform_lint as lint  # noqa: E402
from kiss_cli.catalog import Catalog  # noqa: E402

SOFTWARE_ORDER = ["verified-native", "lock-built", "user-supplied", "probe-only", "interpreter-only", "label-only", "stub",
                  "needs-user", "failed", "not-installed", "untested"]
SCIENCE_ORDER = ["reproduced", "not-reproduced", "untested"]
CONTRACT_ORDER = ["declared", "undeclared", "unsupported"]
ROUTE_ORDER = ["lock", "recipe", "manual", "stub", "none"]
DESKTOP_ORDER = ["installable", "unsupported (no lock)", "unsupported (contract)"]
LOCK_ORDER = ["proven", "manual", "proven-tool-only", "draft", "none"]
_ARCH = {"windows": "x86_64", "linux": "x86_64", "macos": "arm64"}
_INTERPRETER = re.compile(r"runnable \(pe\)\s+—\s+Python 3\.\d")
_NOTE_LABEL = re.compile(r"Latest recorded attempt: \*\*([a-z_-]+)\*\*(?: \(([0-9T:+\-]+))?")


def _load_yaml(path: Path | None) -> dict:
    if path is None or not path.is_file():
        return {}
    doc = yaml.safe_load(path.read_text(encoding="utf-8", errors="replace"))
    return doc if isinstance(doc, dict) else {}


def _load_json(path: Path | None) -> dict:
    if path is None or not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _load_jsonl(path: Path | None) -> list[dict]:
    if path is None or not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.strip():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    return rows


def classify_probe(result: str, probe: str) -> str:
    """One stress-snapshot row into a software status; never 'installed'."""
    if result == "installed":
        if _INTERPRETER.search(probe or ""):
            return "interpreter-only"
        if (probe or "").startswith("runnable"):
            return "probe-only"
        return "label-only"
    if result == "needs-user":
        return "needs-user"
    return "failed"


def classify_stress_jsonl(result: str) -> str:
    if result == "verified":
        return "probe-only"
    if result == "needs-user":
        return "needs-user"
    return "failed"


def note_label(ki_root: Path, platform: str) -> tuple[str | None, str | None]:
    path = ki_root / "docs" / f"install.{platform}.md"
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None, None
    match = _NOTE_LABEL.search(text)
    if not match:
        return ("hand-written", None) if text.strip() else (None, None)
    return match.group(1), match.group(2)


def software_status(ki, platform: str, *, evidence: dict | None, stress: dict | None,
                    jsonl: dict | None) -> tuple[str, str]:
    """Return (status, evidence description) with the strongest source first."""
    if evidence:
        return evidence["software"], f"{evidence['source']} ({evidence['date']})"
    if stress is not None and platform == "windows":
        status = classify_probe(stress.get("result", ""), stress.get("probe") or "")
        return status, f"windows install stress snapshot {stress.get('finished_at', '')[:10]}: {stress.get('result')}, probe {str(stress.get('probe') or '')[:60]!r}"
    if jsonl is not None and platform == "windows":
        return classify_stress_jsonl(jsonl.get("result", "")), f"stress run 2026-08-27: {jsonl.get('result')}"
    label, date = note_label(ki.root, platform)
    if label == "installed":
        return "label-only", f"docs/install.{platform}.md label ({date or 'undated'})"
    if label == "needs-user":
        return "needs-user", f"docs/install.{platform}.md label ({date or 'undated'})"
    if label == "hand-written":
        return "label-only", f"docs/install.{platform}.md hand-written note"
    return "untested", "no record"


def build(library: Path, *, platforms: list[str], stress_json: Path | None, stress_jsonl: Path | None,
          evidence_path: Path | None) -> dict:
    models_dir = library / "models"
    data_dir = library / "kiss" / "data_kis"
    legacy_dir = library / "kiss" / "manifests"
    catalog = Catalog(models_dir, data_dir=data_dir if data_dir.is_dir() else None)
    stress = {row["model"]: row for row in _load_json(stress_json).get("results", []) if row.get("model")}
    jsonl = {row["model"]: row for row in _load_jsonl(stress_jsonl) if row.get("model")}
    evidence: dict[tuple[str, str], dict] = {}
    for entry in _load_yaml(evidence_path).get("entries", []) or []:
        evidence[(entry["ki"], entry["platform"])] = entry
    rows = []
    for ki in catalog:
        meta = ki.meta or {}
        for platform in platforms:
            verdict = lint.verdict(ki.root, platform, name=ki.name, meta=meta,
                                   legacy_manifest=legacy_dir / f"{ki.name}.yaml")
            lock_state = ki_lock.describe(library, ki.name, platform, _ARCH[platform])
            # proven-tool-only: proven by tools/lock_prove.py but the Desktop cannot run it yet
            # (the lock provides its own interpreter, e.g. a conda environment).
            lock_status = ("manual" if lock_state.get("usable") and lock_state.get("status") == "manual" else
                           "proven" if lock_state.get("usable") else
                           "proven-tool-only" if lock_state.get("status") in {"proven", "manual"} else
                           "draft" if lock_state.get("present") else "none")
            ev = evidence.get((ki.name, platform))
            software, software_evidence = software_status(
                ki, platform, evidence=ev, stress=stress.get(ki.name), jsonl=jsonl.get(ki.name))
            science = (ev or {}).get("science", "untested")
            contract_detail = (ev or {}).get("contract")
            # Stage 8: what the Desktop shows on that platform. Only a proven (or
            # manual) lock is installable; everything else is unsupported there.
            desktop = ("installable" if lock_status in {"proven", "manual"} else
                       "unsupported (contract)" if verdict.status == "unsupported" else
                       "unsupported (no lock)")
            rows.append({
                "ki": ki.name, "platform": platform,
                "desktop": desktop,
                "route": "lock" if lock_status in {"proven", "manual"} else verdict.route,
                "lock": lock_status, "lock_file": lock_state.get("path"),
                "manifest": verdict.manifest,
                "contract": verdict.status, "blocking": len(verdict.blocking),
                "recorded_pass": verdict.recorded_pass,
                "blocking_codes": sorted({f.code for f in verdict.blocking}),
                "warnings": len([f for f in verdict.findings if f.severity == lint.WARN]),
                "contract_observed": contract_detail,
                "software": software, "software_evidence": software_evidence,
                "science": science,
                "science_evidence": f"{ev['source']} ({ev['date']})" if ev else "no record",
            })
    summary = {}
    for platform in platforms:
        subset = [r for r in rows if r["platform"] == platform]
        summary[platform] = {
            "kis": len(subset),
            "desktop": dict(collections.Counter(r["desktop"] for r in subset)),
            "route": dict(collections.Counter(r["route"] for r in subset)),
            "lock": dict(collections.Counter(r["lock"] for r in subset)),
            "contract": dict(collections.Counter(r["contract"] for r in subset)),
            "software": dict(collections.Counter(r["software"] for r in subset)),
            "science": dict(collections.Counter(r["science"] for r in subset)),
            "blocking_codes": dict(collections.Counter(
                code for r in subset for code in r["blocking_codes"])),
            "recorded_pass": len([r for r in subset if r["recorded_pass"]]),
            "conflicts": sorted(r["ki"] for r in subset
                                if r["contract"] == "unsupported" and r["software"] in {"probe-only", "verified-native"}),
        }
    return {
        "generated": dt.date.today().isoformat(),
        "meaning": {
            "desktop": "stage 8: what the Desktop shows on that platform; installable only with a proven or manual "
                       "lock, otherwise unsupported (no lock) or unsupported (contract); nothing is installed without a lock",
            "route": "what the library declares for the platform; lock means a proven installation lock exists",
            "lock": "proven, manual (the user supplies a gated file the host verifies), proven-tool-only (proven but Setup cannot rebind to the lock's own interpreter yet), draft or none under kiss/locks",
            "contract": "what ki_platform_lint reads from preflight_check.py and the manifest; unsupported = blocking findings",
            "software": "verified-native only from acceptance-evidence.yaml; lock-built = built here from pinned inputs; "
                        "probe-only/interpreter-only/label-only are not installations; stub = the preflight accepted a non-executable",
            "science": "reproduced only from acceptance-evidence.yaml",
        },
        "sources": {
            "stress_json": str(stress_json.relative_to(library)) if stress_json and stress_json.is_file() and stress_json.is_relative_to(library) else (str(stress_json.name) if stress_json else None),
            "stress_jsonl": stress_jsonl.name if stress_jsonl and stress_jsonl.is_file() else None,
            "evidence": str(evidence_path.relative_to(library)) if evidence_path and evidence_path.is_relative_to(library) else None,
        },
        "platforms": platforms,
        "summary": summary,
        "rows": rows,
    }


def _counts_line(counter: dict, order: list[str]) -> str:
    parts = [f"{key} {counter.get(key, 0)}" for key in order if counter.get(key)]
    return ", ".join(parts) or "none"


def render_markdown(matrix: dict) -> str:
    lines = ["# Acceptance matrix", "",
             f"Generated {matrix['generated']} by `tools/acceptance_matrix.py`. Regenerate it; do not edit by hand.", "",
             "Five separate columns per KI and platform. They are never added together:", "",
             "- **desktop**: what the Desktop shows on that platform (stage 8): `installable` only with a proven or "
             "manual lock; otherwise `unsupported (no lock)` or `unsupported (contract)`. Nothing is installed without a lock.",
             "- **route**: what the library declares (proven lock, recipe, manual, inferred stub, none).",
             "- **lock**: a proven lock under `kiss/locks` installs without any agent; `proven-tool-only` is proven by "
             "`tools/lock_prove.py` but provides its own interpreter, which Setup cannot rebind to yet; a draft is not used by the host.",
             "- **contract**: what `ki_platform_lint` reads from `preflight_check.py` and the manifest. "
             "`unsupported` means blocking findings for that platform; Setup refuses to start an agent there.",
             "- **software**: `verified-native` only from `docs/acceptance-evidence.yaml`. "
             "`probe-only` is a passed preflight or a `--version` answer; `interpreter-only` is a Python interpreter starting; "
             "`label-only` is an install note with no probe; `stub` is a preflight that accepted a non-executable "
             "(the host now refuses these, see stage 3). None of these is an installation. "
             "`lock-built` is a product built on the machine from a lock's pinned inputs whose bytes are not pinned.",
             "- **science**: `reproduced` only from `docs/acceptance-evidence.yaml`.", ""]
    for platform in matrix["platforms"]:
        s = matrix["summary"][platform]
        lines += [f"## {lint.PLATFORM_LABELS[platform]} summary ({s['kis']} KIs)", "",
                  "| Column | Counts |", "| --- | --- |",
                  f"| desktop | {_counts_line(s.get('desktop', {}), DESKTOP_ORDER)} |",
                  f"| route | {_counts_line(s['route'], ROUTE_ORDER)} |",
                  f"| lock | {_counts_line(s['lock'], LOCK_ORDER)} |",
                  f"| contract | {_counts_line(s['contract'], CONTRACT_ORDER)} |",
                  f"| software | {_counts_line(s['software'], SOFTWARE_ORDER)} |",
                  f"| science | {_counts_line(s['science'], SCIENCE_ORDER)} |", ""]
        if s["blocking_codes"]:
            codes = ", ".join(f"{code} {n}" for code, n in sorted(s["blocking_codes"].items(), key=lambda kv: -kv[1]))
            lines += [f"Blocking contract findings: {codes}.", ""]
    for platform in matrix["platforms"]:
        lines += [f"## {lint.PLATFORM_LABELS[platform]} rows", "",
                  "| KI | desktop | route | lock | contract | blocking | software | science | software evidence |",
                  "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        for row in sorted((r for r in matrix["rows"] if r["platform"] == platform), key=lambda r: r["ki"].lower()):
            blocking = ", ".join(row["blocking_codes"]) if row["blocking_codes"] else "-"
            lines.append(f"| {row['ki']} | {row.get('desktop', '')} | {row['route']} | {row['lock']} | {row['contract']} | {blocking} | "
                         f"{row['software']} | {row['science']} | {row['software_evidence'].replace('|', '/')} |")
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--library", type=Path, default=ROOT, help="repository root holding models/ and kiss/")
    parser.add_argument("--platforms", default="windows,macos,linux")
    parser.add_argument("--stress-json", type=Path, default=None,
                        help="defaults to <library>/docs/WINDOWS_INSTALL_STRESS_2026-09-07.json when present")
    parser.add_argument("--stress-jsonl", type=Path, default=None, help="optional results.jsonl of a batch run")
    parser.add_argument("--evidence", type=Path, default=None,
                        help="defaults to <library>/docs/acceptance-evidence.yaml when present")
    parser.add_argument("--out-json", type=Path, default=None, help="defaults to <library>/docs/acceptance-matrix.json")
    parser.add_argument("--out-md", type=Path, default=None, help="defaults to <library>/docs/ACCEPTANCE-MATRIX.md")
    args = parser.parse_args(argv)
    library = args.library.resolve()
    stress_json = args.stress_json or library / "docs" / "WINDOWS_INSTALL_STRESS_2026-09-07.json"
    evidence = args.evidence or library / "docs" / "acceptance-evidence.yaml"
    matrix = build(library, platforms=[p.strip() for p in args.platforms.split(",") if p.strip()],
                   stress_json=stress_json if stress_json.is_file() else None,
                   stress_jsonl=args.stress_jsonl, evidence_path=evidence if evidence.is_file() else None)
    out_json = args.out_json or library / "docs" / "acceptance-matrix.json"
    out_md = args.out_md or library / "docs" / "ACCEPTANCE-MATRIX.md"
    out_json.write_text(json.dumps(matrix, indent=2, sort_keys=False) + "\n", encoding="utf-8", newline="\n")
    out_md.write_text(render_markdown(matrix), encoding="utf-8", newline="\n")
    for platform in matrix["platforms"]:
        s = matrix["summary"][platform]
        print(f"{platform}: {s['kis']} KIs; contract {s['contract']}; software {s['software']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
