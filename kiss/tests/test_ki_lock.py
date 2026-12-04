"""A lock is a complete, hash-pinned installation contract or it is not a lock."""
import copy

import pytest
import yaml

from kiss_cli import ki_lock

SHA = "a" * 64
GOOD = {
    "kiss_lock_version": 1, "model": "Demo", "platform": "windows", "architecture": "x86_64",
    "status": "proven", "generated": "2026-11-17",
    "provenance": {"method": "fixture"},
    "artifacts": [{"name": "release", "kind": "archive", "url": "https://example.invalid/demo.zip",
                   "sha256": SHA, "size": 10}],
    "toolchain": [],
    "build": {"steps": [{"command": ["make", "all"], "cwd": "src", "env": {"CC": "gcc"}}]},
    "product": {"path": "bin/demo.exe", "sha256": "b" * 64, "size": 5, "version_probe": ["--version"],
                "expect_output": r"Demo \d", "runtime_closure": ["bin/libdemo.dll"]},
    "python": {"requirements": ["numpy==2.1.0", "git+https://example.invalid/x.git@0123456789ab"]},
}


def test_good_lock_validates_and_is_proven():
    lock, errors = ki_lock.validate(GOOD)
    assert errors == [] and lock.proven
    assert lock.artifacts[0].extract is True and lock.build[0].cwd == "src"
    assert lock.product.runtime_closure == ["bin/libdemo.dll"]
    assert lock.python_requirements[0] == "numpy==2.1.0"
    assert "Demo windows-x86_64 lock (proven, 2026-11-17)" == lock.identity


@pytest.mark.parametrize("mutate,message", [
    (lambda d: d.update(kiss_lock_version=2), "kiss_lock_version"),
    (lambda d: d.update(platform="plan9"), "platform"),
    (lambda d: d.update(architecture="mips"), "architecture"),
    (lambda d: d.update(status="observed"), "status"),
    (lambda d: d.update(generated="yesterday"), "generated"),
    (lambda d: d.update(provenance={}), "provenance"),
    (lambda d: d.update(artifacts=[]), "artifacts"),
    (lambda d: d["artifacts"][0].update(url="http://example.invalid/demo.zip"), "https"),
    (lambda d: d["artifacts"][0].update(sha256="ABC"), "sha256"),
    (lambda d: d["artifacts"][0].update(size=0), "size"),
    (lambda d: d["artifacts"][0].pop("size"), "every artifact size"),
    (lambda d: d["artifacts"][0].update(kind="git"), "kind"),
    (lambda d: d["artifacts"][0].update(kind="file"), "member"),
    (lambda d: d["build"]["steps"][0].update(command="make all"), "command"),
    (lambda d: d["build"]["steps"][0].update(cwd="../outside"), "cwd"),
    (lambda d: d["product"].update(path="C:/absolute/demo.exe"), "product.path"),
    (lambda d: d["product"].update(path="../demo.exe"), "product.path"),
    (lambda d: d["product"].pop("sha256"), "proven lock must record"),
    (lambda d: d["product"].update(expect_output="("), "regex"),
    (lambda d: d["product"].update(runtime_closure=["/abs"]), "runtime_closure"),
    (lambda d: d["python"].update(requirements=["numpy"]), "pinned"),
    (lambda d: d.update(toolchain=[{"name": "release", "url": "https://x/y.zip", "sha256": SHA, "size": 1}]), "unique"),
])
def test_every_invalid_shape_is_named(mutate, message):
    doc = copy.deepcopy(GOOD)
    mutate(doc)
    lock, errors = ki_lock.validate(doc)
    assert lock is None and any(message in e for e in errors), errors


def test_draft_lock_loads_only_when_allowed(tmp_path):
    doc = copy.deepcopy(GOOD)
    doc["status"] = "draft"
    doc["product"].pop("sha256")
    doc["product"].pop("size")
    path = tmp_path / "windows-x86_64.yaml"
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    with pytest.raises(ki_lock.LockError, match="draft"):
        ki_lock.load(path)
    lock = ki_lock.load(path, allow_draft=True)
    assert not lock.proven and lock.path == path


def test_find_and_describe_follow_the_library_layout(tmp_path):
    library = tmp_path / "library"
    base = ki_lock.locks_dir(library) / "Demo"
    base.mkdir(parents=True)
    assert ki_lock.find(library, "Demo", "windows", "x86_64") is None
    assert ki_lock.describe(library, "Demo", "windows", "x86_64") == {
        "present": False, "usable": False, "path": None, "errors": []}
    (base / "windows.yaml").write_text(yaml.safe_dump(GOOD), encoding="utf-8")
    lock = ki_lock.find(library, "Demo", "windows", "x86_64")
    assert lock is not None and lock.path.name == "windows.yaml"
    specific = copy.deepcopy(GOOD)
    specific["generated"] = "2026-11-18"
    (base / "windows-x86_64.yaml").write_text(yaml.safe_dump(specific), encoding="utf-8")
    assert ki_lock.find(library, "Demo", "windows", "x86_64").generated == "2026-11-18"
    assert ki_lock.find(library, "Demo", "linux", "x86_64") is None
    (base / "linux-x86_64.yaml").write_text("kiss_lock_version: 1\n", encoding="utf-8")
    described = ki_lock.describe(library, "Demo", "linux", "x86_64")
    assert described["present"] and not described["usable"] and described["errors"]


def test_host_mapping_is_normalised():
    assert ki_lock.host_platform() in {"windows", "macos", "linux", ""}
    assert ki_lock.host_architecture() in {"x86_64", "arm64"} or ki_lock.host_architecture()


def test_draft_may_omit_artifact_sizes_until_proven():
    doc = copy.deepcopy(GOOD)
    doc["status"] = "draft"
    doc["artifacts"][0].pop("size")
    doc["product"].pop("sha256")
    lock, errors = ki_lock.validate(doc)
    assert errors == [] and lock.artifacts[0].size is None and not lock.proven


def test_probe_verification_needs_a_declared_irreproducible_build():
    doc = copy.deepcopy(GOOD)
    doc["product"]["verify"] = "probe"
    lock, errors = ki_lock.validate(doc)
    assert lock is None and any("reproducible: false" in e for e in errors)
    doc["build"] = {"steps": doc["build"]["steps"], "reproducible": False}
    lock, errors = ki_lock.validate(doc)
    assert lock is None and any("build.reason" in e for e in errors)
    doc["build"]["reason"] = "gfortran embeds absolute source paths"
    doc["product"].pop("sha256")
    doc["product"].pop("size")
    lock, errors = ki_lock.validate(doc)
    assert errors == [] and lock.proven and not lock.byte_pinned
    assert lock.build_meta.reproducible is False and "gfortran" in lock.build_meta.reason
    doc["build"]["steps"] = []
    lock, errors = ki_lock.validate(doc)
    assert lock is None and any("only for build locks" in e for e in errors)
    doc["build"]["steps"] = GOOD["build"]["steps"]
    doc["product"].pop("expect_output")
    lock, errors = ki_lock.validate(doc)
    assert lock is None and any("expect_output" in e for e in errors)
