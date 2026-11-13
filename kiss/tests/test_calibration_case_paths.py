"""Projected calibration cases use shipped inputs and external writable folders."""
import importlib.util
import ntpath
import os
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from kiss_cli import ki_verification, paths, port


REPO = Path(__file__).resolve().parents[2]


def projected(tmp_path, monkeypatch, model):
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    monkeypatch.syspath_prepend(str(REPO / "ki_tools_common"))
    monkeypatch.delitem(sys.modules, "octave_runtime", raising=False)
    for variable in ("MF6_EXECUTABLE", "MODFLOW6_FORWARD_DRIVER", "MODFLOW6_YEARBOOK_DB"):
        monkeypatch.delenv(variable, raising=False)
    cfg = paths.KissConfig.default(tmp_path / "project with spaces")
    cfg.roles["binaries"] = tmp_path / "shared setup" / "binaries"
    ki = Path(cfg.roles["ki_root"]) / model / "ki"
    report = port.materialise(REPO / "models" / model, ki, cfg, ki_target=ki, model=model)
    assert not report.corrupted
    before = ki_verification.content_digest(ki)
    spec = importlib.util.spec_from_file_location("case_paths_" + model, ki / "tools" / "calib_run.py")
    run = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(run)
    return run, ki, cfg, before


@pytest.mark.parametrize("model", ["MARRMoT", "MODFLOW6"])
def test_external_paths_accept_other_drives_and_shares(model, tmp_path, monkeypatch):
    run, _ki, _cfg, _before = projected(tmp_path, monkeypatch, model)
    # Exercise Windows drive/share semantics on every test host, without needing
    # an actual second mounted drive or a network share.
    windows_paths = SimpleNamespace(realpath=ntpath.normpath, commonpath=ntpath.commonpath,
                                    normcase=ntpath.normcase)
    monkeypatch.setattr(run, "os", SimpleNamespace(path=windows_paths))
    monkeypatch.setattr(run, "KI", r"D:\project\models\case\ki")
    assert run.require_external(r"C:\runs\trial\metrics.json") == ntpath.normpath(r"C:\runs\trial\metrics.json")
    assert run.require_external(r"\\server\runs\trial") == ntpath.normpath(r"\\server\runs\trial")
    assert run.require_external(r"D:\project\models\case\ki-other\out.json")
    with pytest.raises(ValueError, match="inside KI"):
        run.require_external(r"d:\PROJECT\models\case\KI\out.json")


@pytest.mark.parametrize("model", ["MARRMoT", "MODFLOW6"])
def test_external_paths_still_reject_symlinks_into_ki(model, tmp_path, monkeypatch):
    run, ki, _cfg, _before = projected(tmp_path, monkeypatch, model)
    outside = tmp_path / "run"
    outside.mkdir()
    link = outside / "scratch"
    try:
        link.symlink_to(ki, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"Host cannot create directory symlinks: {exc}")
    with pytest.raises(ValueError, match="inside KI"):
        run.require_external(link / "future-output.json")
    assert Path(run.require_external(outside / "regular.json")) == outside / "regular.json"


def fake_installed_mf6(cfg):
    name = "mf6.exe" if os.name == "nt" else "mf6"
    binary = Path(cfg.roles["binaries"]) / "modflow6" / "mf6.6.1_test" / "bin" / name
    binary.parent.mkdir(parents=True)
    binary.write_bytes(b"test lookup only, never executed")
    return binary


