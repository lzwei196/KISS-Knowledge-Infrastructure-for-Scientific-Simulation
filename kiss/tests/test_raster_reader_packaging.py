"""Build wiring and native raster checks; source tests do not prove a frozen build."""
from __future__ import annotations

import ast
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import textwrap
import tomllib

from packaging.requirements import Requirement
import pytest


SOURCE = Path(__file__).resolve().parents[1]
SPECS = ("GeoForgeDesktopWindows.spec", "GeoForgeDesktop.spec", "KISS.spec")
# Synthetic, uncompressed 1x1 uint8 GeoTIFF: EPSG:4326, bounds [0,0,1,1], value 7.
# Keep independent golden bytes so fixture creation cannot conceal a missing reader.
GEOTIFF = base64.b64decode(
    "SUkqAAgAAAAQAAABAwABAAAAAQAAAAEBAwABAAAAAQAAAAIBAwABAAAACAAAAAMBAwABAAAAAQAA"
    "AAYBAwABAAAAAQAAABEBBAABAAAAbgEAABUBAwABAAAAAQAAABYBAwABAAAAAQAAABcBBAABAAAA"
    "AQAAABwBAwABAAAAAQAAAFMBAwABAAAAAQAAAA6DDAADAAAAzgAAAIKEDAAGAAAA5gAAAK+HAwAg"
    "AAAAFgEAALCHDAACAAAAVgEAALGHAgAIAAAAZgEAAAAAAAAAAAAAAADwPwAAAAAAAPA/AAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAPA/AAAAAAAAAAABAAEAAAAH"
    "AAAEAAABAAIAAQQAAAEAAQAACAAAAQDmEAEIsYcHAAAABggAAAEAjiMJCLCHAQABAAsIsIcBAAAA"
    "iG10lh2kckAAAABAplRYQVdHUyA4NHwABw=="
)


def _raster_analysis_inputs(spec: Path):
    """Trace collector outputs to Analysis without executing KI staging or PyInstaller."""
    tree = ast.parse(spec.read_text(encoding="utf-8"), filename=str(spec))
    assignments = {
        target.id: statement.value
        for statement in tree.body if isinstance(statement, ast.Assign)
        for target in statement.targets if isinstance(target, ast.Name)
    }
    collectors = [
        statement for statement in tree.body
        if isinstance(statement, ast.Assign) and isinstance(statement.value, ast.Call)
        and isinstance(statement.value.func, ast.Name) and statement.value.func.id == "collect_all"
        and statement.value.args and isinstance(statement.value.args[0], ast.Constant)
        and statement.value.args[0].value == "rasterio"
    ]
    assert len(collectors) == 1, "Collect rasterio's data, native libraries and imports once"
    target = collectors[0].targets[0]
    assert isinstance(target, (ast.Tuple, ast.List)) and len(target.elts) == 3
    sentinels = [("raster-fixture-data", "rasterio"),
                 ("raster-fixture-library", "rasterio"), "rasterio.fixture_native_extension"]
    bindings = {node.id: [sentinel] for node, sentinel in zip(target.elts, sentinels)}

    def resolve(node, seen=frozenset()):
        if isinstance(node, ast.Name):
            if node.id in bindings:
                return bindings[node.id]
            if node.id in assignments and node.id not in seen:
                return resolve(assignments[node.id], seen | {node.id})
            return []
        if isinstance(node, ast.List):
            result = []
            for value in node.elts:
                if isinstance(value, ast.Starred):
                    result.extend(resolve(value.value, seen))
                else:
                    result.append(resolve(value, seen))
            return result
        if isinstance(node, ast.Tuple):
            return tuple(resolve(value, seen) for value in node.elts)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return resolve(node.left, seen) + resolve(node.right, seen)
        if isinstance(node, ast.Constant):
            return node.value
        return []  # Unrelated paths, collectors and generators contribute no raster sentinel.

    analysis = next(node for node in ast.walk(tree) if isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name) and node.func.id == "Analysis")
    arguments = {keyword.arg: keyword.value for keyword in analysis.keywords}
    for field, sentinel in zip(("datas", "binaries", "hiddenimports"), sentinels):
        assert sentinel in resolve(arguments[field]), f"rasterio collection is lost from Analysis.{field}"
    excluded = ast.literal_eval(arguments["excludes"])
    assert not any(name == "rasterio" or name.startswith("rasterio.") for name in excluded)


@pytest.mark.parametrize("spec_name", SPECS)
def test_every_desktop_layout_receives_all_raster_collection_outputs(spec_name):
    _raster_analysis_inputs(SOURCE / spec_name)


