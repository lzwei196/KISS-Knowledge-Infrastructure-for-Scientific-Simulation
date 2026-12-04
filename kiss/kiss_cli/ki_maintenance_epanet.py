"""Exact, local EPANET Windows path repair; never a readiness receipt.

The published preflight and runner are recognized in full before replacing only
their path declarations. Existing literature, cases, checks and numeric rules
remain byte-for-byte protected by the maintenance source and KDT package gate.
"""
from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path
import sys
import tomllib
from types import SimpleNamespace

import yaml

from . import doctor, helper_identity, ki_maintenance as core, ki_path_contracts as paths_contract
from . import ki_verification, port, published_kdt, software_verification

POLICY = "epanet-windows-runtime-path-maintenance-v1"
RECIPE = "epanet_runtime_paths"
SCOPE = "ki_maintenance_epanet_runtime_candidate"
PREFLIGHT = "preflight_check.py"
RUNNER = "tools/run_epanet.py"
MANIFEST = "knowledge_infrastructure.yaml"
CASE = "test_cases/tutorial/inputs/tutorial.inp"
CASE_SHA256 = "cb9e95ac7e23047c692a3218f019ccc0f824260e74a9b6e3593c8761628c0798"
AST_PINS = {
    PREFLIGHT: "2e901688674718cbff36908dc76d732a307ff01c6a8a9c24a5d3614965b46d0b",
    RUNNER: "751a450ee19f0fc369de8c2e3e8c23f6f078806adcb03d8c9f1877d9a94e4ec6",
}
_LITERALS = (
    "KISSPATH_PYTHON_ENV/bin/python",
    "KISSPATH_PYTHON_ENV/lib/python3.12/site-packages",
    "Create or repair KISSPATH_PYTHON_ENV; KI Python imports must use this interpreter.",
    " into KISSPATH_PYTHON_ENV.",
    "KISSPATH_KI_ROOT/EPANET/source/repo/SRC_engines/build/src/run/runepanet",
    "KISSPATH_KI_ROOT/EPANET/source/repo/SRC_engines/build_fresh/src/run/runepanet",
    "KISSPATH_BINARIES/EPANET/64bit/runepanet.exe",
    "KISSPATH_BINARIES/runepanet.exe",
    "KISSPATH_BINARIES/EPANET/64bit/epanet2.dll",
    "KISSPATH_BINARIES/libepanet2.dll",
)


def policy_digest():
    from . import ki_maintenance_gate
    return core._hash({"policy": POLICY, "core": core.policy_digest(),
        "implementation": published_kdt._module_identity(sys.modules[__name__]),
        "gate": published_kdt._module_identity(ki_maintenance_gate),
        "path_helpers": published_kdt._module_identity(paths_contract),
        "port": published_kdt._module_identity(port),
        "helpers": published_kdt._module_identity(helper_identity)})


def config_identity(cfg):
    result = paths_contract.config_identity(cfg)
    if any(key not in cfg.roles or not Path(cfg.roles[key]).is_absolute()
           for key in ("binaries", "python_env")):
        raise ValueError("EPANET repair requires explicit binary and Python roles")
    if any("KISSPATH_" in str(value) for value in (cfg.root, cfg.python, *cfg.roles.values())):
        raise ValueError("EPANET runtime bindings contain unresolved roles")
    return result


def _target(cfg, target_root):
    config_identity(cfg)
    if target_root is None or not Path(target_root).is_absolute():
        raise ValueError("EPANET repair requires an explicit absolute active KI")
    target, root = Path(target_root).absolute(), Path(cfg.root).absolute()
    if target not in (root / "ki", root / "models" / "EPANET" / "ki") or target.resolve() != target:
        raise ValueError("EPANET repair must bind this setup/project's own KI")
    return target


def _literal(value):
    return json.dumps(str(value).replace("\\", "/"), ensure_ascii=False)


