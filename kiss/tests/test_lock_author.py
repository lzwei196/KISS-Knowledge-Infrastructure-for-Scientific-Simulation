"""Repair mode: the agent authors a candidate lock; the host lints, proves, records and installs it."""
import copy
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from kiss_cli import api, gui, install, ki_lock, lock_author, lock_install, providers, setup_jobs, settings
from .test_lock_install import PROBE_SCRIPT, PRODUCT_NAME, artifact, make_zip, offline  # noqa: F401 - fixture
from .test_gui_setup_jobs import ready  # noqa: F401 - fixture
from .test_setup_final_runtime import case  # noqa: F401 - fixture

PLATFORM = ki_lock.host_platform() or "linux"
ARCH = ki_lock.host_architecture()


def candidate(data: bytes, url="https://example.invalid/releases/v1.2/demo.zip", **extra) -> dict:
    doc = {"kiss_lock_version": 1, "model": "Demo", "platform": PLATFORM, "architecture": ARCH,
           "status": "draft", "generated": "2026-11-21",
           "provenance": {"method": "found the official release page and hashed the download",
                          "source": "https://example.invalid/releases"},
           "artifacts": [artifact("release", url, data)], "toolchain": [], "build": {"steps": []},
           "product": {"path": f"bin/{PRODUCT_NAME}", "version_probe": [], "expect_output": r"Demo 1\.0"}}
    doc.update(extra)
    return doc


def release_zip():
    return make_zip({f"bin/{PRODUCT_NAME}": PROBE_SCRIPT.encode(), "bin/libdemo.dll": b"MZdll"})


# ---------------------------------------------------------------------- lint

def test_a_complete_candidate_passes_lint():
    assert lock_author.lint(candidate(release_zip()), model="Demo", platform=PLATFORM, architecture=ARCH) == []


@pytest.mark.parametrize("mutate, message", [
    (lambda d: d.update(model="Other"), "model must be"),
    (lambda d: d.update(platform="linux" if PLATFORM != "linux" else "windows"), "target this host"),
    (lambda d: d["artifacts"][0].pop("size"), "size is required"),
    (lambda d: d["artifacts"][0].update(url="http://example.invalid/demo.zip"), "https"),
    (lambda d: d["artifacts"][0].update(url="https://example.invalid/releases/latest/demo.zip"), "not a versioned URL"),
    (lambda d: d["build"]["steps"].append({"command": ["cmake", "--build", "."]}), "pinned toolchain"),
    (lambda d: d["build"]["steps"].append({"command": ["$PYTHON", "-c", "x | y"]}), "shell operators"),
    (lambda d: d.update(python={"interpreter": "env/python.exe"}), "python.interpreter"),
    (lambda d: d["product"].pop("version_probe"), "version_probe"),
    (lambda d: d["product"].update(sha256="a" * 64, size=5), "do not pre-fill product.sha256"),
    (lambda d: d["product"].update(observed_example={"sha256": "a" * 64}), "observed_"),
    (lambda d: d["build"]["steps"].append({"command": ["$PYTHON", "C:\\Users\\someone\\build.py"]}), "host path"),
    (lambda d: d["provenance"].pop("source"), "provenance.method and provenance.source"),
    (lambda d: d.update(artifacts=[]), "artifacts"),
])
def test_lint_rejects_what_an_agent_must_not_smuggle(mutate, message):
    doc = candidate(release_zip())
    mutate(doc)
    problems = lock_author.lint(doc, model="Demo", platform=PLATFORM, architecture=ARCH)
    assert any(message in p for p in problems), problems


def test_parse_rejects_empty_oversized_and_non_mapping_candidates():
    for text in ("", "   ", "- a\n- b\n", "x" * (lock_author.MAX_CANDIDATE_BYTES + 1)):
        with pytest.raises(lock_author.CandidateError):
            lock_author.parse(text)
    with pytest.raises(lock_author.CandidateError, match="valid YAML"):
        lock_author.parse("a: [b\n")
    assert lock_author.parse("model: Demo\n") == {"model": "Demo"}


