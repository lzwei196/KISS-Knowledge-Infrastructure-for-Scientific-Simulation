"""The host's three-status verdict is wired into the final check, the installer and status reads."""
import json

from kiss_cli import gui, install, install_locations, install_verdict as iv, ki_verification, lock_install
from .test_setup_final_runtime import case, finish, install_spies, preflight_step, saved_status
from .test_setup_projection_binding import case as install_case  # noqa: F401 - fixture for the built-in route
from .test_ki_lock import GOOD

PE = b"MZ" + b"\x90" * 70
ELF = b"\x7fELF" + b"\x02\x01\x01" + b"\x00" * 60


def proven_lock():
    """The GOOD lock, pinning the fixture's PE bytes as its product."""
    import hashlib
    from kiss_cli import ki_lock
    doc = {**GOOD, "product": {**GOOD["product"], "sha256": hashlib.sha256(PE).hexdigest(), "size": len(PE)}}
    lock, errors = ki_lock.validate(doc)
    assert lock is not None, errors
    return lock


def handler_status(c):
    c.handler.catalogue_integrity_errors = {}
    c.handler._install_location_index = {"models": {c.ki.name.casefold(): {"workspace": str(c.root)}}}
    return c.handler._status_for(c.ki)


def stub_preflight(monkeypatch, path, *, ok=True):
    detail = f"  OK    Demo binary: {path}\n  Results: 1 passed, 0 failed\n"
    monkeypatch.setattr(install, "run_preflight", lambda ki, python, cfg, **kw: install.Step("preflight", ok, detail))


# ------------------------------------------------------------ final check (agent route)

def test_real_fixture_preflight_passes_as_probe_only_and_never_installed(case, monkeypatch):
    c = case
    monkeypatch.setattr(gui.software_verification, "requirements",
                        lambda man, cfg, **kw: install.Step("manifest-requirements", True, "ok"))
    pieces = []
    assert c.handler._record_agent_preflight(c.ki, c.live, c.cfg, c.root, lambda piece: pieces.append(piece) or True)
    text = "".join(pieces)
    assert "GeoForge host verdict: software probe-only · contract passed · science untested" in text
    assert "GeoForge final check: PASS" in text
    status = saved_status(c)
    assert status["ok"] and status["verdict"]["software"] == "probe-only"
    assert status["verdict"]["label"] == "Preflight passed · software unverified"
    assert not status["verdict"]["installed"]
    assert [s["name"] for s in status["steps"]][-2:] == ["preflight", "host-verdict"]
    assert status["steps"][-1]["ok"]
    read = handler_status(c)
    assert read["can_run"] and read["state"] == "verified"
    assert read["label"] == "Preflight passed · software unverified"
    assert read["verdict"]["contract"] == "passed" and read["verdict"]["science"] == "untested"


def test_a_stub_accepted_by_the_preflight_fails_the_final_check(case, monkeypatch):
    c = case
    stub = c.root / "binaries" / "Demo" / "demo.exe"
    stub.parent.mkdir(parents=True)
    stub.write_text("echo Demo 1.0\n", encoding="utf-8")
    monkeypatch.setattr(gui.software_verification, "requirements",
                        lambda man, cfg, **kw: install.Step("manifest-requirements", True, "ok"))
    stub_preflight(monkeypatch, stub)
    pieces = []
    assert not c.handler._record_agent_preflight(c.ki, c.live, c.cfg, c.root, lambda piece: pieces.append(piece) or True)
    text = "".join(pieces)
    assert "software stub" in text and "GeoForge final check: FAIL" in text
    status = saved_status(c)
    assert not status["ok"] and status["verified_at"] is None
    assert status["primary_error"]["name"] == "host-verdict"
    assert "text file, not a program" in status["primary_error"]["detail"]
    assert preflight_step(status)["ok"], "the KI's own pass stays recorded as what it was"
    assert status["steps"][-1] == {**status["steps"][-1], "name": "host-verdict", "ok": False}
    assert status["verdict"]["blocking"] == "software-stub"
    record = json.loads((c.root / install_locations.RECORD_FILE).read_text())
    assert not record["verified"]
    read = handler_status(c)
    assert not read["can_run"] and read["state"] == "failed"
    assert read["label"] == "Not installed · false preflight pass"


def test_an_elf_on_windows_is_refused_the_same_way(case, monkeypatch):
    c = case
    binary = c.root / "binaries" / "Demo" / "model"
    binary.parent.mkdir(parents=True)
    binary.write_bytes(ELF)
    monkeypatch.setattr(iv, "host_platform", lambda: "windows")
    monkeypatch.setattr(gui.software_verification, "requirements",
                        lambda man, cfg, **kw: install.Step("manifest-requirements", True, "ok"))
    stub_preflight(monkeypatch, binary)
    assert not finish(c)
    assert "Linux ELF binary, not a Windows program" in saved_status(c)["primary_error"]["detail"]


# ------------------------------------------------------------------- status reads