def _recognized(raw, relative, cfg):
    text = raw.decode("utf-8")
    if "\r" in text.replace("\r\n", "") or ("\r\n" in text and "\n" in text.replace("\r\n", "")):
        raise ValueError("EPANET repair refuses mixed newlines")
    tree, canonical = ast.parse(text), ast.parse(text)
    if any(isinstance(node, ast.Constant) and isinstance(node.value, str)
           and "KISSPATH_" in node.value for node in ast.walk(tree)):
        raise ValueError("EPANET maintenance requires the retained materialized KI")
    literals = {port.unsubstitute(value, cfg)[0]: value for value in _LITERALS}
    for node in ast.walk(canonical):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in literals:
            node.value = literals[node.value]
    if paths_contract._hash(paths_contract._ast_value(canonical)) != AST_PINS[relative]:
        raise ValueError("Unrecognized EPANET implementation; path repair cannot change checks")
    return tree


def _replace_rhs(raw, tree, replacements):
    offsets, count = [], 0
    for line in raw.splitlines(keepends=True):
        offsets.append(count)
        count += len(line)
    assignments = paths_contract._assignments(tree)
    if not set(replacements) <= set(assignments):
        raise ValueError("Missing recognized EPANET path declarations")
    spans = []
    for name, replacement in replacements.items():
        node = assignments[name].value
        spans.append((offsets[node.lineno - 1] + node.col_offset,
                      offsets[node.end_lineno - 1] + node.end_col_offset, replacement.encode("utf-8")))
    for start, end, replacement in sorted(spans, reverse=True):
        raw = raw[:start] + replacement + raw[end:]
    return raw


def _manifest(raw, cfg, binary):
    text = raw.decode("utf-8")
    for token in yaml.scan(text):
        if isinstance(token, (yaml.tokens.AnchorToken, yaml.tokens.AliasToken, yaml.tokens.TagToken)):
            raise ValueError("EPANET manifest cannot contain aliases or tags")
    package = paths_contract._mapping(paths_contract._mapping(yaml.compose(text, Loader=yaml.SafeLoader)).get("package"))
    for key, wanted in (("name", "EPANET"), ("language", "c")):
        if not isinstance(package.get(key), yaml.ScalarNode) or package[key].value != wanted:
            raise ValueError("EPANET manifest identity changed")
    declared = paths_contract._mapping(package.get("binary"))
    if (set(declared) != {"path", "type"} or not isinstance(declared["type"], yaml.ScalarNode)
            or declared["type"].value != "work_dir"):
        raise ValueError("EPANET binary declaration changed")
    path = declared["path"]
    expected = port.unsubstitute("KISSPATH_INTERNAL_NOT_SHIPPED/auto_dissect/_work/EPANET/source/repo/SRC_engines/build/src/run/runepanet", cfg)[0]
    if not isinstance(path, yaml.ScalarNode) or path.tag != "tag:yaml.org,2002:str" or path.value != expected:
        raise ValueError("EPANET manifest path differs from its saved binding")
    return (text[:path.start_mark.index] + _literal(binary) + text[path.end_mark.index:]).encode("utf-8")


def _engine_paths(cfg):
    """The EPANET engine and its library: a hand-placed pair at the binaries root, or the files the
    Windows lock extracts from the official release (EPANET/64bit/runepanet.exe beside epanet2.dll)."""
    root = Path(cfg.roles["binaries"])
    for folder, library_name in ((root, "libepanet2.dll"), (root / "EPANET" / "64bit", "epanet2.dll"), (root / "EPANET", "epanet2.dll")):
        if (folder / "runepanet.exe").is_file():
            return folder / "runepanet.exe", folder / library_name
    return root / "runepanet.exe", root / "libepanet2.dll"


