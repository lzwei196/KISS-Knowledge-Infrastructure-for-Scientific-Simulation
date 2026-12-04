"""The acceptance matrix never turns a probe, a label or an agent claim into an installation."""
import importlib.util
import json
from pathlib import Path

import yaml

SCRIPT = Path(__file__).resolve().parents[2] / "tools" / "acceptance_matrix.py"


def load_script():
    spec = importlib.util.spec_from_file_location("acceptance_matrix", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_ki(models, name, preflight, *, repo_url=None, language="fortran", manifests=None, note=None):
    root = models / name
    root.mkdir(parents=True)
    (root / "SKILL.md").write_text(f"# {name}\n", encoding="utf-8")
    (root / "preflight_check.py").write_text(preflight, encoding="utf-8")
    identity = {"model_id": name, "language": language, "implementation": {"id": name.lower(), "version": "1.0"}}
    if repo_url:
        identity["repo_url"] = repo_url
    (root / "dag.yaml").write_text(yaml.safe_dump({"template_version": "3.5", "identity": identity}), encoding="utf-8")
    for rel, doc in (manifests or {}).items():
        (root / rel).write_text(yaml.safe_dump(doc), encoding="utf-8")
    if note:
        (root / "docs").mkdir()
        (root / "docs" / "install.windows.md").write_text(note, encoding="utf-8")
    return root


def test_matrix_classifies_routes_contracts_and_evidence_separately(tmp_path):
    module = load_script()
    library = tmp_path / "library"
    models = library / "models"
    write_ki(models, "Clean", 'P = "KISSPATH_PYTHON_ENV/bin/python"\n', manifests={"kiss.windows.yaml": {
        "model": "Clean", "verified": "observed", "binary_type": "PE32",
        "acquire": {"strategy": "download", "url": "https://example.invalid/clean.zip"}}})
    write_ki(models, "Linuxy", 'import subprocess\nsubprocess.run(["ldd", "x"])\n', repo_url="https://example.invalid/l.git",
             note="Latest recorded attempt: **needs-user** (2026-09-05T01:00:00+08:00; 10 seconds).\n")
    write_ki(models, "Recorded", 'import subprocess\nsubprocess.run(["ldd", "x"])\n',
             note="Latest recorded attempt: **installed** (2026-09-05T01:00:00+08:00; 10 seconds).\n")
    write_ki(models, "Pyonly", 'print("ok")\n', language="python")
    write_ki(models, "Quiet", 'print("ok")\n')
    locks = library / "kiss" / "locks" / "Clean"
    locks.mkdir(parents=True)
    (locks / "windows-x86_64.yaml").write_text(yaml.safe_dump({
        "kiss_lock_version": 1, "model": "Clean", "platform": "windows", "architecture": "x86_64",
        "status": "proven", "generated": "2026-11-17", "provenance": {"method": "fixture"},
        "artifacts": [{"name": "release", "kind": "archive", "url": "https://example.invalid/clean.zip",
                       "sha256": "a" * 64, "size": 10}],
        "product": {"path": "bin/clean.exe", "sha256": "b" * 64, "size": 5}}), encoding="utf-8")
    (locks / "macos-arm64.yaml").write_text("kiss_lock_version: 1\nstatus: draft\n", encoding="utf-8")
    (library / "docs").mkdir()
    (library / "docs" / "stress.json").write_text(json.dumps({"results": [
        {"model": "Clean", "result": "installed", "probe": "runnable (pe) — clean 1.0", "finished_at": "2026-09-06T00:00:00"},
        {"model": "Linuxy", "result": "installed", "probe": "runnable (pe) — Python 3.13.5", "finished_at": "2026-09-06T00:00:00"},
        {"model": "Pyonly", "result": "needs-user", "probe": "not found", "finished_at": "2026-09-06T00:00:00"},
    ]}), encoding="utf-8")
    (library / "docs" / "evidence.yaml").write_text(yaml.safe_dump({"entries": [
        {"ki": "Clean", "platform": "windows", "software": "verified-native", "contract": "passed",
         "science": "reproduced", "source": "docs/TEST.md", "date": "2026-10-17"}]}), encoding="utf-8")
    out_json, out_md = tmp_path / "m.json", tmp_path / "m.md"
    assert module.main(["--library", str(library), "--stress-json", str(library / "docs" / "stress.json"),
                        "--evidence", str(library / "docs" / "evidence.yaml"),
                        "--out-json", str(out_json), "--out-md", str(out_md)]) == 0
    matrix = json.loads(out_json.read_text(encoding="utf-8"))
    rows = {(r["ki"], r["platform"]): r for r in matrix["rows"]}
    clean = rows[("Clean", "windows")]
    assert clean["route"] == "lock" and clean["lock"] == "proven" and clean["contract"] == "declared"
    assert rows[("Clean", "macos")]["lock"] == "draft" and rows[("Clean", "macos")]["route"] != "lock"
    assert rows[("Quiet", "windows")]["lock"] == "none"
    assert matrix["summary"]["windows"]["lock"] == {"proven": 1, "none": 4}
    # Stage 8: the Desktop column. Only a proven lock is installable; the rest is unsupported there.
    assert clean["desktop"] == "installable"
    assert rows[("Linuxy", "windows")]["desktop"] == "unsupported (contract)"
    assert rows[("Quiet", "windows")]["desktop"] == "unsupported (no lock)"
    assert matrix["summary"]["windows"]["desktop"] == {"installable": 1, "unsupported (no lock)": 3,
                                                      "unsupported (contract)": 1}
    assert "| desktop |" in out_md.read_text(encoding="utf-8")
    assert clean["software"] == "verified-native" and clean["science"] == "reproduced"
    linuxy = rows[("Linuxy", "windows")]
    assert linuxy["route"] == "stub" and linuxy["contract"] == "unsupported"
    assert linuxy["blocking_codes"] == ["linux-linker-probe"]
    assert linuxy["software"] == "interpreter-only" and linuxy["science"] == "untested"
    assert rows[("Linuxy", "linux")]["contract"] == "undeclared"
    assert rows[("Pyonly", "windows")]["software"] == "needs-user" and rows[("Pyonly", "windows")]["route"] == "stub"
    quiet = rows[("Quiet", "windows")]
    assert quiet["route"] == "none" and quiet["software"] == "untested"
    recorded = rows[("Recorded", "windows")]
    assert recorded["contract"] == "undeclared" and recorded["blocking"] == 0
    assert recorded["recorded_pass"] == "docs/install.windows.md records an installed attempt"
    assert recorded["software"] == "label-only"
    assert rows[("Clean", "macos")]["software"] == "untested"
    summary = matrix["summary"]["windows"]
    assert summary["contract"] == {"declared": 1, "unsupported": 1, "undeclared": 3}
    assert summary["software"] == {"verified-native": 1, "interpreter-only": 1, "needs-user": 1,
                                   "untested": 1, "label-only": 1}
    assert summary["recorded_pass"] == 2 and summary["conflicts"] == []
    assert "installed" not in json.dumps(summary)
    text = out_md.read_text(encoding="utf-8")
    assert "| Linuxy | unsupported (contract) | stub | none | unsupported | linux-linker-probe | interpreter-only | untested |" in text
    assert "never added together" in text
    assert str(tmp_path) not in text


def test_probe_classification_rules():
    module = load_script()
    assert module.classify_probe("installed", "runnable (pe) — Python 3.13.5") == "interpreter-only"
    assert module.classify_probe("installed", "runnable (python package) — all declared imports") == "probe-only"
    assert module.classify_probe("installed", "runnable (script) — usage: run.py") == "probe-only"
    assert module.classify_probe("installed", "") == "label-only"
    assert module.classify_probe("needs-user", "not found") == "needs-user"
    assert module.classify_probe("failed", "") == "failed"
    assert module.classify_stress_jsonl("verified") == "probe-only"
    assert module.classify_stress_jsonl("timeout") == "failed"
