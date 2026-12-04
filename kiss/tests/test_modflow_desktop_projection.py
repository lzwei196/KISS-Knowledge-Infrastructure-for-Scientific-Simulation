"""Untouched server C through Desktop projection, independent of bundled KI edits."""
import ast
from copy import deepcopy
from datetime import date
import hashlib
import importlib.util
import json
import ntpath
import os
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest

from kiss_cli import ki_adaptations as adapt, ki_fresh_paths as fresh, ki_guard, port
from kiss_cli import ki_modflow_paths as modflow
from .test_ki_path_contracts import prepare

FIXTURES = Path(__file__).parent / "fixtures/modflow_server_c"


def source_case(tmp_path, *, newline=None, case_inputs=True):
    source, _, cfg, old_target = prepare(tmp_path, portable=True)
    for path in source.iterdir():
        path.unlink()
    target = cfg.root / "models/MODFLOW6/ki"
    target.parent.mkdir(parents=True)
    (source / "tools").mkdir()
    for filename, destination in (("preflight_check.py", modflow.PREFLIGHT),
                                  ("calib_run.py", modflow.RUNNER)):
        raw = (FIXTURES / filename).read_bytes()
        if newline:
            raw = raw.replace(b"\r\n", b"\n").replace(b"\n", newline)
        (source / destination).write_bytes(raw)
    if case_inputs:
        case = source / modflow.CASE
        case.mkdir(parents=True)
        (case / "run_and_score.py").write_bytes((FIXTURES / "run_and_score.py").read_bytes())
        (case / "yearbook.db").write_bytes(b"fixture only, never scored")
        (case / "cmfd_monthly_360681210141.json").write_text('{}')
    (source / "calibration.yaml").write_text('case_id: fixture-contract\n')
    (source / "notes.txt").write_text('KISSPATH_OUTPUTS/result.csv\n')
    return source, cfg, target


def full_source_case(tmp_path):
    """Real case/data plus pinned original scripts; never local path workarounds."""
    source, cfg, target = source_case(tmp_path)
    published = Path(__file__).resolve().parents[2] / 'models/MODFLOW6'
    shutil.copytree(published, source, dirs_exist_ok=True)
    for filename, destination in (("preflight_check.py", modflow.PREFLIGHT),
                                  ("calib_run.py", modflow.RUNNER),
                                  ("run_and_score.py", modflow.CASE + '/run_and_score.py')):
        (source / destination).write_bytes((FIXTURES / filename).read_bytes())
    return source, cfg, target


def load(path, name, monkeypatch):
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    monkeypatch.syspath_prepend(str(path.parent))
    monkeypatch.delitem(sys.modules, "_geoforge_modflow_paths", raising=False)
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def runtime_helper():
    module = SimpleNamespace()
    namespace = {}
    exec(compile(modflow.RUNTIME_SOURCE, '<Desktop runtime helper>', 'exec'), namespace)
    return SimpleNamespace(**namespace)


def test_c_fixtures_are_exact_upstream_bytes():
    provenance = json.loads((FIXTURES / 'provenance.json').read_text())
    assert provenance['commit'] == '3455a2a2fa4ffc5b66f7329201564c21fa65fd79'
    for name, row in provenance['files'].items():
        assert hashlib.sha256((FIXTURES / name).read_bytes()).hexdigest() == row['sha256']


@pytest.mark.parametrize('newline', [b'\n', b'\r\n'])
def test_projection_changes_only_runtime_path_scope_preserves_cases(tmp_path, newline):
    source, cfg, target = source_case(tmp_path, newline=newline)
    before = fresh.tree_files(source)
    ordinary = tmp_path / 'ordinary'
    port.materialise(source, ordinary, cfg, ki_target=target, model='MODFLOW6')
    original = fresh.tree_files(ordinary)
    report, proof = adapt.project_runtime(source, target, cfg, model='MODFLOW6', target_root=target)
    assert not report.unresolved and not report.corrupted
    after = fresh.tree_files(target)
    assert {p for p, value in after.items() if value != original.get(p)} == {
        modflow.PREFLIGHT, modflow.RUNNER, modflow.HELPER}
    assert fresh.tree_files(source) == before
    assert all(after[p] == original[p] for p in after if p.startswith('test_cases/'))
    assert proof['policy_sha256'] == modflow.source_digest()
    assert proof['runtime_bound'] is False
    assert all(proof[k] is False for k in ('native_execution', 'model_execution', 'scientific_validation', 'preflight_passed'))
    modflow.require_fresh_current(proof)
    # Original scientific bodies/parameter defaults are exact AST matches.
    a = ast.parse((ordinary / modflow.RUNNER).read_text(encoding='utf-8'))
    b = ast.parse((target / modflow.RUNNER).read_text(encoding='utf-8'))
    untouched = ['load_obs', 'read_params', 'check_run_health', 'score_months', 'verify_recharge', 'ensure_forcing_cache']
    for name in untouched:
        assert ast.dump(next(n for n in a.body if getattr(n, 'name', None) == name)) == ast.dump(next(n for n in b.body if getattr(n, 'name', None) == name))


