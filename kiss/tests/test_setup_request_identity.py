"""A manual setup response belongs to the exact waiting card the user saw."""
import hashlib
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import threading
from types import SimpleNamespace
from urllib.parse import quote, urlencode
from unittest.mock import Mock

import pytest

from kiss_cli import catalog, gui, scoped_ki_updates, sessions, setup


REQUEST = {"kind": "download", "title": "Supply the official release",
           "message": "Download it manually and provide the archive."}
MISSING = object()


def fingerprint(root):
    return hashlib.sha256((root / setup.REQUEST_FILE).read_bytes()).hexdigest()


@pytest.fixture
def server(tmp_path, monkeypatch):
    work, library = tmp_path / "work", tmp_path / "library"
    source = library / "models" / "Demo"
    source.mkdir(parents=True)
    (source / "SKILL.md").write_text("# Local HTTP handoff fixture\n", encoding="utf-8")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "home"))

    class Handler(gui.Handler):
        workroot, repo_root, library_root = work, library, library
        catalog = catalog.Catalog(library / "models")
        _ki = lambda self, name: self.catalog.get(name)
        _browser_write_allowed = lambda self: (True, "")
        log_message = lambda *args: None

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=lambda: httpd.serve_forever(poll_interval=0.01), daemon=True)
    thread.start()

    def post(action, token=MISSING, *, query=None, body=None, blob=b"fixture archive", note=None):
        params = dict(query or {})
        payload = {"model": "Demo", **(body or {})}
        if action == "upload":
            params.update(model="Demo", name="release.zip")
            if token is not MISSING:
                params["expected_request_sha256"] = token
            data = blob
        else:
            if token is not MISSING:
                payload["expected_request_sha256"] = token
            data = json.dumps(payload).encode()
        path = f"/api/setup-{action}" + ("?" + urlencode(params) if params else "")
        connection = HTTPConnection(*httpd.server_address, timeout=5)
        try:
            headers = {"Content-Type": "application/octet-stream" if action == "upload"
                       else "application/json"}
            if note is not None:
                headers["X-GeoForge-Setup-Note"] = quote(note)
            connection.request("POST", path, body=data, headers=headers)
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    try:
        yield SimpleNamespace(root=work / "demo", work=work, library=library, post=post)
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(5)


def test_request_hash_is_derived_from_bytes_and_never_saved_by_resume(tmp_path):
    setup.request_user(tmp_path, REQUEST)
    path = tmp_path / setup.REQUEST_FILE
    raw = json.loads(path.read_bytes())
    raw["request_sha256"] = "agent-supplied-forgery"
    path.write_text(json.dumps(raw), encoding="utf-8")
    before = fingerprint(tmp_path)
    assert setup.request(tmp_path)["request_sha256"] == before
    ready = setup.resume(tmp_path, "Provided locally")
    assert "request_sha256" not in json.loads(path.read_bytes())
    assert ready["status"] == "ready"
    assert ready["request_sha256"] == fingerprint(tmp_path) != before


@pytest.mark.parametrize("action", ["upload", "resume"])
def test_stale_response_cannot_save_a_file_or_grant_permission(server, monkeypatch, action):
    approve, save = Mock(), Mock()
    monkeypatch.setattr(gui.policy.Policy, "approve", approve)
    monkeypatch.setattr(gui.policy.Policy, "save", save)
    request = {**REQUEST, "kind": "permission", "expected_path": str(server.work / "private"),
               "options": [{"id": "allow-kimi-read-once", "label": "Allow read"}]}
    setup.request_user(server.root, request)
    old = fingerprint(server.root)
    path = server.root / setup.REQUEST_FILE
    raw = json.loads(path.read_bytes())
    raw["message"] = "A different request, reusing the same card ID."
    path.write_text(json.dumps(raw), encoding="utf-8")
    before = path.read_bytes()
    code, response = server.post(action, old)
    assert code == 409 and response["error"]
    assert path.read_bytes() == before
    assert not (server.root / setup.USER_FILES_DIR).exists()
    approve.assert_not_called()
    save.assert_not_called()