# --------------------------------------------------------------------- proof

def test_prove_records_a_host_receipted_workspace_lock(offline, tmp_path):
    data = release_zip()
    doc = candidate(data)
    offline[doc["artifacts"][0]["url"]] = data
    workspace = tmp_path / "work"
    workspace.mkdir()
    lines = []
    report = lock_author.prove(doc, workspace=workspace, model="Demo", platform=PLATFORM, architecture=ARCH,
                               python=sys.executable, env={}, provider="api:fixture", emit=lines.append)
    assert report["ok"]
    recorded = Path(report["lock"])
    assert recorded == lock_author.lock_file(workspace, "Demo", PLATFORM, ARCH)
    proven = yaml.safe_load(recorded.read_text(encoding="utf-8"))
    assert proven["status"] == "proven"
    assert proven["product"]["sha256"] == hashlib.sha256(PROBE_SCRIPT.encode()).hexdigest()
    assert proven["provenance"]["authored_by"] == "setup agent (api:fixture)"
    assert proven["provenance"]["proved"]["method"].startswith("host lock_install.prove")
    assert "Candidate proved" in "".join(lines) and "Proving the candidate lock from an empty prefix" in "".join(lines)
    found = lock_author.find(workspace, "Demo", PLATFORM, ARCH)
    assert found is not None and found.proven and found.identity == report["identity"]
    described = lock_author.describe(workspace, "Demo", PLATFORM, ARCH)
    assert described["source"] == "workspace" and described["usable"] and described["authored_by"] == "setup agent (api:fixture)"
    # Proof artefacts: the candidate as submitted, the report, an empty-prefix run; the download went to the shared cache.
    attempt = Path(report["attempt"])
    assert (attempt / "candidate.yaml").is_file() and (attempt / "report.json").is_file()
    assert any((workspace / lock_author.CACHE_DIR).iterdir())


def test_a_failed_proof_is_rejected_with_the_runner_s_reason(offline, tmp_path):
    data = release_zip()
    doc = candidate(data)
    doc["product"]["expect_output"] = r"Other 9\.9"
    offline[doc["artifacts"][0]["url"]] = data
    workspace = tmp_path / "work"
    workspace.mkdir()
    with pytest.raises(lock_author.CandidateError, match="did not prove.*did not match"):
        lock_author.prove(doc, workspace=workspace, model="Demo", platform=PLATFORM, architecture=ARCH,
                          python=sys.executable, env={}, provider="x")
    assert lock_author.find(workspace, "Demo", PLATFORM, ARCH) is None
    doc["product"]["expect_output"] = r"Demo 1\.0"
    doc["artifacts"][0]["sha256"] = "f" * 64
    with pytest.raises(lock_author.CandidateError, match="did not prove"):
        lock_author.prove(doc, workspace=workspace, model="Demo", platform=PLATFORM, architecture=ARCH,
                          python=sys.executable, env={}, provider="x")


def test_an_agent_written_lock_without_a_host_receipt_is_never_trusted(offline, tmp_path):
    data = release_zip()
    doc = candidate(data)
    offline[doc["artifacts"][0]["url"]] = data
    workspace = tmp_path / "work"
    workspace.mkdir()
    report = lock_author.prove(doc, workspace=workspace, model="Demo", platform=PLATFORM, architecture=ARCH,
                               python=sys.executable, env={}, provider="x")
    path = Path(report["lock"])
    original = path.read_text(encoding="utf-8")
    # The agent edits the recorded lock afterwards: bytes no longer match the receipt.
    path.write_text(original.replace("proven", "proven") + "# tampered\n", encoding="utf-8")
    assert lock_author.find(workspace, "Demo", PLATFORM, ARCH) is None
    path.write_text(original, encoding="utf-8", newline="\n")
    assert lock_author.find(workspace, "Demo", PLATFORM, ARCH) is not None
    # A lock the agent writes itself, with a forged receipt.
    forged = lock_author.lock_file(workspace, "Forged", PLATFORM, ARCH)
    forged.parent.mkdir(parents=True)
    forged_doc = {**yaml.safe_load(original), "model": "Forged"}
    forged.write_text(yaml.safe_dump(forged_doc), encoding="utf-8")
    receipt = json.loads(lock_author.receipt_file(path).read_text(encoding="utf-8"))
    receipt["model"] = "Forged"
    receipt["lock_sha256"] = hashlib.sha256(forged.read_bytes()).hexdigest()
    lock_author.receipt_file(forged).write_text(json.dumps(receipt), encoding="utf-8")
    assert lock_author.find(workspace, "Forged", PLATFORM, ARCH) is None
    lock_author.receipt_file(forged).unlink()
    assert lock_author.find(workspace, "Forged", PLATFORM, ARCH) is None


