"""The forge builds once, packages deterministically, and emits a byte-pinned prebuilt lock the host prefers."""
import copy
import hashlib
import importlib.util
import json
import os
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from kiss_cli import gui, install, ki_lock, lock_install
from .test_ki_lock import GOOD
from .test_lock_install import PROBE_SCRIPT, PRODUCT_NAME, artifact, build_lock, lock_doc, make_zip, offline  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]
FORGE = ROOT / "tools" / "forge.py"
WORKFLOW = ROOT / ".github" / "workflows" / "forge-windows.yml"
PE = b"MZ" + b"\x90" * 70


def load_forge():
    spec = importlib.util.spec_from_file_location("forge", FORGE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def build_lock_doc(tmp_path, offline):
    """A proven build lock whose build step writes the product, a DLL and a data tree."""
    source = make_zip({"src/README": b"source"})
    offline["https://example.invalid/src.zip"] = source
    build = ("import pathlib\n"
             "pathlib.Path('bin').mkdir(exist_ok=True)\n"
             f"pathlib.Path('bin/{PRODUCT_NAME}').write_bytes({PROBE_SCRIPT.encode()!r})\n"
             "pathlib.Path('bin/libdemo.dll').write_bytes(b'MZ' + b'd' * 20)\n"
             "pathlib.Path('bin/scratch.OUT').write_text('junk')\n"
             "pathlib.Path('data/sub').mkdir(parents=True, exist_ok=True)\n"
             "pathlib.Path('data/sub/table.csv').write_text('a,b')\n"
             "pathlib.Path('data/README').write_text('data')\n")
    product_bytes = PROBE_SCRIPT.encode()
    doc = lock_doc(status="proven", artifacts=[artifact("source", "https://example.invalid/src.zip", source)],
                   build={"steps": [{"command": [sys.executable, "-c", build]}]},
                   forge={"include": ["data"]})
    doc["product"].update(sha256=hashlib.sha256(product_bytes).hexdigest(), size=len(product_bytes),
                          runtime_closure=["bin/libdemo.dll"])
    doc["python"] = {"requirements": ["numpy==2.1.0"]}
    return doc


def write_lock(tmp_path, doc, name="windows-x86_64.yaml"):
    locks = tmp_path / "library" / "kiss" / "locks" / "Demo"
    locks.mkdir(parents=True, exist_ok=True)
    path = locks / name
    path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return path


# ------------------------------------------------------------------- schema

def test_forge_include_is_validated():
    doc = copy.deepcopy(GOOD)
    doc["forge"] = {"include": ["source/repo/Data"]}
    lock, errors = ki_lock.validate(doc)
    assert errors == [] and lock.forge == {"include": ["source/repo/Data"]} and not lock.prebuilt
    for bad in ({"include": ["../x"]}, {"include": "data"}, ["data"]):
        doc["forge"] = bad
        lock, errors = ki_lock.validate(doc)
        assert lock is None and any("forge" in e for e in errors), (bad, errors)


def test_host_prefers_a_proven_prebuilt_lock_over_the_build_lock(tmp_path):
    library = tmp_path / "library"
    build = write_lock(tmp_path, GOOD)
    assert ki_lock.lock_path(library, "Demo", "windows", "x86_64") == build
    prebuilt_doc = {**copy.deepcopy(GOOD), "build": {"steps": []}, "status": "draft"}
    prebuilt_doc["product"].pop("sha256")
    prebuilt_doc["product"].pop("size")
    prebuilt = write_lock(tmp_path, prebuilt_doc, "windows-x86_64.prebuilt.yaml")
    # A draft prebuilt is never preferred; the forge consumes the build lock only.
    assert ki_lock.lock_path(library, "Demo", "windows", "x86_64") == build
    assert ki_lock.lock_path(library, "Demo", "windows", "x86_64", prebuilt=False) == build
    assert ki_lock.lock_path(library, "Demo", "windows", "x86_64", prebuilt=True) == prebuilt
    proven_prebuilt = {**copy.deepcopy(GOOD), "build": {"steps": []}}
    write_lock(tmp_path, proven_prebuilt, "windows-x86_64.prebuilt.yaml")
    assert ki_lock.lock_path(library, "Demo", "windows", "x86_64") == prebuilt
    assert ki_lock.lock_path(library, "Demo", "windows", "x86_64", prebuilt=False) == build
    found = ki_lock.find(library, "Demo", "windows", "x86_64")
    assert found.prebuilt and found.build == [] and found.proven
    described = ki_lock.describe(library, "Demo", "windows", "x86_64")
    assert described["prebuilt"] and described["usable"] and described["path"] == "windows-x86_64.prebuilt.yaml"


# ------------------------------------------------------------------- forging

def test_forge_packages_deterministically_and_self_checks(offline, tmp_path):
    forge = load_forge()
    doc = build_lock_doc(tmp_path, offline)
    lock_path = write_lock(tmp_path, doc)
    reports = []
    for n in (1, 2):
        reports.append(forge.forge(lock_path, prefix=tmp_path / f"prefix{n}", cache=tmp_path / "cache",
                                   out=tmp_path / f"out{n}", tag="forge-test", repository="owner/repo",
                                   python=sys.executable, emit=lambda line: None))
    first, second = reports
    assert first["ok"] and second["ok"], (first["self_check"], second["self_check"])
    assert first["asset_sha256"] == second["asset_sha256"], "two forges of the same lock must give identical bytes"
    archive = tmp_path / "out1" / f"Demo-{doc['platform']}-x86_64.zip"
    assert archive.is_file() and first["asset_sha256"] == hashlib.sha256(archive.read_bytes()).hexdigest()
    with zipfile.ZipFile(archive) as zf:
        names = zf.namelist()
        assert names == sorted(names)
        assert f"bin/{PRODUCT_NAME}" in names and "bin/libdemo.dll" in names
        assert "data/sub/table.csv" in names and "data/README" in names
        assert "bin/scratch.OUT" not in names and "src/README" not in names, "only the product tree is shipped"
        assert all(info.date_time == forge.ZIP_TIME for info in zf.infolist())
        manifest = json.loads(zf.read(forge.MANIFEST_NAME))
    assert manifest["forged_from"]["lock"] == f"Demo {doc['platform']}-x86_64 lock (proven, 2026-11-17)"
    assert manifest["forged_from"]["artifacts"][0]["name"] == "source"
    assert manifest["product"]["sha256"] == doc["product"]["sha256"]
    assert set(manifest["files"]) == set(names) - {forge.MANIFEST_NAME}
    checksum = (tmp_path / "out1" / (archive.name + ".sha256")).read_text(encoding="utf-8")
    assert checksum.split()[0] == first["asset_sha256"]
    prebuilt = yaml.safe_load((tmp_path / "out1" / f"Demo.{doc['platform']}-x86_64.prebuilt.yaml").read_text(encoding="utf-8"))
    assert prebuilt["status"] == "draft" and prebuilt["build"] == {"steps": []}
    assert prebuilt["artifacts"] == [{"name": "prebuilt", "kind": "archive",
                                      "url": f"https://github.com/owner/repo/releases/download/forge-test/{archive.name}",
                                      "sha256": first["asset_sha256"], "size": archive.stat().st_size, "extract": True}]
    assert prebuilt["product"]["sha256"] == doc["product"]["sha256"] and prebuilt["product"]["verify"] == "bytes"
    assert prebuilt["product"]["runtime_closure"] == ["bin/libdemo.dll"]
    assert prebuilt["provenance"]["forged_from"]["lock_sha256"] == hashlib.sha256(lock_path.read_bytes()).hexdigest()
    assert "python" in prebuilt and prebuilt["python"]["requirements"] == doc["python"]["requirements"]
    # The prebuilt lock validates as a proven lock once the asset is published and recorded.
    lock, errors = ki_lock.validate({**prebuilt, "status": "proven"})
    assert errors == [] and lock.proven and lock.byte_pinned and lock.build == []
    assert not (tmp_path / "out1" / "self-check-Demo").exists()


def test_forge_refuses_a_non_empty_prefix_a_package_lock_and_a_missing_include(offline, tmp_path):
    forge = load_forge()
    doc = build_lock_doc(tmp_path, offline)
    lock_path = write_lock(tmp_path, doc)
    (tmp_path / "busy").mkdir()
    (tmp_path / "busy" / "x").write_text("x")
    with pytest.raises(SystemExit, match="empty prefix"):
        forge.forge(lock_path, prefix=tmp_path / "busy", cache=tmp_path / "cache", out=tmp_path / "out",
                    tag="t", repository="o/r", python=sys.executable, emit=lambda line: None)
    doc["forge"] = {"include": ["never/produced"]}
    with pytest.raises(FileNotFoundError, match="never/produced"):
        forge.forge(write_lock(tmp_path, doc), prefix=tmp_path / "p2", cache=tmp_path / "cache", out=tmp_path / "out",
                    tag="t", repository="o/r", python=sys.executable, emit=lambda line: None)
    package = copy.deepcopy(GOOD)
    package["artifacts"] = []
    package["build"] = {"steps": []}
    package["product"] = {"kind": "package", "module": "demo", "python_probe": ["-c", "print(1)"], "expect_python_output": "1"}
    with pytest.raises(SystemExit, match="file products only"):
        forge.forge(write_lock(tmp_path, package), prefix=tmp_path / "p3", cache=tmp_path / "cache", out=tmp_path / "out",
                    tag="t", repository="o/r", python=sys.executable, emit=lambda line: None)


def test_prebuilt_asset_installs_through_the_lock_runner_without_building(offline, tmp_path):
    """The Desktop route: download the forged zip, verify bytes, no toolchain, no build steps."""
    forge = load_forge()
    doc = build_lock_doc(tmp_path, offline)
    report = forge.forge(write_lock(tmp_path, doc), prefix=tmp_path / "prefix", cache=tmp_path / "cache",
                         out=tmp_path / "out", tag="forge-test", repository="owner/repo",
                         python=sys.executable, emit=lambda line: None)
    assert report["ok"]
    archive = tmp_path / "out" / report["asset"]
    prebuilt = yaml.safe_load((tmp_path / "out" / report["prebuilt_lock"]).read_text(encoding="utf-8"))
    offline[prebuilt["artifacts"][0]["url"]] = archive.read_bytes()
    lock = build_lock({**prebuilt, "status": "proven"})
    step, binary = lock_install.acquire(lock, tmp_path / "desktop", sys.executable, {}, cache=tmp_path / "desktop-cache")
    assert step.ok, step.detail
    assert binary == tmp_path / "desktop" / "bin" / PRODUCT_NAME
    assert "matches the lock" in step.detail and "build step" not in step.detail
    assert (tmp_path / "desktop" / "data" / "sub" / "table.csv").is_file()
    assert not (tmp_path / "desktop" / ".toolchain").exists()


def test_lock_prove_accepts_a_lock_file(offline, tmp_path, monkeypatch, capsys):
    spec = importlib.util.spec_from_file_location("lock_prove", ROOT / "tools" / "lock_prove.py")
    prove = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(prove)
    doc = build_lock_doc(tmp_path, offline)
    doc["status"] = "draft"
    doc["product"].pop("sha256")
    doc["product"].pop("size")
    path = tmp_path / "candidate.prebuilt.yaml"
    path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    monkeypatch.setattr(prove.lock_install, "_download", lock_install._download)
    code = prove.main(["--lock-file", str(path), "--prefix", str(tmp_path / "prove"), "--cache", str(tmp_path / "cache"),
                       "--python", sys.executable, "--record", "--report", str(tmp_path / "report.json")])
    assert code == 0, capsys.readouterr().out
    recorded = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert recorded["status"] == "proven" and recorded["product"]["sha256"] == hashlib.sha256(PROBE_SCRIPT.encode()).hexdigest()
    with pytest.raises(SystemExit):
        prove.main(["--prefix", str(tmp_path / "p")])


# ------------------------------------------------------------------- workflow

def test_forge_workflow_is_well_formed_and_never_edits_the_library():
    text = WORKFLOW.read_text(encoding="utf-8")
    workflow = yaml.safe_load(text)
    assert set(workflow["jobs"]) == {"plan", "forge", "prove-all-locks"}
    trigger = workflow[True] if True in workflow else workflow["on"]
    assert set(trigger["workflow_dispatch"]["inputs"]) == {"tag", "models", "prove_all"}
    forge_job = workflow["jobs"]["forge"]
    assert forge_job["runs-on"] == "windows-latest" and forge_job["needs"] == "plan"
    assert "fromJSON(needs.plan.outputs.forge)" in forge_job["strategy"]["matrix"]["model"]
    steps = " ".join(step.get("run", "") for step in forge_job["steps"])
    assert "tools/forge.py" in steps and "gh release upload" in steps and "tools/lock_prove.py --lock-file" in steps
    assert "git commit" not in text and "git push" not in text, "a maintainer commits the proven prebuilt lock"
    assert workflow["permissions"] == {"contents": "write"}
    prove_job = workflow["jobs"]["prove-all-locks"]
    assert "--install-python-requirements" in " ".join(step.get("run", "") for step in prove_job["steps"])
