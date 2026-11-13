"""Desktop environments supply both LISFLOOD's launcher and matching Python."""
import importlib.util
from pathlib import Path
import stat

import pytest


KI = Path(__file__).resolve().parents[2] / "models" / "LISFLOOD"


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def executable(path, content=b""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


@pytest.mark.parametrize("python_rel, launcher_rel", [("python.exe", "Scripts/lisflood.exe"),
                                                    ("bin/python", "bin/lisflood")])
def test_configured_environment_precedes_server_and_path(tmp_path, monkeypatch, python_rel, launcher_rel):
    run = load(KI / "tools/run_lisflood.py", "lisflood_run_paths")
    python = executable(tmp_path / "configured" / python_rel)
    engine = executable(tmp_path / "configured" / launcher_rel)
    server = executable(tmp_path / "server/lisflood")
    monkeypatch.setattr(run, "CONFIGURED_PYTHON", python)
    monkeypatch.setattr(run, "SERVER_LISFLOOD", str(server))
    monkeypatch.delenv("LISFLOOD_BIN", raising=False)
    selected, source = run.resolve_lisflood_bin()
    assert Path(selected) == engine
    assert source == "configured Python environment"
    monkeypatch.setenv("LISFLOOD_BIN", str(server))
    assert Path(run.resolve_lisflood_bin()[0]) == server
    missing = str(tmp_path / "explicit_missing")
    with pytest.raises(RuntimeError, match="--lisflood-bin"):
        run.resolve_lisflood_bin(missing)


@pytest.mark.parametrize("python_rel, launcher_rel", [("python.exe", "Scripts/lisflood.exe"),
                                                    ("bin/python", "bin/lisflood")])
def test_preflight_finds_selected_launchers_interpreter(tmp_path, monkeypatch, python_rel, launcher_rel):
    preflight = load(KI / "preflight_check.py", "lisflood_preflight_paths")
    engine = executable(tmp_path / "selected" / launcher_rel, b"MZ\x00binary launcher")
    python = executable(tmp_path / "selected" / python_rel)
    unrelated = executable(tmp_path / "selected/unrelated/python.exe")
    monkeypatch.setattr(preflight, "CONFIGURED_PYTHON", unrelated)
    assert preflight.run_env_python(engine) == python


def test_shebang_and_empty_launcher_are_handled(tmp_path, monkeypatch):
    preflight = load(KI / "preflight_check.py", "lisflood_preflight_shebang")
    monkeypatch.setattr(preflight, "CONFIGURED_PYTHON", tmp_path / "missing")
    python = executable(tmp_path / "shebang/python3")
    engine = executable(tmp_path / "elsewhere/lisflood", f"#!{python}\n".encode())
    assert preflight.run_env_python(engine) == python
    engine.write_bytes(b"")
    assert preflight.run_env_python(engine) is None