def test_modflow_packaged_driver_and_db_bind_without_mutating_reference_inputs(tmp_path, monkeypatch):
    run, ki, cfg, before = projected(tmp_path, monkeypatch, "MODFLOW6")
    binary = fake_installed_mf6(cfg)
    case = ki / "test_cases" / "GWSTN_360681210141" / "inputs"
    driver_path = case / "run_and_score.py"
    original = driver_path.read_bytes()
    assert b"KISSPATH_" in original  # projection intentionally preserves fixture bytes
    assert Path(run.resolve_mf6()) == binary.resolve()
    assert Path(run.resolve_obs_db()) == case / "yearbook.db"
    contract = run.load_contract()
    obs, _ = run.load_obs(run.resolve_obs_db(), run.load_declared_observation(contract))
    assert len(obs) == 36 and min(obs) == (2019, 1) and max(obs) == (2021, 12)
    workdir = tmp_path / "run with spaces"
    driver = run.load_forward_driver(str(workdir))
    assert Path(driver.TOOLS) == ki / "tools"
    assert Path(driver.OUTDIR) == workdir / "forward_driver"
    assert Path(driver.MF6) == binary.resolve()
    assert Path(driver.YB_DB) == case / "yearbook.db"
    run.pin_site(driver, 1e-5)
    assert driver.STATION == "360681210141" and driver.TOP_ELEV == 33.72
    assert (driver.LAT, driver.LON) == (28.286, 117.177)
    assert len(run.ensure_forcing_cache(str(workdir))) == 48
    assert not (workdir / "calib").exists()  # shipped cache stays read-only
    assert driver_path.read_bytes() == original
    assert ki_verification.content_digest(ki) == before


def test_modflow_explicit_paths_are_authoritative_and_missing_overrides_fail(tmp_path, monkeypatch):
    run, _ki, cfg, _before = projected(tmp_path, monkeypatch, "MODFLOW6")
    fake_installed_mf6(cfg)
    explicit_driver = tmp_path / "chosen_driver.py"
    explicit_driver.write_text("SOURCE = 'explicit'\n", encoding="utf-8")
    explicit_db = tmp_path / "yearbook.db"
    explicit_db.write_bytes(b"lookup-only")
    explicit_binary = tmp_path / "chosen-mf6"
    explicit_binary.write_bytes(b"lookup-only")
    for name, value in (("MODFLOW6_FORWARD_DRIVER", explicit_driver),
                        ("MODFLOW6_YEARBOOK_DB", explicit_db),
                        ("MF6_EXECUTABLE", explicit_binary)):
        monkeypatch.setenv(name, str(value))
    assert run.load_forward_driver(str(tmp_path / "run")).SOURCE == "explicit"
    assert run.resolve_obs_db() == str(explicit_db)
    assert run.resolve_mf6() == str(explicit_binary)
    for name, resolver in (("MODFLOW6_FORWARD_DRIVER", lambda: run.load_forward_driver(str(tmp_path / "run"))),
                           ("MODFLOW6_YEARBOOK_DB", run.resolve_obs_db), ("MF6_EXECUTABLE", run.resolve_mf6)):
        monkeypatch.setenv(name, str(tmp_path / "missing"))
        with pytest.raises(RuntimeError, match=name):
            resolver()
        monkeypatch.delenv(name)


def test_modflow_existing_server_inputs_remain_preferred(tmp_path, monkeypatch):
    run, _ki, _cfg, _before = projected(tmp_path, monkeypatch, "MODFLOW6")
    driver = tmp_path / "server.py"
    driver.write_text("SOURCE = 'server'\n", encoding="utf-8")
    db = tmp_path / "yearbook.db"
    db.write_bytes(b"lookup-only")
    binary = tmp_path / "mf6"
    binary.write_bytes(b"lookup-only")
    monkeypatch.setattr(run, "RUNNER_PY", str(driver))
    monkeypatch.setattr(run, "YB_DB_DEFAULT", str(db))
    monkeypatch.setattr(run, "MF6", str(binary))
    assert run.load_forward_driver(str(tmp_path / "run")).SOURCE == "server"
    assert run.resolve_obs_db() == str(db)
    assert run.resolve_mf6() == str(binary)


def test_modflow_multiple_installed_versions_require_explicit_choice(tmp_path, monkeypatch):
    run, _ki, cfg, _before = projected(tmp_path, monkeypatch, "MODFLOW6")
    first = fake_installed_mf6(cfg)
    second = first.parents[2] / "mf6.6.3_test" / "bin" / first.name
    second.parent.mkdir(parents=True)
    second.write_bytes(b"another lookup-only executable")
    with pytest.raises(RuntimeError, match="Multiple managed"):
        run.resolve_mf6()
    monkeypatch.setenv("MF6_EXECUTABLE", str(second))
    assert run.resolve_mf6() == str(second)
