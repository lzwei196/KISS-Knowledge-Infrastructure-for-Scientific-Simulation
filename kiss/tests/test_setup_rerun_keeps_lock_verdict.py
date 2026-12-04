"""A second Setup over software a lock installed keeps the lock's verdict.

Seen on 2026-12-03 (DSSAT, Raven): the "already verified" shortcut re-ran the
host verdict after ``setup_status.begin()`` had archived the whole previous
status, so the untouched product was judged ``probe-only`` and the badge dropped
from "Installed" to "Preflight passed · software unverified".
"""
import json
import time

import pytest

from kiss_cli import (gui, install, install_locations, install_verdict as iv, ki_verification,
                      setup_jobs, software_verification)
from .test_gui_setup_jobs import ready
from .test_setup_final_runtime import case, saved_status
from .test_setup_host_verdict import PE, proven_lock
from .test_setup_lock_first import no_providers, spy_run_install

PRODUCT = "bin/demo.exe"


def seed_lock_install(c, lock, *, verify="bytes"):
    """Write the status the lock route leaves behind: ok, lock product recorded, verdict installed."""
    prefix = c.root / "binaries" / "Demo"
    binary = prefix / PRODUCT
    binary.parent.mkdir(parents=True, exist_ok=True)
    binary.write_bytes(PE)
    (prefix / "bin" / "libdemo.dll").write_bytes(PE)
    digest, size = iv.sha256_of(binary)
    product = {"lock": lock.identity, "prefix": str(prefix), "path": PRODUCT, "sha256": digest, "size": size,
               "closure": list(lock.product.runtime_closure), "verify": verify, "supplied": []}
    preflight = {"name": "preflight", "ok": True, "skipped": False, "commands": [], "evidence": {},
                 "detail": f"  OK    Demo binary: {binary}\n  Results: 1 passed, 0 failed\n"}
    status = {"ok": True, "lock": lock.identity, "lock_product": product, "steps": [preflight],
              "ki_content_digest": ki_verification.content_digest(c.live.root)}
    verdict = iv.evaluate(status, workspace=c.root, live_root=c.live.root, lock=lock,
                          text=iv.preflight_text(preflight))
    assert not verdict.blocking and verdict.label == "Installed", verdict.summary()
    now = time.time()
    cfg = gui._installation_config_after_setup(c.cfg, root=c.root)
    status.update({
        "model": c.ki.name, "checked_at": now, "verified_at": now, "interrupted": False,
        "verification_identity": software_verification.identity(c.ki, c.handler._manifest(c.ki), c.library),
        "runtime_identity": software_verification.runtime_identity(cfg),
        "installation_only": False, "installation_ready": None, "primary_error": None,
        "verdict": verdict.as_dict(),
        "steps": [preflight, {"name": "host-verdict", "ok": True, "skipped": False,
                              "detail": verdict.summary(), "commands": []}],
    })
    (c.root / "status.json").write_text(json.dumps(status, indent=2), encoding="utf-8")
    install_locations.record(c.ki.name, c.root, c.cfg, ki_root=c.live.root, verified=True)
    return binary, verdict.software


def passing_preflight(monkeypatch, binary):
    detail = f"  OK    Demo binary: {binary}\n  Results: 1 passed, 0 failed\n"
    calls = []

    def preflight(ki, python, cfg, **kwargs):
        calls.append(kwargs)
        return install.Step("preflight", True, detail)

    monkeypatch.setattr(install, "run_preflight", preflight)
    return calls


@pytest.fixture
def installed(ready, monkeypatch):
    c = ready
    monkeypatch.setattr(iv, "host_platform", lambda: "windows")
    lock = proven_lock()
    monkeypatch.setattr(gui.Handler, "_lock_for", lambda self, ki: lock)
    c.lock = lock
    c.calls = no_providers(monkeypatch)
    c.installs = spy_run_install(monkeypatch)
    return c


