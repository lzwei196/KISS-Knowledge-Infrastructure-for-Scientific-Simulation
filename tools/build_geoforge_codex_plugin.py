"""Build an installation-local Codex marketplace for an explicit GeoForge runtime.

The maintained host manifest and shared skill are templates. Generated MCP
settings contain this installation's interpreter/project paths, never
credentials. This builder does not install, probe or start the runtime or
change host settings.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys


TEMPLATE_ROOT = Path(__file__).resolve().parents[1] / "integrations"


class PackageError(ValueError):
    """A fixed diagnostic for an invalid or unsafe package destination."""


def _absolute(value, message):
    try:
        path = Path(value)
    except (TypeError, ValueError):
        raise PackageError(message) from None
    if not path.is_absolute():
        raise PackageError(message)
    return path


def _json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")


def build_package(runtime_python, project, output) -> Path:
    """Write a new marketplace only after every input/template is validated.

    Keep the interpreter's launcher spelling: resolving a virtual environment's
    Python symlink could select the base environment instead. The selected
    project and the existing output parent are canonicalized.
    """
    runtime = _absolute(runtime_python, "The runtime interpreter must be an existing absolute file.")
    selected = _absolute(project, "The project must be an existing absolute directory.")
    destination = _absolute(output, "The output must be a new absolute directory with an existing parent.")
    try:
        if not runtime.is_file():
            raise PackageError("The runtime interpreter must be an existing absolute file.")
        if not selected.is_dir():
            raise PackageError("The project must be an existing absolute directory.")
        selected = selected.resolve(strict=True)
        # lstat also rejects a dangling link; exists() alone would miss it.
        try:
            destination.lstat()
        except FileNotFoundError:
            pass
        else:
            raise PackageError("The output already exists; select a new directory.")
        parent = destination.parent.resolve(strict=True)
        if not parent.is_dir():
            raise PackageError("The output parent must be an existing directory.")
        destination = parent / destination.name
        if (destination.is_relative_to(selected)
                or destination.is_relative_to(runtime.parent.resolve(strict=True))):
            raise PackageError("The output must remain outside the project and runtime executable directory.")

        manifest_bytes = (TEMPLATE_ROOT / "codex" / "plugin.json").read_bytes()
        manifest = json.loads(manifest_bytes.decode("utf-8"))
        if not isinstance(manifest, dict) or manifest.get("name") != "geoforge":
            raise PackageError("The GeoForge plugin manifest template is invalid.")
        skill_bytes = (TEMPLATE_ROOT / "skills" / "geoforge" / "SKILL.md").read_bytes()
        skill = skill_bytes.decode("utf-8").replace("\r\n", "\n")
        if not skill.startswith("---\n") or "\n---\n" not in skill[4:]:
            raise PackageError("The GeoForge skill template lacks its required frontmatter.")

        marketplace = {
            "name": "geoforge-local", "interface": {"displayName": "GeoForge Local"},
            "plugins": [{
                "name": "geoforge", "source": {"source": "local", "path": "./plugins/geoforge"},
                "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
                "category": "Productivity",
            }],
        }
        mcp = {
            "mcpServers": {"geoforge": {
                "type": "stdio", "command": str(runtime),
                "args": ["-m", "kiss_cli.mcp_server", "--project", str(selected)],
                # Codex filters the child environment. Preserve the OS facts
                # used by platform.machine() and the existing runtime binding.
                "env_vars": ["PROCESSOR_ARCHITECTURE", "PROCESSOR_ARCHITEW6432", "PROCESSOR_IDENTIFIER"],
            }},
        }
        payloads = {
            Path(".agents/plugins/marketplace.json"): _json_bytes(marketplace),
            Path("plugins/geoforge/.codex-plugin/plugin.json"): manifest_bytes,
            Path("plugins/geoforge/mcp.json"): _json_bytes(mcp),
            Path("plugins/geoforge/skills/geoforge/SKILL.md"): skill_bytes,
        }
    except PackageError:
        raise
    except (OSError, ValueError, UnicodeError):
        raise PackageError("Package inputs or templates could not be read; no output was created.") from None

    # Exclusive creation prevents replacement even if another actor creates the
    # destination after validation. Never remove/rewrite an existing output.
    try:
        destination.mkdir()
    except FileExistsError:
        raise PackageError("The output already exists; select a new directory.") from None
    for relative, payload in payloads.items():
        path = destination / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(payload)
    return destination


class _Parser(argparse.ArgumentParser):
    def error(self, _message):
        raise PackageError("Supply --runtime-python, --project and --output as absolute paths.")


def main(argv=None) -> int:
    parser = _Parser(description="Build a local GeoForge Codex plugin package without installing it.")
    parser.add_argument("--runtime-python", required=True, help="Existing GeoForge runtime interpreter.")
    parser.add_argument("--project", required=True, help="Existing project directory.")
    parser.add_argument("--output", required=True, help="New marketplace directory; parent must exist.")
    try:
        args = parser.parse_args(argv)
        destination = build_package(args.runtime_python, args.project, args.output)
    except PackageError as error:
        print(f"geoforge-plugin: {error}", file=sys.stderr)
        return 2
    except OSError:
        print("geoforge-plugin: Package writing failed; inspect the new output directory before retrying.", file=sys.stderr)
        return 1
    print(f"Created GeoForge local marketplace: {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