def test_inspect_download_hashes_once_into_the_shared_cache(offline, tmp_path):
    data = release_zip()
    offline["https://example.invalid/releases/v1.2/demo.zip"] = data
    workspace = tmp_path / "work"
    workspace.mkdir()
    result = lock_author.inspect("https://example.invalid/releases/v1.2/demo.zip", workspace=workspace, env={})
    assert result["sha256"] == hashlib.sha256(data).hexdigest() and result["size"] == len(data)
    assert result["kind"] == "zip" and f"bin/{PRODUCT_NAME}" in result["members"]
    cached = workspace / lock_author.CACHE_DIR / result["cached_as"]
    assert cached.is_file() and result["cached_as"].startswith(result["sha256"][:16])
    # The proof of a lock pinning these bytes needs no second download.
    offline.clear()
    doc = candidate(data)
    report = lock_author.prove(doc, workspace=workspace, model="Demo", platform=PLATFORM, architecture=ARCH,
                               python=sys.executable, env={}, provider="x")
    assert report["ok"]
    with pytest.raises(lock_author.CandidateError, match="https"):
        lock_author.inspect("http://example.invalid/x", workspace=workspace, env={})


def test_guidance_names_the_rules_and_the_channel():
    api_text = lock_author.guidance(model="Demo", platform="windows", architecture="x86_64", cli=False,
                                    candidate_path=lock_author.CANDIDATE_FILE)
    assert "REPAIR MODE" in api_text and "propose_lock" in api_text and "model: Demo" in api_text
    assert "never latest/master" in api_text and "$PREFIX/.toolchain/" in api_text
    cli_text = lock_author.guidance(model="Demo", platform="windows", architecture="x86_64", cli=True,
                                    candidate_path=lock_author.CANDIDATE_FILE)
    assert lock_author.CANDIDATE_FILE in cli_text and "propose_lock" not in cli_text


# ------------------------------------------------------------------- API tools

def test_api_tools_route_proposals_and_refuse_direct_installation(tmp_path):
    ki = SimpleNamespace(name="Demo", root=tmp_path / "ki")
    ki.root.mkdir()
    from kiss_cli import paths
    cfg = paths.KissConfig.default(tmp_path / "work")
    seen = {}
    context = {"lock_author": True, "project_root": tmp_path / "work",
               "propose_lock": lambda text: seen.setdefault("text", text) and {"proven": True, "lock": "Demo lock"},
               "inspect_download": lambda url: {"url": url, "sha256": "a" * 64},
               "run_builtin": lambda: "should not run"}
    result = json.loads(api.execute_tool("propose_lock", {"lock_yaml": "model: Demo\n"}, ki, cfg,
                                         setup_mode=True, setup_context=context))
    assert result == {"proven": True, "lock": "Demo lock"} and seen["text"] == "model: Demo\n"
    result = json.loads(api.execute_tool("inspect_download", {"url": "https://example.invalid/x.zip"}, ki, cfg,
                                         setup_mode=True, setup_context=context))
    assert result["sha256"] == "a" * 64
    for name, args in (("run_builtin_setup", {}), ("write_work_file", {"path": "x.txt", "content": "y"}),
                       ("replace_work_text", {"path": "x.txt", "old": "a", "new": "b"}),
                       ("run_setup_command", {"argv": ["python", "-c", "1"]})):
        with pytest.raises(api.ToolError, match="not available in repair mode"):
            api.execute_tool(name, args, ki, cfg, setup_mode=True, setup_context=context)
    with pytest.raises(api.ToolError, match="requires an active repair-mode setup"):
        api.execute_tool("propose_lock", {"lock_yaml": "x"}, ki, cfg, setup_mode=True, setup_context={"project_root": tmp_path / "work"})
    with pytest.raises(api.ToolError, match="accepts only lock_yaml"):
        api.execute_tool("propose_lock", {"yaml": "x"}, ki, cfg, setup_mode=True, setup_context=context)
    names = {tool["name"] for tool in api._tools(setup_mode=True)} if hasattr(api, "_tools") else None
    if names is not None:
        assert {"propose_lock", "inspect_download"} <= names


