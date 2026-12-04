"""Package-kind products, Python probes, probe environments and lock-provided interpreters."""
import copy
import hashlib
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from kiss_cli import gui, install, install_verdict as iv, ki_lock, lock_install
from .test_ki_lock import GOOD
from .test_lock_install import artifact, build_lock, lock_doc, make_zip, offline  # noqa: F401 - fixture

PE = b"MZ" + b"\x90" * 70


def package_doc(**overrides):
    doc = copy.deepcopy(GOOD)
    doc["artifacts"] = []
    doc["build"] = {"steps": []}
    doc["product"] = {"kind": "package", "module": "demo_locked",
                      "python_probe": ["-c", "import demo_locked; print('demo', demo_locked.VERSION)"],
                      "expect_python_output": r"demo 1\.0"}
    doc["python"] = {"requirements": ["demo_locked==1.0"]}
    doc.update(overrides)
    return doc


# ---------------------------------------------------------------------- schema

def test_package_product_validates_and_is_proven_without_bytes():
    lock, errors = ki_lock.validate(package_doc())
    assert errors == [] and lock.proven and not lock.byte_pinned and lock.host_installable
    assert lock.product.kind == "package" and lock.product.verify == "package" and lock.product.module == "demo_locked"


@pytest.mark.parametrize("mutate, message", [
    (lambda d: d["product"].pop("module"), "product.module"),
    (lambda d: d["product"].update(module="not a module!"), "product.module"),
    (lambda d: d["product"].pop("python_probe"), "python_probe"),
    (lambda d: d["product"].pop("expect_python_output"), "python_probe"),
    (lambda d: d["product"].update(verify="bytes"), "verify: package"),
    (lambda d: d["product"].update(version_probe=["--version"]), "no file to run"),
    (lambda d: d["product"].update(expect_python_output="("), "expect_python_output"),
    (lambda d: d["product"].update(probe_env={"PATH": "not-a-list"}), "probe_env.PATH"),
    (lambda d: d["product"].update(probe_env={"1bad": "x"}), "invalid variable name"),
    (lambda d: d["product"].update(probe_env={"X": ["list"]}), "probe_env.X"),
    (lambda d: d["python"].update(interpreter="C:/absolute/python.exe"), "python.interpreter"),
    (lambda d: d["python"].update(interpreter="../python.exe"), "python.interpreter"),
])
def test_package_and_probe_fields_are_validated(mutate, message):
    doc = package_doc()
    mutate(doc)
    lock, errors = ki_lock.validate(doc)
    assert lock is None and any(message in e for e in errors), errors


def test_file_product_with_a_lock_interpreter_is_offered_by_setup(tmp_path):
    doc = copy.deepcopy(GOOD)
    doc["product"].update(python_probe=["-c", "print('ok')"], expect_python_output="ok",
                          probe_env={"PATH": ["$PREFIX/env/Library/bin"], "ESMFMKFILE": "$PREFIX/env/lib/esmf.mk"})
    doc["python"] = {"interpreter": "env/python.exe"}
    lock, errors = ki_lock.validate(doc)
    assert errors == [] and lock.proven and lock.host_installable, "stage 7: the engine binds to the lock's interpreter"
    assert lock.python_interpreter == "env/python.exe" and lock.product.probe_env["PATH"] == ["$PREFIX/env/Library/bin"]
    locks = tmp_path / "kiss" / "locks" / "Demo"
    locks.mkdir(parents=True)
    import yaml
    (locks / f"{ki_lock.host_platform()}-{ki_lock.host_architecture()}.yaml").write_text(
        yaml.safe_dump(doc), encoding="utf-8")
    described = ki_lock.describe(tmp_path, "Demo")
    assert described["present"] and described["usable"] and described["status"] == "proven" and described["errors"] == []
    assert described["identity"] == lock.identity and described["artifacts"] == 1 and described["python_pins"] == 0
    handler = object.__new__(gui.Handler)
    handler.repo_root = handler.library_root = tmp_path
    handler._workdir = lambda ki: tmp_path / "work"
    assert handler._lock_for(SimpleNamespace(name="Demo")).identity == lock.identity
    assert handler._lock_state(SimpleNamespace(name="Demo"))["usable"] is True
    assert handler._lock_state(SimpleNamespace(name="Nothing")) is None


