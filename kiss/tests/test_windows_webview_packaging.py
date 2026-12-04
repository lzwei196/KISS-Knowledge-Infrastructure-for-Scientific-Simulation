"""Windows native-host build wiring; an actual frozen window is checked separately."""
from __future__ import annotations

import ast
from pathlib import Path
import shlex
from types import SimpleNamespace
import tomllib

from packaging.requirements import Requirement
import pytest
import yaml

from .test_raster_release_workflow import _commands


ROOT = Path(__file__).resolve().parents[2]
SPEC = ROOT / "kiss/GeoForgeDesktopWindows.spec"
HOST_IMPORTS = {"webview", "webview.platforms.winforms", "webview.platforms.edgechromium",
                "clr", "pythonnet", "clr_loader"}
OTHER_BACKENDS = {"webview.platforms.qt", "webview.platforms.gtk", "webview.platforms.cocoa",
                  "webview.platforms.cef", "webview.platforms.mshtml", "webview.platforms.android",
                  "PySide2", "PySide6", "PyQt5", "PyQt6", "qtpy", "gi", "cefpython3"}
PINNED = {"pywebview": "6.2.1", "pythonnet": "3.1.0", "clr_loader": "0.3.1"}
PAYLOAD = {"webview/js/api.js", "webview/lib/Microsoft.Web.WebView2.Core.dll",
           "webview/lib/Microsoft.Web.WebView2.WinForms.dll",
           "webview/lib/runtimes/win-x64/native/WebView2Loader.dll",
           "pythonnet/runtime/Python.Runtime.dll", "clr_loader/ffi/dlls/amd64/ClrLoader.dll"}


def _workflow_build():
    workflow = yaml.safe_load((ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8"))
    job = workflow["jobs"]["build-windows"]
    build = next(step for step in job["steps"] if step.get("name") == "Build")
    return job, list(_commands(build["run"]))


def test_windows_extra_and_release_install_the_same_supported_host_versions():
    project = tomllib.loads((ROOT / "kiss/pyproject.toml").read_text(encoding="utf-8"))["project"]
    extra = {r.name: r for r in map(Requirement, project["optional-dependencies"]["desktop-windows"])}
    job, commands = _workflow_build()
    installed = next(shlex.split(c) for c in commands if c.startswith("python -m pip install "))
    for name, version in PINNED.items():
        requirement = extra[name]
        assert str(requirement.specifier) == "==" + version
        assert requirement.marker.evaluate({"sys_platform": "win32"})
        assert not requirement.marker.evaluate({"sys_platform": "darwin"})
        assert not requirement.marker.evaluate({"sys_platform": "linux"})
        assert name + "==" + version in installed
        assert name not in installed, "An unpinned duplicate must not replace the selected host"
    setup = next(step for step in job["steps"] if step.get("uses", "").startswith("actions/setup-python@"))
    assert str(setup["with"]["python-version"]) in {"3.11", "3.12"}


def test_windows_spec_reaches_official_host_hooks_without_other_gui_backends():
    tree = ast.parse(SPEC.read_text(encoding="utf-8"))
    assignments = {target.id: node.value for node in tree.body if isinstance(node, ast.Assign)
                   for target in node.targets if isinstance(target, ast.Name)}
    analysis = assignments["a"]
    keywords = {item.arg: item.value for item in analysis.keywords}

    def strings(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return {node.value}
        if isinstance(node, ast.Name):
            return strings(assignments[node.id]) if node.id in assignments else set()
        if isinstance(node, ast.Starred):
            return strings(node.value)
        if isinstance(node, (ast.List, ast.Tuple)):
            return set().union(*(strings(item) for item in node.elts))
        return set()

    assert HOST_IMPORTS <= strings(keywords["hiddenimports"])
    excluded = strings(keywords["excludes"])
    assert not HOST_IMPORTS & excluded
    assert OTHER_BACKENDS <= excluded


@pytest.mark.parametrize("version,accepted", [((3, 10), False), ((3, 11), True),
                                              ((3, 12), True), ((3, 13), False)])
def test_windows_spec_refuses_unsupported_python_before_building(version, accepted):
    tree = ast.parse(SPEC.read_text(encoding="utf-8"))
    guards = [node for node in tree.body if isinstance(node, ast.If)
              and "version_info" in ast.unparse(node.test)]
    assert len(guards) == 1
    code = compile(ast.Module(body=guards, type_ignores=[]), str(SPEC), "exec")
    scope = {"sys": SimpleNamespace(version_info=version)}
    if accepted:
        exec(code, scope)
    else:
        with pytest.raises(RuntimeError, match="3.11 or 3.12"):
            exec(code, scope)


def test_windows_raw_builds_reach_hooks_and_check_native_host_payload():
    _, commands = _workflow_build()
    builds = [shlex.split(c) for c in commands if c.startswith("pyinstaller ")]
    assert len(builds) == 2, "Standalone CLI and Desktop both retain no-argument launch support"
    for argv in builds:
        hidden = {argv[i + 1] for i, option in enumerate(argv) if option == "--hidden-import"}
        excluded = {argv[i + 1] for i, option in enumerate(argv) if option == "--exclude-module"}
        assert HOST_IMPORTS <= hidden
        assert not HOST_IMPORTS & excluded
        assert OTHER_BACKENDS <= excluded
    checked_files = {shlex.split(c)[2] for c in commands if c.startswith("test -f ")}
    assert {"dist/GeoForge Desktop/_internal/" + name for name in PAYLOAD} <= checked_files