def test_an_old_saved_pass_over_a_stub_stops_being_runnable_when_read(case):
    """Records written before stage 3 (no verdict) are re-read against the disk."""
    c = case
    stub = c.root / "binaries" / "Demo" / "manual.pdf"
    stub.parent.mkdir(parents=True)
    stub.write_bytes(b"%PDF-1.4 manual")
    status = {"model": "Demo", "ok": True, "checked_at": 1.0, "verified_at": 1.0, "agent_setup": True,
              "ki_content_digest": ki_verification.content_digest(c.live.root),
              "runtime_identity": gui.software_verification.runtime_identity(c.cfg),
              "steps": [{"name": "preflight", "ok": True, "detail": f"  OK    Demo binary: {stub}\n"}]}
    (c.root / "status.json").write_text(json.dumps(status), encoding="utf-8")
    install_locations.record(c.ki.name, c.root, c.cfg, ki_root=c.live.root, verified=True)
    before = (c.root / "status.json").read_bytes()
    read = handler_status(c)
    assert not read["can_run"] and read["label"] == "Not installed · false preflight pass"
    assert read["primary_error"]["name"] == "software-stub" and "PDF" in read["primary_error"]["detail"]
    assert read["previous_verification_passed"] and read["requires_reverification"]
    assert (c.root / "status.json").read_bytes() == before, "a status read never rewrites the record"
    stub.unlink()
    real = c.root / "binaries" / "Demo" / "demo.exe"
    real.write_bytes(PE)
    status["steps"][0]["detail"] = f"  OK    Demo binary: {real}\n"
    (c.root / "status.json").write_text(json.dumps(status), encoding="utf-8")
    again = handler_status(c)
    # The record predates the snapshot identity, so it is stale rather than false.
    assert again["primary_error"]["name"] != "software-stub" and "false" not in again["label"]


def test_agent_prompt_carries_the_three_statuses(case, monkeypatch):
    c = case
    monkeypatch.setattr(gui.software_verification, "requirements",
                        lambda man, cfg, **kw: install.Step("manifest-requirements", True, "ok"))
    assert finish(c)
    c.handler._workdir = lambda ki: c.root
    handler_status(c)
    block = c.handler._software_status_prompt([c.ki], c.cfg)
    assert "VERIFIED ON THIS MACHINE (Preflight passed · software unverified)" in block
    assert "Host verdict: software probe-only, contract passed, science untested" in block
    assert "probe-only means the preflight passed but no lock pins the product" in block


# ------------------------------------------------------------ built-in lock route

def test_lock_install_records_the_product_and_reads_back_as_installed(install_case, monkeypatch):
    c = install_case
    monkeypatch.setattr(iv, "host_platform", lambda: "windows")
    monkeypatch.setattr(install, "install_python_deps", lambda deps, python, env=None: install.Step("python-deps", True))
    binary_holder = {}

    def locked(lock, prefix, python, env=None, *, cache=None, emit=None, supplied=None):
        binary = prefix / "bin" / "demo.exe"
        binary.parent.mkdir(parents=True, exist_ok=True)
        binary.write_bytes(PE)
        (prefix / "bin" / "libdemo.dll").write_bytes(PE)
        digest, size = lock_install.sha256_of(binary)
        binary_holder["path"] = binary
        evidence = {"lock": lock.identity, "prefix": str(prefix),
                    "product": {"path": "bin/demo.exe", "sha256": digest, "size": size},
                    "closure": list(lock.product.runtime_closure), "verify": "bytes"}
        return install.Step("acquire[lock]", True, f"{lock.identity}: fixture", evidence=evidence), binary

    monkeypatch.setattr(lock_install, "acquire", locked)
    monkeypatch.setattr(install, "run_preflight",
                        lambda ki, python, cfg, **kw: install.Step("preflight", True, f"  OK    Demo binary: {binary_holder['path']}\n"))
    lock = proven_lock()
    log = []
    gui.run_install(c.ki, c.man, c.root, log.append, c.library, lock=lock)
    status = json.loads((c.root / "status.json").read_text(encoding="utf-8"))
    assert status["ok"], status["primary_error"]
    assert status["lock_product"]["path"] == "bin/demo.exe" and status["lock_product"]["lock"] == lock.identity
    assert status["verdict"]["software"] == "verified-native" and status["verdict"]["label"] == "Installed"
    assert any(s["name"] == "host-verdict" and s["ok"] for s in status["steps"])
    assert "host verdict" in "".join(log)
    from types import SimpleNamespace
    handler = object.__new__(gui.Handler)
    handler.repo_root = handler.library_root = c.library
    handler.workroot = c.root.parent
    handler.catalog = SimpleNamespace(models_dir=c.library / "models")
    handler._ki = lambda _name: c.ki
    handler._workdir = lambda ki: c.root
    handler._lock_for = lambda ki: lock
    handler.catalogue_integrity_errors = {}
    handler._install_location_index = {"models": {c.ki.name.casefold(): {"workspace": str(c.root)}}}
    c.handler = handler
    read = c.handler._status_for(c.ki)
    assert read["can_run"] and read["label"] == "Installed", read
    assert read["verdict"]["software"] == "verified-native"
    binary_holder["path"].write_bytes(PE + b"tampered")
    changed = c.handler._status_for(c.ki)
    assert not changed["can_run"] and changed["label"] == "Not installed · product changed"
    assert changed["primary_error"]["name"] == "software-product"