def test_source_install_requires_the_supported_raster_reader():
    project = tomllib.loads((SOURCE / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    readers = [Requirement(value) for value in project["dependencies"]
               if Requirement(value).name.lower() == "rasterio"]
    assert len(readers) == 1
    assert "1.4.3" in readers[0].specifier and "2.0.0" not in readers[0].specifier


CHILD = textwrap.dedent(r'''
    import hashlib, importlib.util, json, sys
    from pathlib import Path
    def deny_network(event, args):
        if event in {"socket.connect", "socket.getaddrinfo", "socket.bind"}:
            raise AssertionError("Raster inspection must remain offline")
    sys.addaudithook(deny_network)
    sys.dont_write_bytecode = True
    contract, raster, mode = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
    before = hashlib.sha256(raster.read_bytes()).hexdigest()
    spec = importlib.util.spec_from_file_location("isolated_data_contract", contract)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if mode == "missing_reader":
        class BlockRaster:
            def find_spec(self, fullname, path=None, target=None):
                if fullname == "rasterio" or fullname.startswith("rasterio."):
                    raise ModuleNotFoundError("Synthetic missing reader")
        sys.meta_path.insert(0, BlockRaster())
    bounds = [2, 2, 3, 3] if mode == "wrong_bounds" else [0, 0, 1, 1]
    result = {}
    try:
        result["inspection"] = module.inspect_native_files(
            raster.parent, {"dataset_id": "synthetic-raster", "bbox": [0, 0, 1, 1]},
            [{"name": raster.name, "bounds": bounds, "crs": "EPSG:4326"}])
    except ValueError as error:
        result["error"] = str(error)
    if mode == "valid":
        import rasterio
        with rasterio.open(raster) as dataset:
            result["pixels"] = dataset.read(1).tolist()
            result["crs"] = str(dataset.crs)
            result["bounds"] = list(dataset.bounds)
    result["input_unchanged"] = before == hashlib.sha256(raster.read_bytes()).hexdigest()
    print(json.dumps(result))
''')


def _inspect_in_child(tmp_path, mode, payload=GEOTIFF):
    root = tmp_path / "raster inspection 中文"
    root.mkdir()
    raster = root / "one cell.tif"
    raster.write_bytes(payload)
    runner = root / "inspect.py"
    runner.write_text(CHILD, encoding="utf-8")
    env = dict(os.environ)
    for key in ("PYTHONPATH", "GDAL_DATA", "PROJ_DATA", "PROJ_LIB"):
        env.pop(key, None)
    process = subprocess.run(
        [sys.executable, "-I", "-B", str(runner),
         str(SOURCE / "kiss_cli/data_contract.py"), str(raster), mode],
        cwd=root, env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=30)
    assert process.returncode == 0, process.stderr
    result = json.loads(process.stdout)
    assert result["input_unchanged"]
    return result


def test_isolated_real_geotiff_reader_preserves_values_and_reports_native_geometry(tmp_path):
    assert hashlib.sha256(GEOTIFF).hexdigest() == "2d9b9e9846ae59ee80f144984e541e5633542a1a215791dee4701b1036b879c1"
    result = _inspect_in_child(tmp_path, "valid")
    assert result["pixels"] == [[7]]
    assert result["crs"] == "EPSG:4326" and result["bounds"] == [0, 0, 1, 1]
    checked = result["inspection"]
    assert checked["status"] == "passed" and checked["pending"] == []
    assert checked["files"] == [{"name": "one cell.tif", "shape": [1, 1, 1],
                                 "bounds": [0, 0, 1, 1], "crs": "EPSG:4326"}]
    assert "scientific/KI input validation is still pending" in checked["note"]


@pytest.mark.parametrize(("mode", "payload", "message"), [
    ("wrong_bounds", GEOTIFF, "Actual raster bounds contradict the manifest"),
    ("invalid_header", b"not a raster", "Downloaded TIFF has an invalid file header"),
    ("truncated", GEOTIFF[:8], "Downloaded raster cannot be read"),
])
def test_isolated_raster_inspection_rejects_bad_or_mismatched_input(tmp_path, mode, payload, message):
    result = _inspect_in_child(tmp_path, mode, payload)
    assert message in result["error"] and "inspection" not in result


def test_missing_raster_reader_stays_pending_without_inventing_validation(tmp_path):
    result = _inspect_in_child(tmp_path, "missing_reader")
    assert result["inspection"]["status"] == "pending"
    assert result["inspection"]["pending"] == ["raster_reader_unavailable"]
    assert result["inspection"]["files"] == []