# ---------------------------------------------------------------------- runner

def fake_site(tmp_path, version="1.0"):
    site = tmp_path / "site"
    site.mkdir(exist_ok=True)
    (site / "demo_locked.py").write_text(f"VERSION = {version!r}\n", encoding="utf-8")
    return site


def test_package_product_is_verified_by_import_with_the_workspace_interpreter(offline, tmp_path):
    site = fake_site(tmp_path)
    lock = build_lock(package_doc())
    env = {"PYTHONPATH": str(site)}
    # -I ignores PYTHONPATH by design, so the probe sees only what the interpreter really has.
    step, binary = lock_install.acquire(lock, tmp_path / "prefix", sys.executable, env)
    assert not step.ok and "python probe" in step.detail
    doc = package_doc()
    doc["product"]["python_probe"] = ["-c", f"import sys; sys.path.insert(0, {str(site)!r}); "
                                            "import demo_locked; print('demo', demo_locked.VERSION)"]
    lock = build_lock(doc)
    step, binary = lock_install.acquire(lock, tmp_path / "prefix2", sys.executable, {})
    assert not step.ok and "did not report an importable file" in step.detail, step.detail


def test_package_product_records_the_module_file_and_the_host_rehashes_it(tmp_path, monkeypatch):
    site = fake_site(tmp_path)
    monkeypatch.setattr(lock_install, "_module_file", lambda interpreter, module, env: (str(site / "demo_locked.py"), ""))
    doc = package_doc()
    doc["product"]["python_probe"] = ["-c", f"import sys; sys.path.insert(0, {str(site)!r}); "
                                            "import demo_locked; print('demo', demo_locked.VERSION)"]
    lock = build_lock(doc)
    step, binary = lock_install.acquire(lock, tmp_path / "prefix", sys.executable, {})
    assert step.ok, step.detail
    assert binary is None and step.evidence["kind"] == "package"
    observed = step.evidence["product"]
    assert observed["module"] == "demo_locked" and observed["module_file"] == str(site / "demo_locked.py")
    assert observed["module_sha256"] == hashlib.sha256((site / "demo_locked.py").read_bytes()).hexdigest()
    status = {"ok": True, "lock": lock.identity, "ki_content_digest": "d" * 64,
              "lock_product": {"lock": lock.identity, "prefix": str(tmp_path / "prefix"), **observed},
              "steps": [{"name": "preflight", "ok": True, "detail": "  OK    imports fine\n"}]}
    verdict = iv.evaluate(status, workspace=tmp_path, platform="windows", lock=lock)
    assert verdict.software == "lock-built" and verdict.label == "Installed" and verdict.blocking is None
    fake_site(tmp_path, version="1.1")
    changed = iv.evaluate(status, workspace=tmp_path, platform="windows", lock=lock)
    assert changed.software == "failed" and changed.blocking == "software-product"
    (site / "demo_locked.py").unlink()
    gone = iv.evaluate(status, workspace=tmp_path, platform="windows", lock=lock)
    assert gone.software == "failed" and "no longer importable" in gone.blocking_detail


def test_prove_installs_pins_then_reports_a_package_product(tmp_path, monkeypatch):
    site = fake_site(tmp_path)
    monkeypatch.setattr(lock_install, "_module_file", lambda interpreter, module, env: (str(site / "demo_locked.py"), ""))
    doc = package_doc()
    doc["product"]["python_probe"] = ["-c", f"import sys; sys.path.insert(0, {str(site)!r}); "
                                            "import demo_locked; print('demo', demo_locked.VERSION)"]
    report = lock_install.prove(build_lock(doc), tmp_path / "empty", sys.executable, {})
    assert report["ok"] and report["binary"] is None and report["observed"]["module"] == "demo_locked"