def _projection(base, name, runtime_config, target_root):
    if name != "EPANET":
        raise ValueError("This exact path recipe applies only to EPANET")
    cfg, base = runtime_config, Path(base)
    _target(cfg, target_root)
    binary, library = _engine_paths(cfg)
    case = paths_contract._ordinary(base / CASE)
    # The pin is the official tutorial's content; a Windows checkout may hold it with CRLF line ends.
    if hashlib.sha256(case.replace(bytes([13, 10]), bytes([10]))).hexdigest() != CASE_SHA256:
        raise ValueError("EPANET official tutorial bytes changed")
    preflight, runner = (paths_contract._ordinary(base / name) for name in (PREFLIGHT, RUNNER))
    p_tree, r_tree = _recognized(preflight, PREFLIGHT, cfg), _recognized(runner, RUNNER, cfg)
    return {
        PREFLIGHT: _replace_rhs(preflight, p_tree, {
            "MODEL_DIR": "Path(" + _literal(cfg.root) + ")",
            "BINARY_CANDIDATES": "[Path(" + _literal(binary) + ")]",
            "LIBEPANET_CANDIDATES": "[Path(" + _literal(library) + ")]",
            "TUTORIAL_INP": 'KI_DIR / "' + CASE + '"',
        }),
        RUNNER: _replace_rhs(runner, r_tree, {"SERVER_DEFAULT_BINARIES": "[" + _literal(binary) + "]"}),
        MANIFEST: _manifest(paths_contract._ordinary(base / MANIFEST), cfg, binary),
    }


def expected_changes(base, name, runtime_config=None, *, target_root=None):
    try:
        return _projection(base, name, runtime_config, target_root)
    except (OSError, ValueError, TypeError, AttributeError, SyntaxError, yaml.YAMLError):
        return {}


def apply_recipe(candidate, *, source, recipe, name, runtime_config=None, target_root=None, **unused):
    source, candidate = Path(source).absolute(), Path(candidate).absolute()
    if source == candidate or source in candidate.parents or candidate in source.parents:
        raise ValueError("EPANET maintenance requires a separate draft")
    if recipe != RECIPE:
        raise ValueError("Unsupported EPANET maintenance recipe")
    changes = _projection(source, name, runtime_config, target_root)
    if core._inventory(source) != core._inventory(candidate):
        raise ValueError("EPANET draft differs from its exact source before repair")
    for relative, raw in changes.items():
        (candidate / relative).write_bytes(raw)
    return {"recipe": RECIPE, "changed_files": list(changes),
            "outputs": {path: hashlib.sha256(raw).hexdigest() for path, raw in changes.items()}}


def _changes(base, candidate, name, cfg, target):
    expected = _projection(base, name, cfg, target)
    before, after = core._inventory(base), core._inventory(candidate)
    changed = {path for path in before if before[path] != after.get(path)}
    if set(before) != set(after) or changed != set(expected):
        raise ValueError("Edit exceeds the exact EPANET path maintenance contract")
    for relative, raw in expected.items():
        if paths_contract._ordinary(candidate / relative) != raw:
            raise ValueError("Candidate differs from the exact EPANET path projection")
    return [{"path": p, "before_sha256": before[p]["sha256"], "after_sha256": after[p]["sha256"]}
            for p in sorted(expected)]


def _saved_config(cfg, target):
    # Parsing must never repair or write a user's config while checking evidence.
    from .paths import KissConfig
    path = target.parent / "kiss.toml"
    document = tomllib.loads(paths_contract._ordinary(path).decode("utf-8"))
    saved = KissConfig.default(Path(document.get("kiss", {}).get("root", path.parent)))
    for role, value in document.get("paths", {}).items():
        saved.roles[role] = Path(value).expanduser()
    saved.python = document.get("kiss", {}).get("python", saved.python)
    saved.relocation = document.get("kiss", {}).get("relocation", saved.relocation)
    if config_identity(saved) != config_identity(cfg):
        raise ValueError("EPANET configuration differs from the exact saved runtime")
    return paths_contract._file_identity(path)


