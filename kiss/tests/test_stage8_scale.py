"""Stage 8: anything without a proven lock is unsupported on this host, never "installing"."""
import json
from pathlib import Path

import pytest
import yaml

from kiss_cli import api, ki_lock, paths, providers, setup_jobs
from .test_gui_setup_jobs import ready  # noqa: F401 - fixture
from .test_setup_final_runtime import case  # noqa: F401 - fixture
from .test_setup_platform_gate import spy_providers

ROOT = Path(__file__).resolve().parents[2]


def _direct_refused(c, payload):
    # The payload carries what the Setup page shows about the lock (None when there is none at all).
    return "no proven installation lock" in payload["error"] and "lock" in payload and not (payload["lock"] or {}).get("usable")


def test_no_lock_refuses_a_direct_install_before_any_provider_or_job(ready, monkeypatch):
    c = ready
    calls = spy_providers(monkeypatch)
    c.handler._stream_agent_setup({"model": "Demo", "provider": "api:deepseek"})
    status, payload = c.responses[-1]
    assert status == 409 and _direct_refused(c, payload), payload
    assert "repair mode" in payload["error"] and "kiss/locks/Demo/" in payload["error"]
    assert calls == [] and c.output == []
    assert setup_jobs.status(c.workroot, "Demo") is None


def test_installation_only_is_also_a_direct_install(ready, monkeypatch):
    c = ready
    calls = spy_providers(monkeypatch)
    c.handler._stream_agent_setup({"model": "Demo", "provider": "api:deepseek", "installation_only": True})
    assert c.responses[-1][0] == 409 and calls == []


def test_explicit_direct_mode_is_a_recorded_legacy_choice(ready, monkeypatch):
    c = ready
    calls = spy_providers(monkeypatch)
    c.handler._stream_agent_setup({"model": "Demo", "provider": "api:deepseek", "agent_mode": "direct"})
    assert calls == [1]
    assert setup_jobs.status(c.workroot, "Demo") is not None


@pytest.mark.parametrize("request_extra", [{"agent_mode": "lock-author"}, {"discover_existing": True}])
def test_repair_mode_and_discovery_are_not_gated(ready, monkeypatch, request_extra):
    c = ready
    calls = spy_providers(monkeypatch)
    c.handler._stream_agent_setup({"model": "Demo", "provider": "api:deepseek", **request_extra})
    assert calls == [1], c.responses


def test_a_verified_installation_is_never_gated(ready, monkeypatch):
    c = ready
    monkeypatch.setattr(c.handler, "_status_for", lambda ki, **kw: {"state": "verified", "can_run": True})
    calls = spy_providers(monkeypatch)
    c.handler._stream_agent_setup({"model": "Demo", "provider": "api:deepseek"})
    assert calls == [1]


def test_status_without_a_lock_is_unsupported_here(ready):
    c = ready
    status = c.handler._status_for(c.ki)
    assert status["label"] == ki_lock.no_lock_label() == f"No installation lock for {ki_lock.platform_label(ki_lock.host_platform())}"
    assert status["can_run"] is False and status["state"] in {"setup", "manual"}
    coverage = status["lock_coverage"]
    assert coverage["covered"] is False and coverage["platform"] == ki_lock.host_platform()
    assert "Demo" in coverage["detail"] and "repair mode" in coverage["detail"]
    # A covered KI keeps its ordinary pre-setup label.
    c.handler._lock_coverage = lambda ki: {"covered": True, "platform": "windows", "identity": "x"}
    covered = c.handler._status_for(c.ki)
    assert covered["label"] in {"Setup needed", "Ready to set up", "No install route"}
    assert "lock_coverage" not in covered


def test_agent_prompt_states_the_missing_lock(ready):
    c = ready
    cfg = paths.KissConfig.default(c.root)
    text = c.handler._software_status_prompt([c.ki], cfg)
    assert ki_lock.no_lock_label() in text
    assert "No proven installation lock covers it on this host" in text


def test_no_lock_wording_is_portable():
    assert ki_lock.no_lock_label("windows") == "No installation lock for Windows"
    assert ki_lock.no_lock_label("macos") == "No installation lock for macOS"
    assert ki_lock.platform_label("") == "this platform" and ki_lock.platform_label("solaris") == "solaris"
    assert ki_lock.no_lock_label(None) == ki_lock.no_lock_label(ki_lock.host_platform())
    text = ki_lock.no_lock_explanation("APEX", "windows")
    assert text.startswith("APEX has no proven installation lock for Windows")
    assert "kiss/locks/APEX/" in text and "\\" not in text