# ------------------------------------------------------------------ host route

def spy_run_install(monkeypatch):
    seen = []

    def run_install(ki, man, root, emit, repo_root, **kwargs):
        seen.append(kwargs)
        emit("fixture deterministic install\n")

    monkeypatch.setattr(gui, "run_install", run_install)
    return seen


def test_cli_repair_mode_proves_the_candidate_file_then_installs_from_it(ready, monkeypatch, offline):
    c = ready
    data = release_zip()
    doc = candidate(data)
    offline[doc["artifacts"][0]["url"]] = data
    monkeypatch.setattr(gui.Handler, "_lock_for", lambda self, ki: ki_lock.find(c.library, ki.name) or lock_author.find(c.root, ki.name))
    seen = spy_run_install(monkeypatch)
    postures = []

    def provider(prov, prompt, root, **kwargs):
        postures.append(kwargs["pol"].posture)
        assert "REPAIR MODE" in prompt and lock_author.CANDIDATE_FILE in prompt
        target = Path(root) / lock_author.CANDIDATE_FILE
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(yaml.safe_dump(doc), encoding="utf-8")
        yield "Authored the lock from the official release page.\n"

    fake = providers.Provider(name="fixture", binary="fixture", argv=["fixture"], output="text", label="Fixture CLI")
    monkeypatch.setitem(providers.PROVIDERS, "fixture", fake)
    monkeypatch.setattr(providers, "run", provider)
    monkeypatch.setattr(api, "run", lambda *a, **k: iter(["unused"]))
    c.handler._stream_agent_setup({"model": "Demo", "provider": "cli:fixture", "agent_mode": "lock-author"})
    text = "".join(c.output)
    assert "Repair mode: the agent may only author a lock" in text
    assert "Candidate proved" in text and "Installing from the proved lock" in text, text
    assert postures == [gui.policy.Posture.LEAST_PRIVILEGE]
    assert len(seen) == 1 and seen[0]["lock"].identity.startswith("Demo ") and seen[0]["lock"].proven
    assert lock_author.find(c.root, "Demo") is not None
    job = setup_jobs.status(c.workroot, "Demo")
    assert job["state"] in {"completed", "failed"}, job


def test_cli_repair_mode_without_a_candidate_fails_honestly(ready, monkeypatch):
    c = ready
    seen = spy_run_install(monkeypatch)
    fake = providers.Provider(name="fixture", binary="fixture", argv=["fixture"], output="text", label="Fixture CLI")
    monkeypatch.setitem(providers.PROVIDERS, "fixture", fake)
    monkeypatch.setattr(providers, "run", lambda *a, **k: iter(["I installed it myself.\n"]))
    c.handler._stream_agent_setup({"model": "Demo", "provider": "cli:fixture", "agent_mode": "lock-author"})
    text = "".join(c.output)
    assert "ended its turn without writing" in text
    assert seen == []
    assert setup_jobs.status(c.workroot, "Demo")["state"] == "failed"


