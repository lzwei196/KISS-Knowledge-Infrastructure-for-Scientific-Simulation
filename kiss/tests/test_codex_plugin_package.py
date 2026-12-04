"""A local Codex package binds explicit paths without installing or starting work."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import subprocess

import pytest


SOURCE = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location("geoforge_package_builder", SOURCE / "tools/build_geoforge_codex_plugin.py")
builder = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(builder)


def _bytes(root):
    return {p.relative_to(root).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in root.rglob("*") if p.is_file()}


@pytest.fixture
def package_inputs(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime" / "python.exe"
    runtime.parent.mkdir()
    runtime.write_text("Fixture interpreter must never execute", encoding="utf-8")
    project = tmp_path / "地理 project $(not-a-command)"
    project.mkdir()
    (project / "existing.txt").write_text("preserve project", encoding="utf-8")
    launch = tmp_path / "unrelated cwd"
    launch.mkdir()
    monkeypatch.chdir(launch)

    def forbidden(*_args, **_kwargs):
        pytest.fail("Package construction must not probe/install/start the runtime")

    monkeypatch.setattr(subprocess, "run", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    return runtime, project, tmp_path / "新 package", launch


def test_package_contains_exact_stdio_binding_shared_skill_and_local_marketplace(package_inputs):
    runtime, project, output, launch = package_inputs
    before_runtime, before_project = _bytes(runtime.parent), _bytes(project)
    result = builder.build_package(runtime, project, output)
    assert result == output
    plugin = result / "plugins/geoforge"
    mcp = json.loads((plugin / "mcp.json").read_text(encoding="utf-8"))
    assert mcp == {
        "mcpServers": {"geoforge": {
            "type": "stdio", "command": str(runtime),
            "args": ["-m", "kiss_cli.mcp_server", "--project", str(project.resolve())],
            "env_vars": ["PROCESSOR_ARCHITECTURE", "PROCESSOR_ARCHITEW6432", "PROCESSOR_IDENTIFIER"],
        }},
    }
    server = mcp["mcpServers"]["geoforge"]
    assert "env" not in server
    assert not any("KEY" in name or "TOKEN" in name or "SECRET" in name for name in server["env_vars"])
    manifest_path = plugin / ".codex-plugin/plugin.json"
    assert manifest_path.read_bytes() == (SOURCE / "integrations/codex/plugin.json").read_bytes()
    assert not (plugin / "plugin.json").exists()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["mcpServers"] == "./mcp.json"
    assert (plugin / manifest["mcpServers"]).is_file()
    assert manifest["skills"] == "./skills/"
    assert (plugin / manifest["skills"] / "geoforge/SKILL.md").is_file()
    assert (plugin / "skills/geoforge/SKILL.md").read_bytes() == (SOURCE / "integrations/skills/geoforge/SKILL.md").read_bytes()
    marketplace = json.loads((result / ".agents/plugins/marketplace.json").read_text(encoding="utf-8"))
    assert marketplace["name"] == "geoforge-local"
    assert marketplace["plugins"] == [{
        "name": "geoforge", "source": {"source": "local", "path": "./plugins/geoforge"},
        "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"}, "category": "Productivity",
    }]
    assert len(_bytes(result)) == 4
    assert _bytes(runtime.parent) == before_runtime and _bytes(project) == before_project
    assert not list(launch.iterdir())


@pytest.mark.parametrize("which", ["runtime", "project", "output"])
def test_relative_paths_are_rejected_before_writing(package_inputs, which):
    runtime, project, output, launch = package_inputs
    args = {"runtime": runtime, "project": project, "output": output}
    args[which] = Path("relative")
    before = _bytes(project)
    with pytest.raises(builder.PackageError):
        builder.build_package(args["runtime"], args["project"], args["output"])
    assert not output.exists() and not list(launch.iterdir()) and _bytes(project) == before


@pytest.mark.parametrize("which", ["runtime", "project", "output_parent"])
def test_missing_input_or_output_parent_leaves_no_package(package_inputs, which):
    runtime, project, output, _ = package_inputs
    if which == "runtime":
        runtime = runtime.with_name("missing-python.exe")
    elif which == "project":
        project = project.parent / "missing-project"
    else:
        output = output.parent / "missing-parent" / "package"
    with pytest.raises(builder.PackageError):
        builder.build_package(runtime, project, output)
    assert not output.exists()
    if which == "output_parent":
        assert not output.parent.exists()


@pytest.mark.parametrize("kind", ["directory", "file"])
def test_existing_output_is_never_overwritten(package_inputs, kind):
    runtime, project, output, _ = package_inputs
    if kind == "directory":
        output.mkdir()
        (output / "keep.txt").write_text("keep existing output", encoding="utf-8")
        before = _bytes(output)
    else:
        output.write_text("keep existing file", encoding="utf-8")
        before = output.read_bytes()
    with pytest.raises(builder.PackageError, match="already exists"):
        builder.build_package(runtime, project, output)
    assert (_bytes(output) if kind == "directory" else output.read_bytes()) == before


@pytest.mark.parametrize("inside", ["project", "runtime"])
def test_destination_cannot_modify_selected_project_or_runtime(package_inputs, inside):
    runtime, project, _, _ = package_inputs
    parent = project if inside == "project" else runtime.parent
    before = _bytes(parent)
    with pytest.raises(builder.PackageError, match="outside"):
        builder.build_package(runtime, project, parent / "generated")
    assert _bytes(parent) == before and not (parent / "generated").exists()


@pytest.mark.parametrize("broken", ["manifest", "skill"])
def test_templates_are_read_and_validated_before_output_creation(package_inputs, tmp_path, monkeypatch, broken):
    runtime, project, output, _ = package_inputs
    templates = tmp_path / "templates"
    (templates / "codex").mkdir(parents=True)
    (templates / "codex/plugin.json").write_text(
        "not valid JSON" if broken == "manifest" else '{"name":"geoforge"}', encoding="utf-8")
    if broken == "manifest":
        (templates / "skills/geoforge").mkdir(parents=True)
        (templates / "skills/geoforge/SKILL.md").write_text("---\nname: geoforge\n---\n", encoding="utf-8")
    monkeypatch.setattr(builder, "TEMPLATE_ROOT", templates)
    with pytest.raises(builder.PackageError):
        builder.build_package(runtime, project, output)
    assert not output.exists()


def test_cli_builds_once_then_refuses_overwrite(package_inputs, capsys):
    runtime, project, output, _ = package_inputs
    arguments = ["--runtime-python", str(runtime), "--project", str(project), "--output", str(output)]
    assert builder.main(arguments) == 0
    assert "Created GeoForge local marketplace" in capsys.readouterr().out
    before = _bytes(output)
    assert builder.main(arguments) == 2
    captured = capsys.readouterr()
    assert not captured.out and "already exists" in captured.err
    assert _bytes(output) == before