@pytest.mark.parametrize("action", ["upload", "resume"])
def test_response_accepts_one_waiting_request_and_rejects_duplicates(server, action):
    setup.request_user(server.root, REQUEST)
    old = fingerprint(server.root)
    code, response = server.post(action, old)
    assert code == 200 and response["ok"]
    assert response["accepted_request_sha256"] == old
    assert response["request"]["status"] == "ready"
    ready_hash = fingerprint(server.root)
    assert response["request"]["request_sha256"] == ready_hash != old
    path = server.root / setup.REQUEST_FILE
    before = path.read_bytes()
    # Neither the stale waiting token nor the new ready token can resolve again.
    for token in (old, ready_hash):
        code, response = server.post(action, token, blob=b"duplicate must not overwrite")
        assert code == 409 and response["error"]
        assert path.read_bytes() == before
    if action == "upload":
        assert (server.root / setup.USER_FILES_DIR / "release.zip").read_bytes() == b"fixture archive"


def test_valid_permission_is_applied_once_before_ready(server, monkeypatch):
    approve, save = Mock(), Mock()
    monkeypatch.setattr(gui.policy.Policy, "approve", approve)
    monkeypatch.setattr(gui.policy.Policy, "save", save)
    setup.request_user(server.root, {**REQUEST, "kind": "permission",
        "expected_path": str(server.work / "private"),
        "options": [{"id": "allow-kimi-read-once", "label": "Allow read"}]})
    token = fingerprint(server.root)
    assert server.post("resume", token)[0] == 200
    assert server.post("resume", token)[0] == 409
    approve.assert_called_once()
    save.assert_called_once()


@pytest.mark.parametrize("action", ["upload", "resume"])
@pytest.mark.parametrize("state", ["missing", "historical", "blank-token"])
def test_missing_historical_or_empty_token_is_rejected_without_effects(server, monkeypatch, action, state):
    token = "0" * 64
    if state != "missing":
        setup.request_user(server.root, REQUEST)
        token = fingerprint(server.root)
    if state == "historical":
        monkeypatch.setattr(setup, "_request_history", lambda *args: {"status": "historical"})
    if state == "blank-token":
        token = ""
    code, response = server.post(action, token)
    assert code == 409 and response["error"]
    assert not (server.root / setup.USER_FILES_DIR).exists()
    if state != "missing":
        assert json.loads((server.root / setup.REQUEST_FILE).read_bytes())["status"] == "waiting"


def test_legacy_resume_without_request_stays_false(server):
    code, response = server.post("resume")
    assert code == 200 and response == {"ok": False, "request": None, "accepted_request_sha256": None}


def test_upload_preserves_chinese_guidance_from_the_encoded_header(server):
    setup.request_user(server.root, REQUEST)
    note = "已下载官方安装包，请继续检查。"
    code, response = server.post("upload", fingerprint(server.root), note="  " + note + "  ")
    assert code == 200 and response["ok"]
    assert response["request"]["user_note"] == "Uploaded release.zip through the Setup page.\n" + note
    assert json.loads((server.root / setup.REQUEST_FILE).read_bytes())["user_note"].endswith(note)


@pytest.mark.parametrize("action", ["upload", "resume"])
def test_existing_callers_can_omit_the_token(server, action):
    setup.request_user(server.root, REQUEST)
    old = fingerprint(server.root)
    code, response = server.post(action)
    assert code == 200 and response["ok"]
    assert response["accepted_request_sha256"] == old
    assert response["request"]["status"] == "ready"


def test_upload_session_query_keeps_the_saved_library_scope(server, monkeypatch):
    scope = "a" * 32
    session = sessions.create(server.work, models=["Demo"])
    session["library_scope"] = scope
    sessions.save(server.work, session)
    monkeypatch.setattr(scoped_ki_updates, "require_selection", lambda value: (
        server.library, {"source_commit": "1" * 40, "selected_models": ["Demo"]}))
    monkeypatch.setattr(gui.ki_guard, "enroll_catalogue", lambda cat: {"errors": {}})
    scoped_root = server.work / "scopes" / scope / "demo"
    setup.request_user(server.root, REQUEST)
    setup.request_user(scoped_root, REQUEST)
    global_before = (server.root / setup.REQUEST_FILE).read_bytes()
    code, response = server.post("upload", fingerprint(scoped_root), query={"session": session["id"]})
    assert code == 200 and response["ok"]
    assert response["request"]["status"] == "ready"
    assert Path(response["path"]).parent == scoped_root / setup.USER_FILES_DIR
    assert (server.root / setup.REQUEST_FILE).read_bytes() == global_before
    assert not (server.root / setup.USER_FILES_DIR).exists()