# --- tools/lock_pip_package.py: a package lock from a pip dry-run report -----------------------

def _tool():
    import importlib.util
    spec = importlib.util.spec_from_file_location("lock_pip_package", ROOT / "tools" / "lock_pip_package.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _report(requested_url, requested_sha="c" * 64):
    return {"install": [
        {"requested": True, "metadata": {"name": "demo-pkg", "version": "1.2.3"},
         "download_info": {"url": requested_url, "archive_info": {"hashes": {"sha256": requested_sha}}}},
        {"requested": False, "metadata": {"name": "numpy", "version": "2.4.6"},
         "download_info": {"url": "https://files.pythonhosted.org/x/numpy-2.4.6-cp311-cp311-win_amd64.whl",
                           "archive_info": {"hashes": {"sha256": "d" * 64}}}},
        {"requested": False, "metadata": {"name": "PyYAML", "version": "6.0.4"},
         "download_info": {"url": "https://files.pythonhosted.org/x/PyYAML-6.0.4.tar.gz",
                           "archive_info": {"hashes": {"sha256": "e" * 64}}}},
    ]}


def test_wheel_report_becomes_a_draft_package_lock():
    tool = _tool()
    doc = tool.build_lock(_report("https://files.pythonhosted.org/x/demo_pkg-1.2.3-py3-none-any.whl"),
                          model="Demo", module="demo_pkg", platform="windows", architecture="x86_64",
                          resolver="pip 26.3 on CPython 3.11 win-amd64")
    assert doc["status"] == "draft" and doc["provenance"]["distribution"] == "demo-pkg==1.2.3"
    assert doc["artifacts"] == [{"name": "demo-pkg-wheel", "kind": "wheel", "sha256": "c" * 64,
                                 "url": "https://files.pythonhosted.org/x/demo_pkg-1.2.3-py3-none-any.whl"}]
    assert "build" not in doc
    assert doc["python"]["requirements"] == ["numpy==2.4.6", "PyYAML==6.0.4"]   # the product is never a pin
    assert doc["product"]["kind"] == "package" and doc["product"]["module"] == "demo_pkg"
    assert doc["product"]["expect_python_output"] == r"demo\-pkg 1\.2\.3"
    assert "importlib.metadata" in doc["product"]["python_probe"][1]
    lock, errors = ki_lock.validate(doc)
    assert errors == [] and lock is not None and not lock.proven


def test_sdist_report_pins_the_build_backend_and_builds_without_isolation():
    tool = _tool()
    report = _report("https://files.pythonhosted.org/x/demo_pkg-1.2.3.tar.gz")
    with pytest.raises(ValueError, match="sdist.*setuptools"):
        tool.build_lock(report, model="Demo", module="demo_pkg", platform="windows", architecture="x86_64")
    doc = tool.build_lock(report, model="Demo", module="demo_pkg", platform="windows", architecture="x86_64",
                          extra_pins=["setuptools==84.2.1", "wheel==0.48.0"], probe="import demo_pkg; print('demo ok')",
                          expect="demo ok")
    artifact = doc["artifacts"][0]
    assert artifact["kind"] == "archive" and artifact["into"] == "source/demo-pkg" and artifact["strip_components"] == 1
    step = doc["build"]["steps"][0]["command"]
    assert step[:4] == ["$PYTHON", "-m", "pip", "install"] and "--no-build-isolation" in step and "--no-index" in step
    assert step[-1] == "$PREFIX/source/demo-pkg"
    assert "setuptools==84.2.1" in doc["python"]["requirements"] and "wheel==0.48.0" in doc["python"]["requirements"]
    assert doc["product"]["python_probe"] == ["-c", "import demo_pkg; print('demo ok')"]
    assert ki_lock.validate(doc)[1] == []


def test_tool_writes_the_library_lock_and_refuses_to_overwrite(tmp_path):
    tool = _tool()
    report = tmp_path / "r.json"
    report.write_text(json.dumps(_report("https://files.pythonhosted.org/x/demo_pkg-1.2.3-py3-none-any.whl")),
                      encoding="utf-8")
    args = ["--model", "Demo", "--report", str(report), "--module", "demo_pkg", "--library", str(tmp_path),
            "--platform", "windows", "--architecture", "x86_64"]
    assert tool.main(args) == 0
    path = tmp_path / "kiss" / "locks" / "Demo" / "windows-x86_64.yaml"
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert doc["model"] == "Demo" and doc["artifacts"][0]["kind"] == "wheel"
    assert str(tmp_path) not in path.read_text(encoding="utf-8")   # no machine paths in a shared lock
    assert tool.main(args) == 2
    assert tool.main(args + ["--force"]) == 0
    bad = _report("https://files.pythonhosted.org/x/demo_pkg-1.2.3-py3-none-any.whl")
    bad["install"].append(dict(bad["install"][0]))
    report.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(ValueError, match="exactly one requested"):
        tool.main(args + ["--force"])


# --- the shipped stage 8 locks are proven, host-installable and free of machine paths ----------

SHIPPED_LOCKS = sorted(p.parent.name for p in (ROOT / "kiss" / "locks").glob("*/windows-x86_64.yaml"))


@pytest.mark.parametrize("model", SHIPPED_LOCKS)
def test_every_shipped_windows_lock_is_proven_and_portable(model):
    # Stage 8: the library ships no drafts; every lock installs without an agent and names no machine.
    path = ki_lock.lock_path(ROOT, model, "windows", "x86_64", prebuilt=False)
    text = path.read_text(encoding="utf-8")
    lock = ki_lock.load(path)
    assert lock.status in {"proven", "manual"} and lock.host_installable and lock.usable
    assert "$PREFIX-venv" not in text and "pytest-of" not in text
    assert "D:\\" not in text and "C:\\Users" not in text and "GFRelease" not in text
    for artifact in [*lock.artifacts, *lock.toolchain]:
        assert artifact.url.startswith("https://")
        assert artifact.size is not None or artifact.kind == "manual"   # a supplied file's size may be unknown
    if lock.product.kind == "package":
        # pip closures are pinned as requirements; a conda-environment lock pins its closure as package artifacts
        # and brings its own interpreter instead.
        assert (lock.python_requirements or lock.python_interpreter) and lock.product.python_probe
    else:
        # A file product is pinned by bytes, or probed when its build is declared non-reproducible.
        assert (lock.product.verify == "bytes" and lock.product.sha256) or lock.product.version_probe is not None \
            or lock.status == "manual"


def test_artifact_file_names_never_carry_a_url_query():
    """GitLab API archives (`archive.zip?sha=<commit>`) must cache under a legal Windows name."""
    from kiss_cli import lock_install
    url = "https://code.usgs.gov/api/v4/projects/261/repository/archive.zip?sha=969c409f7bc63e7616ebe34dfd5f6afd967f2d2d"
    assert lock_install.url_filename(url) == "archive.zip"
    assert lock_install.url_filename("https://example.invalid/", "fallback") == "fallback"
    assert lock_install.url_filename("https://files.pythonhosted.org/x/demo-1.0-py3-none-any.whl") == "demo-1.0-py3-none-any.whl"


def test_archive_only_filter_keeps_the_selected_members(tmp_path):
    """`only` extracts just the members below the named post-strip paths (PCR-GLOBWB's sample
    configurations carry paths longer than Windows allows; the model lives in one directory)."""
    import io
    import zipfile
    from kiss_cli import lock_install

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name in ("repo-abc/model/a.py", "repo-abc/model/sub/b.py", "repo-abc/README.md",
                     "repo-abc/config/" + "x" * 300 + "/long.ini", "repo-abc/modelling/not_model.py"):
            zf.writestr(name, "data")
    archive = tmp_path / "repo.zip"
    archive.write_bytes(buf.getvalue())
    count = lock_install.extract(archive, tmp_path / "out", strip_components=1, only=("model", "README.md"))
    files = sorted(str(p.relative_to(tmp_path / "out")).replace("\\", "/") for p in (tmp_path / "out").rglob("*") if p.is_file())
    assert count == 3 and files == ["README.md", "model/a.py", "model/sub/b.py"]
    # Without the filter the over-long sample path is what fails on Windows (or is extracted elsewhere).
    assert lock_install._selected("config/x/long.ini", ()) and not lock_install._selected("modelling/x.py", ("model",))


def test_archive_only_is_validated_as_relative_archive_paths():
    base = {"name": "x", "kind": "archive", "url": "https://example.invalid/x.zip", "sha256": "0" * 64, "size": 1,
            "strip_components": 1, "into": "source/repo"}
    errors: list = []
    artifact = ki_lock._artifact({**base, "only": ["model/", "README.md"]}, "a", errors)
    assert not errors and artifact.only == ("model", "README.md")
    errors = []
    assert ki_lock._artifact({**base, "only": ["../etc"]}, "a", errors) is None and errors
    errors = []
    assert ki_lock._artifact(base, "a", errors).only == ()