def _runtime(cfg, target):
    target = _target(cfg, target)
    helper = Path(cfg.roles["ki_tools_common"])
    binding, files, legacy = helper_identity.checked_marker(helper)
    if legacy:
        raise ValueError("EPANET repair requires current source-bound shared helpers")
    paths_contract._helper_config(binding, cfg)
    manifest = target.parent / "kiss.yaml"
    selection = Path(cfg.root) / ".geoforge" / "ki-library-selection.json"
    return {
        "config": paths_contract._config_values(cfg), "config_sha256": config_identity(cfg),
        "saved_config": _saved_config(cfg, target), "target_ki": str(target),
        "runtime_identity": software_verification.runtime_identity(cfg),
        "selected_python": paths_contract._file_identity(Path(cfg.python)),
        "binary": paths_contract._file_identity(_engine_paths(cfg)[0]),
        "library": paths_contract._file_identity(_engine_paths(cfg)[1]),
        "helper_root": str(helper), "helper_binding": binding, "helper_files": files,
        "helper_marker": paths_contract._file_identity(helper / helper_identity.MARKER),
        "installation_manifest": paths_contract._file_identity(manifest) if manifest.exists() else None,
        "library_selection": paths_contract._file_identity(selection) if selection.exists() else None,
    }


def projection_config(report):
    try:
        value = report["runtime"]["config"]
        if not isinstance(value, dict) or set(value) != {"root", "python", "roles", "relocation"}:
            raise ValueError("Incomplete EPANET configuration evidence")
        cfg = SimpleNamespace(root=Path(value["root"]), python=value["python"],
            roles={k: Path(v) for k, v in value["roles"].items()}, relocation=value["relocation"])
        if config_identity(cfg) != report["runtime"]["config_sha256"]:
            raise ValueError("EPANET configuration identity changed")
        return cfg
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError("Malformed EPANET runtime evidence") from error


def validate_behavior(base, candidate, cfg, *, target_root):
    """Static exact-path/unchanged-check proof; no candidate or model execution."""
    base, candidate = Path(base).absolute(), Path(candidate).absolute()
    target = _target(cfg, target_root)
    changes = _changes(base, candidate, "EPANET", cfg, target)
    runtime = _runtime(cfg, target)
    source_digest, candidate_digest = ki_verification.content_digest(base), ki_verification.content_digest(candidate)
    if ki_verification.content_digest(target) not in (source_digest, candidate_digest):
        raise ValueError("Active EPANET KI differs from the reviewed source/candidate")
    return {"ok": True, "scope": "epanet_static_path_binding", "policy": POLICY,
        "policy_digest": policy_digest(), "source_root": str(base), "source_digest": source_digest,
        "candidate_digest": candidate_digest, "changes": changes, "runtime": runtime,
        "model_execution": False, "native_execution": False,
        "scientific_validation": False, "preflight_passed": False}


def require_runtime_current(report):
    try:
        if (not isinstance(report, dict) or report.get("ok") is not True
                or report.get("scope") != "epanet_static_path_binding" or report.get("policy") != POLICY
                or report.get("policy_digest") != policy_digest()
                or any(report.get(key) is not False for key in
                       ("model_execution", "native_execution", "scientific_validation", "preflight_passed"))):
            raise ValueError("EPANET requires current exact path-binding evidence")
        cfg = projection_config(report)
        target = _target(cfg, report["runtime"]["target_ki"])
        if _runtime(cfg, target) != report["runtime"]:
            raise ValueError("EPANET runtime, helpers, manifest or saved bindings changed")
        base = Path(report["source_root"])
        if (not base.is_absolute() or ki_verification.content_digest(base) != report["source_digest"]
                or ki_verification.content_digest(target) not in (report["source_digest"], report["candidate_digest"])):
            raise ValueError("EPANET retained/active KI source changed")
        _projection(base, "EPANET", cfg, target)
    except (OSError, KeyError, TypeError, AttributeError) as error:
        raise ValueError("EPANET runtime evidence is incomplete or changed") from error
    return report