@pytest.mark.parametrize("verify,software", [("bytes", "verified-native"), ("probe", "lock-built")])
def test_second_setup_takes_the_shortcut_and_keeps_the_lock_verdict(installed, monkeypatch, verify, software):
    c = installed
    binary, seeded = seed_lock_install(c, c.lock, verify=verify)
    assert seeded == software
    before = c.handler._status_for(c.ki)
    assert before["can_run"] and before["label"] == "Installed", before
    assert before["verdict"]["software"] == software
    preflights = passing_preflight(monkeypatch, binary)

    c.handler._stream_agent_setup({"model": "Demo"})

    job = setup_jobs.status(c.workroot, "Demo")
    text = "".join(c.output)
    assert job["state"] == "completed", (job, text)
    assert "already verified and ready to use" in text
    assert c.installs == [] and c.calls == [], "nothing was rebuilt and no provider ran"
    assert len(preflights) == 1
    status = saved_status(c)
    assert status["ok"] and status["verdict"]["software"] == software, status["verdict"]
    assert status["verdict"]["label"] == "Installed" and not status["verdict"]["blocking"]
    assert status["lock"] == c.lock.identity and status["lock_product"]["path"] == PRODUCT
    assert status["lock_product"]["sha256"] == iv.sha256_of(binary)[0]
    assert [s["name"] for s in status["steps"]][-2:] == ["preflight", "host-verdict"]
    assert f"GeoForge host verdict: software {software}" in text
    after = c.handler._status_for(c.ki)
    assert after["can_run"] and after["label"] == "Installed", after
    assert after["verdict"]["software"] == software and after["state"] == "verified"


def test_a_changed_product_fails_the_shortcut_instead_of_passing_as_probe_only(installed, monkeypatch):
    c = installed
    binary, _ = seed_lock_install(c, c.lock)
    binary.write_bytes(PE + b"tampered")
    passing_preflight(monkeypatch, binary)
    retained = iv.retained_lock_product(saved_status(c))
    assert retained["lock_product"]["path"] == PRODUCT
    pieces = []
    assert not c.handler._record_agent_preflight(
        c.ki, c.live, c.cfg, c.root, lambda piece: pieces.append(piece) or True,
        check=install.run_preflight(c.live, c.cfg.python, c.cfg), retained_lock=retained)
    text = "".join(pieces)
    assert "GeoForge final check: FAIL" in text and "changed since the lock install" in text
    status = saved_status(c)
    assert not status["ok"] and status["primary_error"]["name"] == "host-verdict"
    assert status["verdict"]["software"] == "failed" and status["verdict"]["blocking"] == "software-product"
    assert status["verdict"]["label"] == "Not installed · product changed"
    read = c.handler._status_for(c.ki)
    assert not read["can_run"] and read["state"] == "failed"


def test_an_agent_verification_does_not_inherit_a_lock_product(installed, monkeypatch):
    """Only the shortcut passes the record; an agent route still records what it proved."""
    c = installed
    binary, _ = seed_lock_install(c, c.lock)
    passing_preflight(monkeypatch, binary)
    assert c.handler._record_agent_preflight(c.ki, c.live, c.cfg, c.root, lambda _piece: None)
    status = saved_status(c)
    assert status["ok"] and status["verdict"]["software"] == "probe-only"
    assert "lock_product" not in status


def test_retained_lock_product_needs_an_installed_verdict_and_a_product():
    product = {"lock": "L", "prefix": "C:/p", "path": PRODUCT, "sha256": "a" * 64}
    assert iv.retained_lock_product({}) == {}
    assert iv.retained_lock_product({"ok": True, "lock_product": product,
                                     "verdict": {"software": "probe-only"}}) == {}
    assert iv.retained_lock_product({"ok": True, "verdict": {"software": "lock-built"}}) == {}
    kept = iv.retained_lock_product({"ok": True, "lock": "L", "lock_product": product,
                                     "verdict": {"software": "lock-built"}})
    assert kept == {"lock": "L", "lock_product": product}
    assert kept["lock_product"] is not product, "a copy, never the saved document's object"