def test_unrelated_upstream_scientific_edit_is_preserved(tmp_path):
    source, cfg, target = source_case(tmp_path)
    runner = source / modflow.RUNNER
    raw = runner.read_bytes()
    marker = b'    "frac": 0.50, "lag": 0.30'
    assert raw.count(marker) == 1
    runner.write_bytes(raw.replace(marker, b'    "frac": 0.55, "lag": 0.30'))
    adapt.project_runtime(source, target, cfg, model='MODFLOW6', target_root=target)
    assert b'"frac": 0.55, "lag": 0.30' in (target / modflow.RUNNER).read_bytes()


@pytest.mark.parametrize('damage', ['binary', 'guard', 'cache', 'driver_call', 'collision'])
def test_changed_path_contract_fails_before_any_destination(tmp_path, damage):
    source, cfg, target = source_case(tmp_path)
    if damage == 'collision':
        (source / modflow.HELPER).write_text('upstream collision')
    else:
        path = source / (modflow.PREFLIGHT if damage == 'binary' else modflow.RUNNER)
        replacements = {
            'binary': (b'mf6.6.1_linux/bin/mf6', b'new-layout/mf6'),
            'guard': (b'os.path.commonpath([resolved, os.path.realpath(KI)])', b'os.path.commonprefix([resolved, os.path.realpath(KI)])'),
            'cache': (b'KI_CMFD_CACHE = os.path.join(KI, "calib", CMFD_CACHE_NAME)', b'KI_CMFD_CACHE = os.path.join(KI, "other", CMFD_CACHE_NAME)'),
            'driver_call': (b'_load_module(RUNNER_PY, "mf6_real_case_runner")', b'_load_module(RUNNER_PY, "other_driver")')}
        old, new = replacements[damage]
        assert old in path.read_bytes()
        path.write_bytes(path.read_bytes().replace(old, new))
    with pytest.raises(adapt.AdaptationError, match='Unsupported MODFLOW6 fresh path contract'):
        adapt.project_runtime(source, target, cfg, model='MODFLOW6', target_root=target)
    assert not target.exists()


@pytest.mark.parametrize('damage', ['source', 'candidate', 'helper', 'python', 'proof', 'policy', 'extra'])
def test_proof_rejects_drift(tmp_path, monkeypatch, damage):
    source, cfg, target = source_case(tmp_path)
    _, proof = adapt.project_runtime(source, target, cfg, model='MODFLOW6', target_root=target)
    if damage == 'source':
        (source / 'notes.txt').write_text('changed')
    elif damage == 'candidate':
        (target / modflow.CASE / 'yearbook.db').write_bytes(b'changed')
    elif damage == 'helper':
        (cfg.roles['ki_tools_common'] / 'ki_tools_common/__init__.py').write_text('changed')
    elif damage == 'python':
        Path(cfg.python).write_bytes(b'changed')
    elif damage == 'proof':
        proof['preflight_passed'] = True
    elif damage == 'policy':
        monkeypatch.setattr(modflow, 'source_digest', lambda: '0' * 64)
    else:
        (target / 'unexpected.txt').write_text('outside overlay scope')
    with pytest.raises((ValueError, OSError)):
        modflow.require_fresh_current(proof)


