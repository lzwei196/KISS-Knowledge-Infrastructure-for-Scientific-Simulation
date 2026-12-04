"""Windows readers must not turn a brief sharing conflict into a startup crash.

All records, signing keys and KI bytes are temporary synthetic fixtures.
"""
import hashlib
import json
import os
import socket
import threading
import time

import pytest

from kiss_cli import flowgate, ki_guard, obs_access
from kiss_cli.catalog import Catalog


@pytest.fixture
def guarded(tmp_path, monkeypatch):
    for name in ("GEOFORGE_APP_DATA_DIR", "GEOFORGE_FLOW_KEYS", "GEOFORGE_FLOW_REGISTRY",
                 "GEOFORGE_KI_GUARD_HOME", "GEOFORGE_KI_VERIFICATION_HOME"):
        monkeypatch.setenv(name, str(tmp_path / "authority" / name))

    def forbidden(*_args, **_kwargs):
        pytest.fail("A record-sharing regression must not use network or credentials")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(obs_access.secret_store, "get_secret", forbidden)
    monkeypatch.setattr(ki_guard, "_legacy_installation_roots", lambda: [])
    root = tmp_path / "models" / "Fixture"
    root.mkdir(parents=True)
    (root / "SKILL.md").write_text("Unchanged synthetic KI instructions", encoding="utf-8")
    ki_guard.enroll(root)
    catalog = Catalog(root.parent)
    assert ki_guard.enroll_catalogue(catalog)["errors"] == {}
    key = hashlib.sha256(os.path.normcase(str(root.parent.absolute())).encode()).hexdigest()[:12]
    catalogue_record = ki_guard._home() / "catalogues" / (key + ".json")
    return root, catalog, catalogue_record


@pytest.mark.skipif(os.name != "nt", reason="Windows readers deny atomic replacement")
@pytest.mark.parametrize("record", ["catalogue", "baseline"])
def test_signed_record_refresh_waits_for_a_brief_windows_reader(guarded, record):
    root, catalog, catalogue_record = guarded
    before = ki_guard.require_intact(root)
    path = catalogue_record if record == "catalogue" else ki_guard._entry(root) / "baseline.json"
    opened = threading.Event()
    errors = []

    def reader():
        try:
            # Python's real Windows file handle allows readers, but not deletion.
            with path.open("rb") as stream:
                assert stream.read()
                opened.set()
                time.sleep(0.2)
        except BaseException as error:
            errors.append(error)

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    assert opened.wait(3), errors
    try:
        if record == "catalogue":
            result = ki_guard.enroll_catalogue(catalog)
            assert result["errors"] == {} and result["enrolled"] == [root.name]
        else:
            ki_guard._save(root, before["digest"], origin=before["origin"])
    finally:
        thread.join(3)
    assert not thread.is_alive() and not errors
    signed = json.loads(path.read_text(encoding="utf-8"))
    signed_root = root.parent if record == "catalogue" else root
    assert flowgate.load().receipts.verify(signed_root, signed)
    assert ki_guard.require_intact(root)["digest"] == before["digest"]
    assert not list(path.parent.glob("*.tmp"))


@pytest.mark.skipif(os.name != "nt", reason="Windows readers deny atomic replacement")
def test_persistent_sharing_failure_is_bounded_and_preserves_previous_signed_record(guarded):
    root, catalog, path = guarded
    original = path.read_bytes()
    with path.open("rb"):
        started = time.monotonic()
        with pytest.raises(PermissionError):
            ki_guard.enroll_catalogue(catalog)
        elapsed = time.monotonic() - started
    assert 0.5 < elapsed < 2.5, "Sharing retry must be present and bounded"
    assert path.read_bytes() == original
    assert flowgate.load().receipts.verify(root.parent, json.loads(original))
    assert not list(path.parent.glob("*.tmp"))
    assert ki_guard.enroll_catalogue(catalog)["errors"] == {}


def test_changed_ki_and_invalid_signature_are_still_rejected(guarded):
    root, catalog, path = guarded
    signed_original = path.read_bytes()
    (root / "SKILL.md").write_text("Unapproved modification", encoding="utf-8")
    result = ki_guard.enroll_catalogue(catalog)
    assert root.name in result["errors"] and root.name not in result["enrolled"]
    with pytest.raises(ki_guard.KIIntegrityError, match="changed"):
        ki_guard.require_intact(root)
    changed_record = json.loads(signed_original)
    changed_record["origin"] = "unsigned edit"
    path.write_text(json.dumps(changed_record), encoding="utf-8")
    invalid = path.read_bytes()
    result = ki_guard.enroll_catalogue(catalog)
    assert "signature is invalid" in result["errors"][root.name]
    assert path.read_bytes() == invalid, "A failed validation must not rewrite its authority"
