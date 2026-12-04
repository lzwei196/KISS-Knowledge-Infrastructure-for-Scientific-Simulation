"""Installing the shared helpers never changes what the interpreter already holds."""
from pathlib import Path
from types import SimpleNamespace

from kiss_cli import install, setup

FREEZE = "numpy==1.26.4\nxarray==2023.8.0\n-e git+https://example.invalid/x#egg=x\nlocalpkg @ file:///C:/somewhere\npip==26.3\n"


def _drive(monkeypatch, tmp_path, freeze_output):
    live = tmp_path / "ki_tools_common"
    live.mkdir()
    monkeypatch.setattr(setup, "prepare_common", lambda *_a, **_k: live)
    calls = []

    def fake_run(cmd, timeout=None, cwd=None, env=None):
        calls.append(list(cmd))
        if cmd[1:3] == ["-I", "-c"] and "distributions" in cmd[3]:
            return 0, freeze_output
        if cmd[1:4] == ["-m", "pip", "install"]:
            return 0, ""
        return 0, str(live.resolve())   # the import probe reports the installed copy

    monkeypatch.setattr(install, "_run", fake_run)
    cfg = SimpleNamespace(python="C:/env/python.exe")
    step = install.install_ki_tools_common(cfg, tmp_path)
    return step, calls


def test_pip_is_constrained_to_the_frozen_versions(monkeypatch, tmp_path):
    step, calls = _drive(monkeypatch, tmp_path, FREEZE)
    assert step.ok, step.detail
    installs = [c for c in calls if c[1:4] == ["-m", "pip", "install"]]
    assert installs and "-c" in installs[0]
    constraints = Path(installs[0][installs[0].index("-c") + 1]).read_text(encoding="utf-8")
    assert constraints.splitlines() == ["numpy==1.26.4", "xarray==2023.8.0", "pip==26.3"]
    assert "with extras" in step.detail


def test_a_fresh_interpreter_gets_no_constraints_file(monkeypatch, tmp_path):
    step, calls = _drive(monkeypatch, tmp_path, "")
    assert step.ok, step.detail
    installs = [c for c in calls if c[1:4] == ["-m", "pip", "install"]]
    assert installs and "-c" not in installs[0]


def test_frozen_constraints_skips_editable_and_direct_url_lines(monkeypatch):
    monkeypatch.setattr(install, "_run", lambda *_a, **_k: (0, FREEZE))
    path = install.frozen_constraints("py")
    assert path is not None
    assert "git+" not in path.read_text(encoding="utf-8") and "@ file" not in path.read_text(encoding="utf-8")
    monkeypatch.setattr(install, "_run", lambda *_a, **_k: (1, "no pip"))
    assert install.frozen_constraints("py") is None


def test_listing_is_importlib_metadata_not_pip_freeze():
    # pip freeze prints conda-built packages as `name @ file:///...`, which pins nothing.
    assert "importlib.metadata" in install.FROZEN_LISTING and "pip" not in install.FROZEN_LISTING