def test_built_in_route_refuses_a_stub_product(install_case, monkeypatch):
    c = install_case
    monkeypatch.setattr(iv, "host_platform", lambda: "windows")
    monkeypatch.setattr(install, "install_python_deps", lambda deps, python, env=None: install.Step("python-deps", True))
    stub = c.root / "binaries" / "Demo" / "bin" / "demo.exe"
    stub.parent.mkdir(parents=True)
    stub.write_text("@echo off\necho Demo 1.0\n", encoding="utf-8")
    monkeypatch.setattr(install, "acquire", lambda *a, **k: (install.Step("acquire", True, "fixture"), stub))
    monkeypatch.setattr(install, "run_preflight",
                        lambda ki, python, cfg, **kw: install.Step("preflight", True, f"  OK    Demo binary: {stub}\n"))
    log = []
    gui.run_install(c.ki, c.man, c.root, log.append, c.library)
    status = json.loads((c.root / "status.json").read_text(encoding="utf-8"))
    assert not status["ok"] and status["primary_error"]["name"] == "host-verdict"
    assert "text file, not a program" in status["primary_error"]["detail"]
    assert status["verdict"]["software"] == "stub"
    assert "is verified on this machine" not in "".join(log)


# ----------------------------------------------------------------- project gate

def test_project_preflight_over_a_stub_is_refused_before_any_receipt(tmp_path, monkeypatch):
    from kiss_cli import ki_guard, paths, project_paths, project_verification as pv
    from kiss_cli.catalog import KI
    from kiss_cli.manifest import Manifest
    monkeypatch.setenv("GEOFORGE_FLOW_KEYS", str(tmp_path / "host-keys"))
    project = (tmp_path / "project").resolve()
    ki = KI("Demo", project / "models" / "Demo" / "ki")
    ki.root.mkdir(parents=True)
    (ki.root / "SKILL.md").write_text("# fixture\n", encoding="utf-8")
    (ki.root / "preflight_check.py").write_text("print('fixture preflight passed')\n", encoding="utf-8")
    import sys
    shared = paths.KissConfig.default(tmp_path / "shared-install")
    shared.python = sys.executable
    cfg = project_paths.model_config(project, ki.name, shared)
    (ki.root.parent / "kiss.toml").write_text(cfg.dumps(), encoding="utf-8")
    ki_guard.enroll(ki.root)
    stub = project / "bin" / "demo.exe"
    stub.parent.mkdir(parents=True)
    stub.write_text("echo Demo 1.0\n", encoding="utf-8")
    monkeypatch.setattr(install, "run_preflight",
                        lambda *a, **kw: install.Step("preflight", True, f"  OK    Demo binary: {stub}\n"))
    monkeypatch.setattr(iv, "host_platform", lambda: "windows")
    result = pv.verify(project, ki, Manifest(model=ki.name))
    assert not result["ok"] and "false pass" in result["detail"] and "text file" in result["detail"]
    assert [check["name"] for check in result["receipt"]["checks"]] == ["preflight", "host-verdict"]
    assert not pv.status(project, ki)["can_run"]
    stub.write_bytes(PE)
    assert pv.verify(project, ki, Manifest(model=ki.name))["ok"]


# ---------------------------------------------------------------- CLI init route

def test_cli_init_records_the_host_verdict_as_a_step(install_case, monkeypatch, capsys):
    from types import SimpleNamespace
    from kiss_cli import cli
    c = install_case
    monkeypatch.setattr(iv, "host_platform", lambda: "windows")
    product = c.root / "binaries" / "Demo" / "bin" / "demo.exe"
    product.parent.mkdir(parents=True)
    product.write_text("echo Demo 1.0\n", encoding="utf-8")
    monkeypatch.setattr(install, "acquire", lambda *a, **k: (install.Step("acquire", True, "fixture"), product))
    monkeypatch.setattr(install, "run_preflight",
                        lambda ki, python, cfg, **kw: install.Step("preflight", True, f"  OK    Demo binary: {product}\n"))
    args = SimpleNamespace(models=c.library / "models", model="Demo", workdir=str(c.root), python=None, relocation="none")
    assert cli.cmd_init(args) == 2
    out = capsys.readouterr().out
    assert "host verdict" in out and "FAILED" in out and "false pass" in out and "text file, not a program" in out, out
    assert json.loads((c.root / install_locations.RECORD_FILE).read_text())["verified"] is False
    product.write_bytes(PE)
    assert cli.cmd_init(args) == 0
    out = capsys.readouterr().out
    assert "host verdict" in out and "is verified on this machine" in out, out
    status = json.loads((c.root / "status.json").read_text(encoding="utf-8"))
    assert status["ok"] and status["verdict"]["software"] == "probe-only"
    assert [s["name"] for s in status["steps"]][-2:] == ["runtime-projection", "host-verdict"] or "host-verdict" in [s["name"] for s in status["steps"]]
