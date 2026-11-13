"""Calibration runs the reviewed runtime adapter without changing the live KI."""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from kiss_cli import calibration, ki_tree, paths, port


def contract(runner):
    return {
        "parameters": [{"name": "p", "range": [0.1, 1], "default": 0.5}],
        "runner": runner,
    }


@pytest.mark.parametrize("absolute_script", [False, True])
def test_own_ki_paths_project_to_the_reviewed_runtime(tmp_path, monkeypatch, absolute_script):
    source = tmp_path / "Demo"
    (source / "tools").mkdir(parents=True)
    own = "KISSPATH_KI_ROOT/Demo/knowledge_infrastructure"
    script = own + "/tools/calib_run.py" if absolute_script else "tools/calib_run.py"
    runner = {"kind": "subprocess", "command": [sys.executable, script, "{metrics_json}"], "cwd": own}
    document = "# Preserve the published contract's comments.\n" + yaml.safe_dump(contract(runner))
    (source / "calibration.yaml").write_text(document, encoding="utf-8")
    (source / "tools/calib_run.py").write_text("# shipped adapter\n", encoding="utf-8")
    cfg = paths.KissConfig.default(tmp_path / "project")
    live = tmp_path / "live KI"
    staging = tmp_path / "projection"
    before = ki_tree.digest(source)
    projection = port.materialise(source, staging, cfg, ki_target=live, model="Demo")
    assert not projection.corrupted and not projection.unresolved
    text = (staging / "calibration.yaml").read_text(encoding="utf-8")
    assert text.startswith("# Preserve the published contract's comments.\n")
    spec = yaml.safe_load(text)["runner"]
    assert spec["cwd"] == "{ki_path}"
    assert spec["command"][1] == ("{ki_path}/tools/calib_run.py" if absolute_script else script)
    assert ki_tree.digest(source) == before
    staging.rename(live)

    project = tmp_path / "project"
    calibration._adapter(project, SimpleNamespace(name="Demo", root=live))
    adapter = project / "calibration/kis/Demo/tools/calib_run.py"
    report = "import json, sys\njson.dump({'ran': %r}, open(sys.argv[1], 'w'))\n"
    adapter.write_text(report % "reviewed", encoding="utf-8")
    (live / "tools/calib_run.py").write_text(report % "live", encoding="utf-8")
    _, snapshot = calibration.prepare_invocation(project, "Demo", {"obs_shape_by_var": {"Q": "point"}})
    runtime = calibration._runtime_ki(project, "Demo", live, snapshot, run_id="fixture")
    monkeypatch.syspath_prepend(str(calibration.framework_root()))
    from calibration_kit.runner import make_run_model
    work = tmp_path / "work"
    work.mkdir()
    assert make_run_model(spec, str(runtime), str(work))() == {"ran": "reviewed"}


@pytest.mark.parametrize("runner", [
    {"kind": "subprocess", "command": ["python", "C:/elsewhere/tools/calib_run.py"], "cwd": "C:/own/ki"},
    {"kind": "subprocess", "command": ["python", "C:/own/ki/tools/other.py"], "cwd": "C:/own/ki"},
    {"kind": "subprocess", "command": ["python", "C:/own/ki/../ki/tools/calib_run.py"], "cwd": "C:/own/ki"},
    {"kind": "subprocess", "command": ["python", "-c", "C:/own/ki/tools/calib_run.py"], "cwd": "C:/own/ki"},
    {"kind": "subprocess", "command": ["other.exe", "C:/own/ki/tools/calib_run.py"], "cwd": "C:/own/ki"},
    {"kind": "subprocess", "command": ["python", "tools/calib_run.py"], "cwd": "C:/own/ki-extra"},
    {"kind": "subprocess", "command": ["python", "tools/calib_run.py"], "cwd": "{workdir}"},
    {"kind": "python", "command": ["python", "C:/own/ki/tools/calib_run.py"], "cwd": "C:/own/ki"},
])
def test_unrelated_invocations_are_neither_projected_nor_approved(tmp_path, runner):
    text = yaml.safe_dump(contract(runner))
    assert calibration.project_runner_paths(text, "C:/own/ki") == (text, 0)
    snapshot = calibration.AdapterSnapshot(tmp_path / "calibration.yaml", tmp_path / "calib_run.py",
                                           text.encode(), b"# reviewed\n")
    with pytest.raises(ValueError, match="requires a subprocess runner"):
        calibration._resolved_invocation(snapshot, {"obs_shape_by_var": {"Q": "point"}})


def test_shared_yaml_alias_is_not_rewritten_as_a_side_effect():
    text = """note: &path C:/own/ki
runner:
  kind: subprocess
  command: [python, tools/calib_run.py]
  cwd: *path
"""
    assert calibration.project_runner_paths(text, "C:/own/ki") == (text, 0)


@pytest.mark.parametrize("deep", [False, True])
def test_calibration_children_keep_live_ki_bytecode_in_external_cache(tmp_path, monkeypatch, deep):
    live = tmp_path / "ki"
    helper = live / "tools/helper.py"
    if deep:
        helper = live / "tools" / ("analysis_" * 6) / ("validate_" * 6) / "helper.py"
    helper.parent.mkdir(parents=True)
    helper.write_text("VALUE = 42\n", encoding="utf-8")
    project = tmp_path / "project"
    adapter = project / "calibration/kis/Demo"
    (adapter / "tools").mkdir(parents=True)
    (adapter / "calibration.yaml").write_text(yaml.safe_dump(contract({
        "kind": "subprocess", "command": ["python", "{ki_path}/tools/calib_run.py"]})), encoding="utf-8")
    (adapter / "tools/calib_run.py").write_text("# reviewed adapter\n", encoding="utf-8")
    before = ki_tree.digest(live)
    # Start with unsafe inherited settings; the calibration launch owns these.
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "")
    monkeypatch.setenv("PYTHONPYCACHEPREFIX", str(live / "unsafe-cache"))
    cache_home = tmp_path / "scratch"
    monkeypatch.setattr(calibration, "tempfile", SimpleNamespace(gettempdir=lambda: str(cache_home)))
    monkeypatch.setattr(calibration, "framework_status", lambda: {"ready": True})
    evaluate = f"""import importlib.util, json, os, py_compile
spec = importlib.util.spec_from_file_location('live_helper', {str(helper)!r})
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
compiled = py_compile.compile({str(helper)!r}, doraise=True)
print(json.dumps({{'value': module.VALUE, 'compiled': compiled,
                  'cache_prefix': os.environ['PYTHONPYCACHEPREFIX']}}))
"""
    worker = f"""import json, subprocess, sys
from pathlib import Path
request = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
child = subprocess.run([sys.executable, '-c', {evaluate!r}], check=True, capture_output=True, text=True)
report = dict(json.loads(child.stdout), status='completed', promotable=False)
(Path(request['run_dir']) / 'engine-report.json').write_text(json.dumps(report), encoding='utf-8')
"""
    monkeypatch.setattr(calibration, "worker_command", lambda request: [sys.executable, "-c", worker, str(request)])
    result = calibration.run_project(project=project, ki_name="Demo", ki_path=live,
                                     obs_shape_by_var={"Q": "point"})
    report = result["report"]
    assert report["status"] == "completed", result
    assert report["value"] == 42
    assert report["cache_prefix"] == paths.without_ki_bytecode({}, cache_home / "geoforge-pycache")["PYTHONPYCACHEPREFIX"]
    assert Path(report["compiled"]).is_file()
    assert ki_tree.digest(live) == before
    assert not list(live.rglob("__pycache__"))
    assert not (live / "unsafe-cache").exists()
