"""Shipped SWAT+ inputs are usable without server paths or writes to the KI."""
import importlib.util
import os
from pathlib import Path
import stat
import subprocess
import sys
import types

import pytest

from kiss_cli import ki_verification, paths, port


REPO = Path(__file__).resolve().parents[2]
KI = REPO / "models" / "SWAT_Plus"


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def runtime(monkeypatch):
    module = load(KI / "swatplus_runtime.py", "swatplus_runtime")
    monkeypatch.setitem(sys.modules, "swatplus_runtime", module)
    monkeypatch.delenv("SWATPLUS_BIN", raising=False)
    return module


def test_binary_selection_prefers_override_then_install_then_server(tmp_path, monkeypatch, runtime):
    monkeypatch.setattr(runtime, "BINARIES", tmp_path / "binaries")
    monkeypatch.setattr(runtime, "MODEL_HOME", tmp_path / "model")
    server = runtime.MODEL_HOME / "bin" / "swatplus_rev59"
    server.parent.mkdir(parents=True)
    server.touch()
    assert runtime.swatplus_binary() == server
    installed = runtime.BINARIES / "swatplus" / ("swatplus.exe" if os.name == "nt" else "swatplus")
    installed.parent.mkdir(parents=True)
    installed.touch()
    assert runtime.swatplus_binary() == installed
    missing = tmp_path / "missing.exe"
    monkeypatch.setenv("SWATPLUS_BIN", str(missing))
    assert runtime.swatplus_binary() == missing  # Explicit selection never falls back.
    assert runtime.swatplus_binary(server) == server


def test_projected_calibrator_uses_shipped_inputs_and_writable_external_copies(tmp_path, monkeypatch):
    cfg = paths.KissConfig.default(tmp_path / "project")
    ki = Path(cfg.roles["ki_root"]) / "SWAT_Plus" / "ki"
    port.materialise(KI, ki, cfg, ki_target=ki, model="SWAT_Plus")
    runtime = load(ki / "swatplus_runtime.py", "swatplus_runtime")
    monkeypatch.setitem(sys.modules, "swatplus_runtime", runtime)
    monkeypatch.delenv("SWATPLUS_BIN", raising=False)
    monkeypatch.syspath_prepend(str(ki))
    runner = load(ki / "tools" / "calib_run.py", "swatplus_calib_paths")
    assert runner.BASE_DECK == ki / "test_cases/xixian_50225601/inputs/TxtInOut"
    assert runner.OBS_FILE == ki / "test_cases/xixian_50225601/inputs/obs/xixian_50225601.txt"
    readonly = runner.BASE_DECK / "file.cio"
    original_mode = readonly.stat().st_mode
    readonly.chmod(stat.S_IREAD)
    before = ki_verification.content_digest(ki)
    try:
        workdir = tmp_path / "project" / "calibration" / "r1"
        runner.ensure_pristine(workdir)
        deck = runner.build_eval_deck(workdir)
        assert runner.PRISTINE_DECK.is_relative_to(workdir)
        assert deck.is_relative_to(workdir)
        runner.verify_deck_is_target_case(deck)
        _, _, identity = runner.load_obs()
        assert identity["stcd"] == "50225601"
        (deck / "file.cio").write_text("candidate changed\n")
        rebuilt = runner.build_eval_deck(workdir)
        assert (rebuilt / "file.cio").read_bytes() == readonly.read_bytes()
        runner.inject(rebuilt, runner.DEFAULTS)
        runner.verify_injection(runner.DEFAULTS, runner.read_back(rebuilt))
        assert ki_verification.content_digest(ki) == before
    finally:
        readonly.chmod(original_mode)


def test_calibrator_rejects_workdir_in_ki_and_escaped_eval(tmp_path, monkeypatch, runtime):
    monkeypatch.syspath_prepend(str(KI))
    runner = load(KI / "tools" / "calib_run.py", "swatplus_calib_guard")
    with pytest.raises(ValueError, match="read-only inputs"):
        runner.ensure_pristine(KI / "unsafe")
    monkeypatch.setenv("KDT_CALIB_EVAL_ID", "x/../../../../outside")
    with pytest.raises(SystemExit) as failure:
        runner.build_eval_deck(tmp_path / "work")
    assert failure.value.code == 1
    assert not (tmp_path / "outside").exists()


