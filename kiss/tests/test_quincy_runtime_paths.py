"""QUINCY consumes shipped CO2 without requiring the server's directory tree."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from kiss_cli import ki_tree, paths, port


SOURCE = Path(__file__).resolve().parents[2] / "models" / "QUINCY"


@pytest.fixture
def projected(tmp_path):
    cfg = paths.KissConfig.default(tmp_path / "shared setup")
    cfg.python = sys.executable
    target = tmp_path / "project with spaces" / "models" / "QUINCY" / "ki"
    report = port.materialise(SOURCE, target, cfg, ki_target=target, model="QUINCY")
    assert not report.corrupted
    return target, cfg


def child(root, code, overrides=None):
    env = paths.without_ki_bytecode(os.environ, root.parent / "cache")
    env.pop("QUINCY_CO2_DIR", None)
    env.update(overrides or {})
    result = subprocess.run([sys.executable, "-c", code, str(root)], env=env,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads(result.stdout.strip().splitlines()[-1])


READ_CO2 = """
import json, runpy, sys
from pathlib import Path
root = Path(sys.argv[1])
tool = runpy.run_path(str(root / 'tools/build_quincy_climate.py'))
table = tool['annual_co2']()
print(json.dumps({'directory': str(tool['CO2_DIR']), 'first': min(table),
                  'last': max(table), 'co2_2000': table.get(2000)}))
"""


def test_projected_climate_reads_real_packaged_record_without_writes(projected):
    root, _ = projected
    before = ki_tree.digest(root)
    actual = child(root, READ_CO2)
    assert Path(actual["directory"]) == root / "test_cases/co2_record/inputs/co2"
    assert actual["first"] == 1901 and actual["last"] >= 2014
    assert 360 < actual["co2_2000"] < 380
    assert ki_tree.digest(root) == before


def test_explicit_co2_directory_is_authoritative(projected, tmp_path):
    root, _ = projected
    record = tmp_path / "user record"
    record.mkdir()
    (record / "co2_1901_2014.txt").write_text("2000 369.1\n")
    (record / "co2_annmean_mlo.txt").write_text("2001 371.2\n")
    actual = child(root, READ_CO2, {"QUINCY_CO2_DIR": str(record)})
    assert Path(actual["directory"]) == record
    assert actual["first"] == 2000 and actual["last"] == 2001
    missing = child(root, """
import json, runpy, sys
from pathlib import Path
tool = runpy.run_path(str(Path(sys.argv[1]) / 'tools/build_quincy_climate.py'))
try:
    tool['annual_co2']()
except FileNotFoundError:
    print(json.dumps({'missing': str(tool['CO2_DIR'])}))
else:
    raise AssertionError('silently fell back from explicit missing record')
""", {"QUINCY_CO2_DIR": str(record / "missing")})
    assert Path(missing["missing"]) == record / "missing"


def test_server_registry_is_optional_only_when_absent(projected, tmp_path):
    root, _ = projected
    actual = child(root, """
import json, runpy, sqlite3, sys
from pathlib import Path
root = Path(sys.argv[1])
module = runpy.run_path(str(root / 'preflight_check.py'))
check = module['check_binary_registry']
state = check.__globals__
state['DB'] = root.parent / 'server registry #1.db'
binary = root.parent / 'engine.bin'
check(binary)
with sqlite3.connect(state['DB']) as con:
    con.execute('CREATE TABLE models (id TEXT, binary_path TEXT)')
    con.execute('INSERT INTO models VALUES (?, ?)', ('QUINCY', str(binary)))
check(binary)
check(root.parent / 'other.bin')
print(json.dumps(state['CHECKS']))
""")
    assert [(c["critical"], c["status"]) for c in actual] == [
        (False, "fail"), (True, "pass"), (True, "fail")]