def test_enrolled_projection_binds_policy_and_retained_source(tmp_path, monkeypatch):
    monkeypatch.setenv('GEOFORGE_KI_ADAPTATION_HOME', str(tmp_path / 'authority'))
    monkeypatch.setenv('GEOFORGE_FLOW_KEYS', str(tmp_path / 'keys'))
    source, cfg, target = source_case(tmp_path)
    adapt.materialise(source, target, cfg, model='MODFLOW6', target_root=target)
    proof = adapt.projection(target, cfg)
    assert proof['context']['path_normalizer'] == modflow.source_digest()
    assert proof['path_projection']['source_root'] == proof['portable_root']
    assert ki_guard.is_managed(target)
    (source / 'notes.txt').write_text('disposable source changed')
    assert adapt.projection(target, cfg) == proof
    monkeypatch.setattr(modflow, 'source_digest', lambda: '0' * 64)
    with pytest.raises(ValueError):
        adapt.projection(target, cfg)


def test_configured_python_and_native_banner_keep_generic_data_required(tmp_path, monkeypatch):
    source, cfg, target = source_case(tmp_path)
    adapt.project_runtime(source, target, cfg, model='MODFLOW6', target_root=target)
    module = load(target / modflow.PREFLIGHT, 'projected_preflight', monkeypatch)
    assert module.HYDROCRAFT_PYTHON == Path(cfg.python)
    monkeypatch.setattr(module.subprocess, 'run', lambda *a, **k: SimpleNamespace(returncode=0, stdout='mf6.exe: 6.6.3 09/29/2025', stderr=''))
    native = tmp_path / 'mf6.exe'
    native.write_bytes(b'fixture, never executed')
    assert module.check_binary_starts(native)
    module.CHECKS.clear()
    module.check_required_data()
    missing = [c for c in module.CHECKS if c['critical'] and c['status'] == 'fail']
    assert len(missing) == 5


def test_runtime_copy_reads_its_contract_and_packaged_inputs(tmp_path, monkeypatch):
    source, cfg, target = source_case(tmp_path)
    adapt.project_runtime(source, target, cfg, model='MODFLOW6', target_root=target)
    runtime = tmp_path / 'candidate-runtime'
    shutil.copytree(target, runtime)
    (runtime / 'calibration.yaml').write_text('case_id: distinct-runtime-contract\n')
    module = load(runtime / modflow.RUNNER, 'projected_calibration', monkeypatch)
    assert Path(module.KI) == runtime
    assert Path(module.CONTRACT_YAML) == runtime / 'calibration.yaml'
    assert module.load_contract()['case_id'] == 'distinct-runtime-contract'
    assert Path(module.resolve_obs_db()) == runtime / modflow.CASE / 'yearbook.db'
    assert Path(module.KI_CMFD_CACHE) == runtime / modflow.CASE / 'cmfd_monthly_360681210141.json'


def test_binary_selection_preserves_explicit_and_server_fallback(tmp_path, monkeypatch):
    helper = runtime_helper()
    monkeypatch.delenv('MF6_EXECUTABLE', raising=False)
    root = tmp_path / 'install'
    name = 'mf6.exe' if os.name == 'nt' else 'mf6'
    selected = root / 'mf6.6.3_win64/bin' / name
    selected.parent.mkdir(parents=True)
    selected.write_bytes(b'managed')
    fallback = tmp_path / name
    fallback.write_bytes(b'server')
    assert Path(helper.binary(root, fallback)) == selected
    monkeypatch.setenv('MF6_EXECUTABLE', str(fallback))
    assert Path(helper.binary(root, selected)) == fallback
    monkeypatch.setenv('MF6_EXECUTABLE', str(tmp_path / 'missing'))
    with pytest.raises(RuntimeError, match='MF6_EXECUTABLE'):
        helper.binary(root, fallback)
    monkeypatch.delenv('MF6_EXECUTABLE')
    selected.unlink()
    assert Path(helper.binary(root, fallback)) == fallback
    selected.write_bytes(b'managed')
    sibling = root / 'mf6.other/bin' / name
    sibling.parent.mkdir(parents=True)
    sibling.write_bytes(b'ambiguous')
    with pytest.raises(RuntimeError, match='Multiple managed'):
        helper.binary(root, fallback)