def verify_candidate(candidate, *, source, name, runtime_config=None, target_root=None, **unused):
    candidate = Path(candidate).absolute()
    base = core.require_source(source, name=name)
    target = _target(runtime_config, target_root)
    if (Path(source["original_root"]) != target or candidate == base or base in candidate.parents
            or candidate in base.parents or candidate == target or target in candidate.parents
            or candidate in target.parents):
        raise ValueError("EPANET maintenance requires separate draft and exact source target")
    digest, profile = ki_verification.content_digest(candidate), policy_digest()
    if not digest or name != "EPANET" or ki_verification.detect_kind(candidate) != source["kind"]:
        raise ValueError("EPANET maintenance identity does not match")
    changes = _changes(base, candidate, name, runtime_config, target)
    path_report = validate_behavior(base, candidate, runtime_config, target_root=target)
    report = ki_verification._check_candidate(candidate, name=name, kind=source["kind"], desktop=True,
        _gate_adapter=lambda gate: published_kdt.gate_view(gate, model_name=name))
    core.require_source(source, name=name)
    require_runtime_current(path_report)
    if (ki_verification.content_digest(candidate) != digest or policy_digest() != profile
            or _changes(base, candidate, name, runtime_config, target) != changes):
        raise ValueError("EPANET candidate or policy changed during KDT verification")
    ok = report["ok"] is True
    report.update(scope=SCOPE, gate_policy=POLICY, policy_digest=profile, ok=ok,
        state="MaintenanceVerified" if ok else "MaintenanceRejected", name=name,
        source=source, source_id=core._hash(source), base_digest=source["base_digest"],
        changes=changes, change_digest=core._hash(changes), authoring_verification=False,
        literature_evidence="unchanged_published_metadata_only", scientific_validation=False,
        local_only=True, maintenance_recipe=RECIPE, path_binding_regression=path_report,
        native_regression={"status": "not_run", "verified": False})
    return core._sign(candidate, report)


def require_current(candidate, report, *, source=None):
    candidate = Path(candidate).absolute()
    if not core._authentic(candidate, report):
        raise ValueError("EPANET maintenance verification is unauthenticated")
    embedded = report.get("source")
    if source is not None and source != embedded:
        raise ValueError("EPANET maintenance report belongs to another source")
    base = core.require_source(embedded, name=report.get("name"))
    if (report.get("scope") != SCOPE or report.get("gate_policy") != POLICY
            or report.get("maintenance_recipe") != RECIPE or report.get("name") != "EPANET"
            or report.get("ok") is not True or report.get("state") != "MaintenanceVerified"
            or report.get("policy_digest") != policy_digest() or report.get("source_id") != core._hash(embedded)
            or report.get("base_digest") != embedded["base_digest"] or report.get("kind") != embedded["kind"]
            or report.get("desktop_requested") is not True or report.get("doctor_policy") != doctor.VALIDATION_POLICY_VERSION
            or report.get("authoring_verification") is not False or report.get("scientific_validation") is not False
            or report.get("local_only") is not True or report.get("literature_evidence") != "unchanged_published_metadata_only"
            or any(report.get(key) != value for key, value in core._engine().items())
            or report.get("candidate_digest") != ki_verification.content_digest(candidate)):
        raise ValueError("EPANET maintenance verification failed, changed or is stale")
    binding = require_runtime_current(report.get("path_binding_regression"))
    cfg = projection_config(binding)
    target = _target(cfg, binding["runtime"]["target_ki"])
    changes = _changes(base, candidate, "EPANET", cfg, target)
    if (Path(embedded["original_root"]) != target or binding["source_root"] != str(base)
            or binding["source_digest"] != embedded["base_digest"]
            or binding["candidate_digest"] != report["candidate_digest"]
            or binding["changes"] != changes or report.get("changes") != changes
            or report.get("change_digest") != core._hash(changes)):
        raise ValueError("EPANET path evidence belongs to another source or candidate")
    return report