def test_cli_repair_mode_rejects_a_bad_candidate_with_reasons(ready, monkeypatch):
    c = ready
    seen = spy_run_install(monkeypatch)
    bad = candidate(release_zip())
    bad["artifacts"][0]["url"] = "https://example.invalid/latest/demo.zip"
    bad["build"] = {"steps": [{"command": ["make"]}]}

    def provider(prov, prompt, root, **kwargs):
        target = Path(root) / lock_author.CANDIDATE_FILE
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(yaml.safe_dump(bad), encoding="utf-8")
        yield "done\n"

    fake = providers.Provider(name="fixture", binary="fixture", argv=["fixture"], output="text", label="Fixture CLI")
    monkeypatch.setitem(providers.PROVIDERS, "fixture", fake)
    monkeypatch.setattr(providers, "run", provider)
    c.handler._stream_agent_setup({"model": "Demo", "provider": "cli:fixture", "agent_mode": "lock-author"})
    text = "".join(c.output)
    assert "Candidate lock rejected" in text and "not a versioned URL" in text and "pinned toolchain" in text
    assert seen == [] and setup_jobs.status(c.workroot, "Demo")["state"] == "failed"


def test_api_repair_mode_exposes_the_proposal_capability(ready, monkeypatch, offline):
    c = ready
    data = release_zip()
    doc = candidate(data)
    offline[doc["artifacts"][0]["url"]] = data
    monkeypatch.setattr(gui.Handler, "_lock_for", lambda self, ki: ki_lock.find(c.library, ki.name) or lock_author.find(c.root, ki.name))
    seen = spy_run_install(monkeypatch)
    outcomes = []

    def provider(prov, live_ki, cfg, system, task, **kwargs):
        context = kwargs["setup_context"]
        assert context["lock_author"] is True and "REPAIR MODE" in system and "propose_lock" in system
        outcomes.append(json.loads(api.execute_tool("propose_lock", {"lock_yaml": yaml.safe_dump(doc)}, live_ki, cfg,
                                                    setup_mode=True, setup_context=context)))
        yield "Proposed the lock.\n"

    monkeypatch.setattr(api, "run", provider)
    monkeypatch.setattr(providers, "run", lambda *a, **k: iter(["unused"]))
    c.handler._stream_agent_setup({"model": "Demo", "provider": "api:deepseek", "agent_mode": "lock-author"})
    assert outcomes and outcomes[0]["proven"] is True and outcomes[0]["lock"].startswith("Demo ")
    assert len(seen) == 1 and seen[0]["lock"].proven
    assert "fixture deterministic install" in outcomes[0]["install_report"]


def test_legacy_mode_is_unchanged_without_the_flag(ready, monkeypatch):
    c = ready
    seen = spy_run_install(monkeypatch)
    captured = {}

    def provider(prov, live_ki, cfg, system, task, **kwargs):
        captured["context"] = kwargs["setup_context"]
        captured["system"] = system
        yield "legacy agent ran\n"

    monkeypatch.setattr(api, "run", provider)
    # Stage 8: the legacy direct install is an explicit, recorded choice.
    c.handler._stream_agent_setup({"model": "Demo", "provider": "api:deepseek", "agent_mode": "direct"})
    assert captured["context"]["lock_author"] is False and captured["context"]["propose_lock"] is None
    assert "REPAIR MODE" not in captured["system"]
    assert seen == []


def test_setup_state_reports_a_workspace_lock(ready, offline):
    c = ready
    data = release_zip()
    doc = candidate(data)
    offline[doc["artifacts"][0]["url"]] = data
    lock_author.prove(doc, workspace=c.root, model="Demo", platform=PLATFORM, architecture=ARCH,
                      python=sys.executable, env={}, provider="api:fixture")
    c.handler._workdir = lambda ki: c.root
    state = c.handler._lock_state(c.ki)
    assert state["source"] == "workspace" and state["usable"] and state["authored_by"] == "setup agent (api:fixture)"
    assert c.handler._lock_for(c.ki).identity == state["identity"]