def test_database_explicit_then_server_then_packaged(tmp_path, monkeypatch):
    helper = runtime_helper()
    monkeypatch.delenv('MODFLOW6_YEARBOOK_DB', raising=False)
    case = tmp_path / modflow.CASE / 'yearbook.db'
    case.parent.mkdir(parents=True)
    case.write_bytes(b'packaged')
    server = tmp_path / 'server.db'
    assert Path(helper.observation(tmp_path, [str(server)])) == case
    server.write_bytes(b'server')
    assert Path(helper.observation(tmp_path, [str(server)])) == server
    monkeypatch.setenv('MODFLOW6_YEARBOOK_DB', str(tmp_path / 'missing.db'))
    with pytest.raises(RuntimeError, match='MODFLOW6_YEARBOOK_DB'):
        helper.observation(tmp_path, [str(server)])


def test_cross_drive_and_nested_symlink_containment(tmp_path, monkeypatch):
    helper = runtime_helper()
    # Exercise real Windows path comparison even when CI runs on another OS.
    with monkeypatch.context() as patch:
        patch.setattr(helper.external.__globals__['os'], 'path', ntpath)
        assert helper.external('C:\\runs\\candidate', 'D:\\project\\ki') == 'C:\\runs\\candidate'
        with pytest.raises(ValueError, match='inside KI'):
            helper.external('D:\\PROJECT\\KI\\cache', 'D:\\project\\ki')
    ki = tmp_path / 'ki'
    ki.mkdir()
    alias = tmp_path / 'alias'
    try:
        alias.symlink_to(ki, target_is_directory=True)
    except OSError:
        pytest.skip('Directory symlink privilege unavailable')
    with pytest.raises(ValueError, match='inside KI'):
        helper.external(alias / 'nested/cache.json', ki)


def test_packaged_driver_is_bound_in_memory_without_changing_case(tmp_path, monkeypatch):
    source, cfg, target = source_case(tmp_path)
    adapt.project_runtime(source, target, cfg, model='MODFLOW6', target_root=target)
    before = fresh.tree_files(target)
    helper = runtime_helper()
    monkeypatch.delenv('MODFLOW6_FORWARD_DRIVER', raising=False)
    workdir = tmp_path / 'run'
    workdir.mkdir()
    module = helper.load_driver(str(tmp_path / 'missing-server.py'), str(target), str(workdir),
        str(cfg.roles['ki_tools_common']), 'configured-forcing', 'configured-db', 'configured-mf6')
    assert module.KI == str(target)
    assert module.MF6 == 'configured-mf6'
    assert module.OUTDIR == str(workdir / 'forward_driver')
    # Site stays original until the upstream pin_site call; Desktop never substitutes it.
    assert module.STATION == '210181210262'
    assert fresh.tree_files(target) == before
    monkeypatch.setenv('MODFLOW6_FORWARD_DRIVER', str(tmp_path / 'missing.py'))
    with pytest.raises(RuntimeError, match='MODFLOW6_FORWARD_DRIVER'):
        helper.load_driver('unused', str(target), str(workdir), '', '', '', '')


def historical_case(tmp_path, monkeypatch):
    source, cfg, target = source_case(tmp_path, case_inputs=False)
    fixture = FIXTURES.parent / 'modflow_server_a/calib_run.py'
    (source / modflow.RUNNER).write_bytes(fixture.read_bytes())
    before = fresh.tree_files(source)
    _, proof = adapt.project_runtime(source, target, cfg, model='MODFLOW6', target_root=target)
    module = load(target / modflow.RUNNER, 'historical_modflow_calibration', monkeypatch)
    assert fresh.tree_files(source) == before
    assert not (target / 'test_cases').exists()
    return source, cfg, target, module, proof


def monthly_fixture():
    return {f'{y}-{m}': float(y - 2017 + m) for y in range(2018, 2022) for m in range(1, 13)}


def test_historical_fixture_is_exact_upstream_bytes():
    folder = FIXTURES.parent / 'modflow_server_a'
    provenance = json.loads((folder / 'provenance.json').read_text())
    assert provenance['commit'] == 'bb7a73f75dbd6f5bc603cad1dba43833b2728620'
    assert hashlib.sha256((folder / 'calib_run.py').read_bytes()).hexdigest() == provenance['sha256']