def test_python_probe_runs_with_the_lock_interpreter_and_probe_env(offline, tmp_path):
    data = make_zip({"bin/demo.exe": PE, "env/python.exe": PE})
    offline["https://example.invalid/demo.zip"] = data
    doc = lock_doc(status="proven", artifacts=[artifact("release", "https://example.invalid/demo.zip", data)])
    doc["product"] = {"path": "bin/demo.exe", "sha256": hashlib.sha256(PE).hexdigest(), "size": len(PE),
                      "python_probe": ["-c", "print('x')"], "expect_python_output": "x",
                      "probe_env": {"PATH": ["$PREFIX/env/Library/bin"], "DEMO_MK": "$PREFIX/env/demo.mk"}}
    doc["python"] = {"interpreter": "env/python.exe"}
    lock = build_lock(doc)
    prefix = tmp_path / "prefix"
    seen = {}

    def run(command, cwd=None, timeout=1800, env=None, **kwargs):
        seen["command"], seen["env"] = command, env
        return 0, "x\n"

    import kiss_cli.install as install_module
    original = install_module._run
    install_module._run = run
    try:
        step, binary = lock_install.acquire(lock, prefix, sys.executable, {})
    finally:
        install_module._run = original
    assert step.ok, step.detail
    assert seen["command"][0] == str(prefix / "env" / "python.exe") and seen["command"][1] == "-I"
    assert seen["env"]["PATH"].startswith(str(prefix / "env" / "Library" / "bin") + os.pathsep)
    assert seen["env"]["DEMO_MK"] == str(prefix / "env" / "demo.mk")
    assert step.evidence["product"]["interpreter"] == str(prefix / "env" / "python.exe")
    doc["artifacts"] = [artifact("release", "https://example.invalid/demo.zip", make_zip({"bin/demo.exe": PE}))]
    offline["https://example.invalid/demo.zip"] = make_zip({"bin/demo.exe": PE})
    step, _ = lock_install.acquire(build_lock(doc), tmp_path / "prefix2", sys.executable, {})
    assert not step.ok and "lock interpreter missing" in step.detail


# ------------------------------------------------------------------ setup route

def test_setup_route_carries_the_lock_state(tmp_path, monkeypatch):
    import yaml
    from kiss_cli import install_locations, setup_jobs
    workroot = tmp_path / "work"
    workroot.mkdir()
    locks = tmp_path / "kiss" / "locks" / "Demo"
    locks.mkdir(parents=True)
    (locks / f"{ki_lock.host_platform()}-{ki_lock.host_architecture()}.yaml").write_text(
        yaml.safe_dump(GOOD), encoding="utf-8")
    ki = SimpleNamespace(name="Demo", meta={})
    handler = object.__new__(gui.Handler)
    handler.workroot = workroot
    handler.repo_root = handler.library_root = tmp_path
    handler.catalog = SimpleNamespace(get=lambda name: ki)
    handler.path = "/api/setup/Demo"
    handler._json = lambda body, status=200: (status, body)
    handler._manifest_verified = lambda value: "unverified"
    handler._required_data_state = lambda *args, **kwargs: {}
    handler._status_for = lambda value: {"state": "setup", "can_run": False}
    handler._setup_project_preflight_state = lambda *args: {}
    monkeypatch.setattr(gui.setup_flow, "setup_state", lambda root, status: {"workspace": str(root)})
    status, body = handler._do_GET()
    assert status == 200
    assert body["lock"]["usable"] and body["lock"]["identity"] == "Demo windows-x86_64 lock (proven, 2026-11-17)"
    assert body["lock"]["artifacts"] == 1 and body["lock"]["python_pins"] == 2 and body["lock"]["build_steps"] == 1
    handler.repo_root = handler.library_root = tmp_path / "elsewhere"
    assert handler._do_GET()[1]["lock"] is None
