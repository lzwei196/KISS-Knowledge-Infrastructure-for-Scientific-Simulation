"""With a proven lock the recipe runner improvises nothing: pins and bytes come from the lock."""
import json

from kiss_cli import gui, install, ki_lock, lock_install
from .test_setup_projection_binding import case
from .test_ki_lock import GOOD


def proven_lock(**overrides):
    doc = {**GOOD, **overrides}
    lock, errors = ki_lock.validate(doc)
    assert lock is not None, errors
    return lock


def test_lock_replaces_manifest_acquisition_and_python_pins(case, monkeypatch):
    c = case
    events = []
    monkeypatch.setattr(install, "acquire", lambda *a, **k: events.append("manifest-acquire") or (install.Step("acquire", True), None))
    monkeypatch.setattr(install, "install_python_deps",
                        lambda deps, python, env=None: events.append(("pip", list(deps))) or install.Step("python-deps", True))

    def locked(lock, prefix, python, env=None, *, cache=None, emit=None, supplied=None):
        events.append(("lock", lock.identity, prefix.name))
        binary = prefix / "bin" / "demo.exe"
        binary.parent.mkdir(parents=True, exist_ok=True)
        binary.write_bytes(b"MZ")
        return install.Step("acquire[lock]", True, f"{lock.identity}: fixture"), binary

    monkeypatch.setattr(lock_install, "acquire", locked)
    lock = proven_lock()
    log = []
    gui.run_install(c.ki, c.man, c.root, log.append, c.library, lock=lock)
    text = "".join(log)
    assert "strategy: lock" in text and "lock: Demo windows-x86_64 lock (proven, 2026-11-17)" in text
    assert ("pip", ["numpy==2.1.0", "git+https://example.invalid/x.git@0123456789ab"]) in events
    assert "manifest-acquire" not in events
    assert any(e[0] == "lock" for e in events)
    status = json.loads((c.root / "status.json").read_text(encoding="utf-8"))
    assert status["lock"] == lock.identity
    assert any(s["name"] == "acquire[lock]" and s["ok"] for s in status["steps"])


def test_lock_is_ignored_for_an_existing_installation(case, monkeypatch):
    c = case
    events = []
    monkeypatch.setattr(lock_install, "acquire", lambda *a, **k: events.append("lock") or (install.Step("acquire[lock]", True), None))
    from kiss_cli import installer
    monkeypatch.setattr(installer, "_place_selected_existing_install",
                        lambda *a, **k: {"state": "placed", "notes": [], "managed_binary": str(c.root / "binaries/Demo/bin/model")})
    log = []
    gui.run_install(c.ki, c.man, c.root, log.append, c.library, installation_mode="existing",
                    existing_path="fixture", lock=proven_lock())
    assert "lock" not in events
    assert "strategy: existing" in "".join(log)
    status = json.loads((c.root / "status.json").read_text(encoding="utf-8"))
    assert status["lock"] is None


def test_a_failed_lock_acquisition_is_the_recorded_primary_error(case, monkeypatch):
    c = case
    monkeypatch.setattr(lock_install, "acquire",
                        lambda *a, **k: (install.Step("acquire[lock]", False, "Demo lock: product bytes differ from the lock"), None))
    events = []
    monkeypatch.setattr(install, "acquire", lambda *a, **k: events.append("manifest") or (install.Step("acquire", True), None))
    gui.run_install(c.ki, c.man, c.root, lambda _: None, c.library, lock=proven_lock())
    status = json.loads((c.root / "status.json").read_text(encoding="utf-8"))
    assert not status["ok"]
    assert status["primary_error"]["name"] == "acquire[lock]"
    assert "product bytes differ" in status["primary_error"]["detail"]
    assert events == []