def test_historical_cache_builds_only_in_workdir_with_original_monthly_calculation(tmp_path, monkeypatch):
    import ki_tools_common.load_forcing as forcing
    source, cfg, target, module, proof = historical_case(tmp_path, monkeypatch)
    before = fresh.tree_files(target)
    calls = []
    def daily(*args, **kwargs):
        calls.append((args, kwargs))
        dates, values = [], []
        for y in range(2018, 2022):
            for m in range(1, 13):
                dates.extend([date(y, m, 1), date(y, m, 2), date(y, m, 3)])
                values.extend([1.25, 2.75, float('nan')])
        return {'dates': dates, 'precip_mm': values}
    monkeypatch.setattr(forcing, 'load_daily_forcing', daily)
    workdir = tmp_path / 'candidate'
    actual = module.ensure_forcing_cache(str(workdir))
    assert len(actual) == 48 and set(actual.values()) == {4.0}
    assert calls == [(('cmfd', module.LAT, module.LON, 2018, 2021), {'forcing_dir': module.CMFD_DIR})]
    cache = workdir / 'calib/cmfd_monthly_360681210141.json'
    assert cache.is_file() and not list(cache.parent.glob('*.tmp.*'))
    assert fresh.tree_files(target) == before and not (target / 'calib').exists()
    # Cache reuse preserves the same monthly series and makes no forcing call.
    assert module.ensure_forcing_cache(str(workdir)) == actual and len(calls) == 1
    modflow.require_fresh_current(proof)
    # The aggregation loop itself remains an exact upstream AST.
    a = ast.parse((source / modflow.RUNNER).read_text(encoding='utf-8'))
    b = ast.parse((target / modflow.RUNNER).read_text(encoding='utf-8'))
    get_loop = lambda tree: next(n for fn in tree.body if getattr(fn, 'name', '') == 'ensure_forcing_cache'
                                 for n in ast.walk(fn) if isinstance(n, ast.For))
    assert ast.dump(get_loop(a)) == ast.dump(get_loop(b))


@pytest.mark.parametrize('incomplete', [False, True])
def test_historical_upstream_cache_is_read_only_and_missing_month_gate_preserved(tmp_path, monkeypatch, incomplete):
    import ki_tools_common.load_forcing as forcing
    _source, _cfg, target, module, _proof = historical_case(tmp_path, monkeypatch)
    values = monthly_fixture()
    if incomplete:
        del values['2021-12']
    original = Path(module.CMFD_CACHE)
    original.parent.mkdir()
    original.write_text(json.dumps(values))
    before = fresh.tree_files(target)
    monkeypatch.setattr(forcing, 'load_daily_forcing', lambda *a, **k: pytest.fail('cached values must be read unchanged'))
    workdir = tmp_path / 'cached-candidate'
    if incomplete:
        with pytest.raises(RuntimeError, match='missing months'):
            module.ensure_forcing_cache(str(workdir))
    else:
        assert len(module.ensure_forcing_cache(str(workdir))) == 48
    assert not workdir.exists() and fresh.tree_files(target) == before


def test_historical_guard_rejects_nested_ki_destinations_before_existing_metrics_removed(tmp_path, monkeypatch):
    _source, _cfg, target, module, _proof = historical_case(tmp_path, monkeypatch)
    workdir = tmp_path / 'run-candidate'
    workdir.mkdir()
    cache_alias = workdir / 'calib'
    try:
        cache_alias.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip('Directory symlink privilege unavailable')
    metrics = tmp_path / 'metrics.json'
    metrics.write_bytes(b'previous metrics preserved on invalid destinations')
    before = fresh.tree_files(target)
    with pytest.raises(ValueError, match='inside KI'):
        module.main(SimpleNamespace(workdir=str(workdir), out=str(metrics)))
    assert metrics.read_bytes() == b'previous metrics preserved on invalid destinations'
    assert fresh.tree_files(target) == before
    # The script entry validates before _discard, as direct main does above.
    tree = ast.parse((target / modflow.RUNNER).read_text(encoding='utf-8'))
    entry = next(n for n in tree.body if isinstance(n, ast.If) and ast.unparse(n.test) == "__name__ == '__main__'")
    calls = [ast.unparse(n.value.func) for n in entry.body if isinstance(n, ast.Expr) and isinstance(n.value, ast.Call)]
    assert calls.index('validate_destinations') < calls.index('_discard')