@pytest.mark.parametrize("link_name", ["calib_pristine", "calib_pristine/TxtInOut", "calib_pristine/.ready"])
def test_pristine_nested_link_cannot_write_into_ki(tmp_path, monkeypatch, runtime, link_name):
    monkeypatch.syspath_prepend(str(KI))
    runner = load(KI / "tools" / "calib_run.py", "swatplus_calib_nested_guard")
    fake_ki = tmp_path / "readonly_ki"
    fake_ki.mkdir()
    monkeypatch.setattr(runner, "KI", fake_ki)
    workdir = tmp_path / "work"
    link = workdir / link_name
    link.parent.mkdir(parents=True)
    try:
        link.symlink_to(fake_ki if link.name != ".ready" else fake_ki / "marker", target_is_directory=link.name != ".ready")
    except OSError as exc:
        pytest.skip(f"directory symlink unavailable: {exc}")
    try:
        with pytest.raises(ValueError, match="read-only inputs"):
            runner.ensure_pristine(workdir)
        assert list(fake_ki.iterdir()) == []
    finally:
        link.unlink()


@pytest.mark.parametrize("readonly_root", ["KI", "BASE_DECK"])
def test_metrics_temporary_link_is_rejected_before_run_or_output_removal(
        tmp_path, monkeypatch, runtime, readonly_root):
    monkeypatch.syspath_prepend(str(KI))
    runner = load(KI / "tools" / "calib_run.py", "swatplus_calib_metrics_guard")
    readonly = tmp_path / "readonly inputs"
    readonly.mkdir()
    protected = readonly / "protected.json"
    protected.write_text("original input")
    monkeypatch.setattr(runner, readonly_root, readonly)
    out = tmp_path / "metrics.json"
    out.write_text("existing metrics")
    temporary = out.with_suffix(".json.tmp")
    workdir = tmp_path / "new work"
    try:
        temporary.symlink_to(protected)
    except OSError as exc:
        pytest.skip(f"file symlink unavailable: {exc}")
    monkeypatch.setattr(sys, "argv", ["calib_run.py", "--workdir", str(workdir), "--out", str(out)])
    monkeypatch.setattr(runner, "load_requested", lambda: pytest.fail("unsafe run reached parameter loading"))
    try:
        with pytest.raises(ValueError, match="read-only inputs"):
            runner.main()
        assert protected.read_text() == "original input"
        assert out.read_text() == "existing metrics"
        assert not workdir.exists()
    finally:
        temporary.unlink()


def test_preflight_bengbu_optional_but_xixian_essential(tmp_path, monkeypatch, runtime):
    monkeypatch.syspath_prepend(str(KI))
    preflight = load(KI / "preflight_check.py", "swatplus_preflight_inputs")
    monkeypatch.setattr(preflight, "RUN_TXTINOUT", tmp_path / "missing_bengbu")
    preflight.check_required_txtinout()
    failures = [c for c in preflight.checks if c["status"] == "fail"]
    assert len(failures) == 1
    assert not failures[0]["critical"]
    assert "optional Bengbu verifier" in failures[0]["fix"]
    preflight.checks.clear()
    monkeypatch.setattr(preflight, "xixian_inputs", lambda: (tmp_path / "missing_xixian", tmp_path / "obs"))
    preflight.check_required_txtinout()
    assert any(c["critical"] and c["status"] == "fail" for c in preflight.checks)


@pytest.mark.parametrize("revision, passes", [("59.3", True), ("62.0.0", False)])
def test_binary_discovery_does_not_relax_revision_requirement(tmp_path, monkeypatch, runtime, revision, passes):
    monkeypatch.syspath_prepend(str(KI))
    preflight = load(KI / "preflight_check.py", "swatplus_preflight_version")
    binary = tmp_path / "swatplus.exe"
    binary.touch()
    binary.chmod(binary.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(preflight, "subprocess", types.SimpleNamespace(
        run=lambda *a, **kw: subprocess.CompletedProcess(a, 0, f"SWAT+ Revision {revision}", ""),
        PIPE=subprocess.PIPE, STDOUT=subprocess.STDOUT, TimeoutExpired=subprocess.TimeoutExpired))
    assert preflight.check_binary_starts(binary) is passes
    assert preflight.checks[-1]["critical"]
