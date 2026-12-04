"""Every shipped model KI routes a manual handoff to its saved workspace.

These are transport/state-contract checks, not model installation acceptance.
They use the real catalogue and HTTP handlers, synthetic user requests/files,
and no provider, installation, preflight or scientific execution. KI admission
and software status are separate checks and are explicitly outside this fixture.
"""
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from threading import Thread
from types import SimpleNamespace
from urllib.parse import quote, urlencode

import pytest

from kiss_cli import api, catalog, gui, install, install_locations, providers, runnable, setup


SOURCE = Path(__file__).resolve().parents[2]
CATALOGUE = catalog.Catalog(SOURCE / "models")
NAMES = sorted(ki.name for ki in CATALOGUE)
assert NAMES, "A missing shipped catalogue must not produce an empty green matrix"


@pytest.fixture
def handoff_server(tmp_path, monkeypatch):
    work = tmp_path / "work"

    def forbidden(*args, **kwargs):
        pytest.fail("Handoff inspection/submission must not execute model or provider work")

    for module, method in [(api, "run"), (providers, "run"), (setup, "prepare"),
                           (install, "run_preflight"), (runnable, "check")]:
        monkeypatch.setattr(module, method, forbidden)

    class Handler(gui.Handler):
        workroot = work
        repo_root = library_root = SOURCE
        catalog = CATALOGUE
        csrf_token = "catalogue-handoff-fixture"

        # Test name/alias routing without enrolling repository KIs as approved
        # software or copying their scientific trees into test authority stores.
        _ki = lambda self, name: self.catalog.get(name)
        _status_for = lambda self, ki, **kw: {"state": "unverified", "can_run": False}
        _manifest_verified = lambda self, ki: False
        _required_data_state = lambda self, ki, **kw: {}
        _setup_project_preflight_state = lambda self, ki, sid: {}

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=lambda: server.serve_forever(poll_interval=0.01), daemon=True)
    thread.start()
    connection = HTTPConnection(*server.server_address, timeout=15)
    origin = f"http://127.0.0.1:{server.server_port}"

    def request(method, route, payload=None, *, raw=None):
        headers = {"Origin": origin, "Sec-Fetch-Site": "same-origin",
                   "Cookie": f"geoforge_csrf_{server.server_port}={Handler.csrf_token}"}
        body = raw
        if payload is not None:
            body = json.dumps(payload).encode()
            headers["Content-Type"] = "application/json"
        connection.request(method, route, body=body, headers=headers)
        response = connection.getresponse()
        return response.status, json.loads(response.read())

    try:
        yield SimpleNamespace(work=work, request=request)
    finally:
        connection.close()
        server.shutdown()
        server.server_close()
        thread.join(5)


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("answer", ["upload", "placed"])
def test_every_shipped_ki_handoff_is_bound_to_its_saved_workspace(
        name, answer, handoff_server, tmp_path):
    server = handoff_server
    ki = CATALOGUE.get(name)
    alias = name.lower().replace("_", "-")
    assert CATALOGUE.get(alias).name == name
    source_contracts = {p: p.read_bytes() for p in (ki.skill, ki.dag) if p is not None}
    root = install_locations.select(server.work, name, tmp_path / "saved folder" / name)
    neighbor = NAMES[(NAMES.index(name) + 1) % len(NAMES)]
    assert neighbor != name
    neighbor_root = install_locations.resolve(server.work, neighbor)
    request = {"kind": "download", "title": f"Supply the {name} release",
               "message": "Synthetic handoff: provide a file; no installer will run.",
               "url": "https://example.invalid/manual-download",
               "expected_path": str(root / setup.USER_FILES_DIR)}
    setup.request_user(root, request)
    setup.request_user(neighbor_root, {**request, "title": "Unrelated KI request"})
    neighbor_before = (neighbor_root / setup.REQUEST_FILE).read_bytes()
    token = setup.request(root)["request_sha256"]

    code, state = server.request("GET", "/api/setup/" + quote(alias))
    assert code == 200 and state["name"] == name
    assert Path(state["workdir"]) == root
    assert state["request"]["request_sha256"] == token
    assert state["request"]["status"] == "waiting" and not state["software"]["can_run"]

    # A response to another KI's card cannot resolve this card.
    code, _ = server.request("POST", "/api/setup-resume", {
        "model": alias, "expected_request_sha256": setup.request(neighbor_root)["request_sha256"]})
    assert code == 409 and setup.request(root)["request_sha256"] == token
    params = {"model": alias, "name": "fixture.bin", "expected_request_sha256": token}
    route = "/api/setup-upload?" + urlencode(params)
    if answer == "upload":
        code, result = server.request("POST", route, raw=b"inert fixture bytes")
        assert Path(result["path"]) == root / setup.USER_FILES_DIR / "fixture.bin"
    else:
        code, result = server.request("POST", "/api/setup-resume", {
            "model": alias, "note": "Fixture file placed; inspect before use.",
            "expected_request_sha256": token})
    assert code == 200 and result["ok"] is True
    assert result["accepted_request_sha256"] == token
    ready = setup.request(root)
    assert result["request"] == ready and ready["status"] == "ready"
    assert ready["request_sha256"] != token

    # A repeat cannot overwrite the delivered bytes or consume a newer request.
    code, _ = server.request("POST", route, raw=b"duplicate must not be saved")
    assert code == 409 and setup.request(root) == ready
    if answer == "upload":
        assert (root / setup.USER_FILES_DIR / "fixture.bin").read_bytes() == b"inert fixture bytes"
    else:
        assert not (root / setup.USER_FILES_DIR).exists()
    assert (neighbor_root / setup.REQUEST_FILE).read_bytes() == neighbor_before
    assert not (neighbor_root / setup.USER_FILES_DIR).exists()
    assert not install_locations.default_root(server.work, name).exists()
    assert not (root / "installation-test.json").exists()
    assert not (root / "status.json").exists()
    assert all(p.read_bytes() == contents for p, contents in source_contracts.items())