def test_historical_project_has_no_case_and_cannot_silently_claim_inputs(tmp_path, monkeypatch):
    _source, _cfg, target, module, proof = historical_case(tmp_path, monkeypatch)
    monkeypatch.delenv('MODFLOW6_YEARBOOK_DB', raising=False)
    monkeypatch.delenv('MODFLOW6_FORWARD_DRIVER', raising=False)
    with pytest.raises(RuntimeError, match='yearbook obs DB not found'):
        module.resolve_obs_db()
    with pytest.raises(RuntimeError, match='forward driver not found'):
        module._desktop_paths.load_driver(module.RUNNER_PY, module.KI, str(tmp_path / 'run'), '', '', '', '')
    assert proof['native_execution'] is False and proof['preflight_passed'] is False
    assert not (target / 'test_cases').exists()


@pytest.mark.parametrize('change', ['cache_path', 'write_mode', 'signature'])
def test_historical_unknown_path_construct_fails_without_destination(tmp_path, change):
    source, cfg, target = source_case(tmp_path, case_inputs=False)
    raw = (FIXTURES.parent / 'modflow_server_a/calib_run.py').read_bytes()
    replacements = {'cache_path': (b'os.path.join(KI, "calib", f"cmfd_monthly_{STATION}.json")', b'os.path.join(KI, "different", f"cmfd_monthly_{STATION}.json")'),
                    'write_mode': (b'open(tmp, "w")', b'open(tmp, "a")'),
                    'signature': (b'def ensure_forcing_cache():', b'def ensure_forcing_cache(extra):')}
    old, new = replacements[change]
    assert old in raw
    (source / modflow.RUNNER).write_bytes(raw.replace(old, new))
    with pytest.raises(adapt.AdaptationError, match='Unsupported MODFLOW6 fresh path contract'):
        adapt.project_runtime(source, target, cfg, model='MODFLOW6', target_root=target)
    assert not target.exists()


def test_historical_runner_prevents_import_bytecode_in_ki(tmp_path, monkeypatch):
    _source, _cfg, target, _module, _proof = historical_case(tmp_path, monkeypatch)
    before = fresh.tree_files(target)
    code = ('import sys; sys.dont_write_bytecode=True; import ki_tools_common.metrics; '
            'import runpy; sys.dont_write_bytecode=False; '
            'runpy.run_path(sys.argv[1], run_name="import_only")')
    env = os.environ.copy()
    env.pop('PYTHONDONTWRITEBYTECODE', None)
    env.pop('PYTHONPYCACHEPREFIX', None)
    result = subprocess.run([sys.executable, '-c', code, str(target / modflow.RUNNER)],
                            capture_output=True, text=True, env=env, timeout=30)
    assert result.returncode == 0, result.stderr
    assert fresh.tree_files(target) == before


@pytest.mark.parametrize('damage', [
    'missing_main_guard', 'late_main_guard', 'missing_entry_guard',
    'late_entry_guard', 'changed_destinations', 'early_entry_write',
])
def test_modern_destination_contract_fails_before_projection(tmp_path, damage):
    source, cfg, target = source_case(tmp_path)
    runner = source / modflow.RUNNER
    raw = runner.read_bytes()
    replacements = {
        'missing_main_guard': (b'    validate_destinations(args)\n', b''),
        'late_main_guard': (
            b'    validate_destinations(args)\n    workdir = os.path.abspath(args.workdir)\n    os.makedirs(workdir, exist_ok=True)',
            b'    workdir = os.path.abspath(args.workdir)\n    os.makedirs(workdir, exist_ok=True)\n    validate_destinations(args)'),
        'missing_entry_guard': (b'    validate_destinations(_args)\n', b''),
        'late_entry_guard': (
            b'    validate_destinations(_args)\n',
            b'    _discard(_args.out)\n    validate_destinations(_args)\n'),
        'changed_destinations': (b'    require_external(_out_tmp(args.out))\n', b'    pass\n'),
        'early_entry_write': (
            b'    _args = ap.parse_args()\n',
            b'    open("unvalidated-output", "w").close()\n    _args = ap.parse_args()\n'),
    }
    old, new = replacements[damage]
    assert raw.count(old) == 1
    runner.write_bytes(raw.replace(old, new))
    before = fresh.tree_files(source)
    with pytest.raises(adapt.AdaptationError, match='Unsupported MODFLOW6 fresh path contract'):
        adapt.project_runtime(source, target, cfg, model='MODFLOW6', target_root=target)
    assert not target.exists()
    assert fresh.tree_files(source) == before
