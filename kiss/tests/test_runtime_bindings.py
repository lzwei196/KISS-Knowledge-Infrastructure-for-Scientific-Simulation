"""Binding inspection reuses signed project provenance without creating authority.

Projection and preflight evidence below are synthetic fixtures. Inspection may
read them, but cannot run checks, repair configuration or access live services.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from kiss_cli import flowgate, helper_identity, ki_adaptations as adapt, ki_data_lineage
from kiss_cli import ki_guard, paths, project_paths, projectrun, runtime_bindings
from kiss_cli.catalog import KI
from kiss_cli.manifest import Manifest
from kiss_cli.runtime_service import RuntimeService
from .test_ki_adaptations import prepare_helpers
from .test_project_verification import case, pv, _passing
from .test_runtime_service import service_case, _forbid_external_work, _project_bytes


PRIVATE = "private-binding-location-token-51ac97"


def _select(project, name="Demo"):
    flow = flowgate.load()
    ctx = flow.states.FlowContext.load(project)
    ctx.state = flow.states.State.PLANNING
    ctx.selected_kis = [name]
    ctx.save()


@pytest.fixture
def projected_case(tmp_path, monkeypatch):
    for key, folder in (("GEOFORGE_FLOW_KEYS", "keys"),
                        ("GEOFORGE_FLOW_REGISTRY", "registry"),
                        ("GEOFORGE_KI_ADAPTATION_HOME", "adaptations")):
        monkeypatch.setenv(key, str(tmp_path / folder))
    library = tmp_path / "library"
    source = library / "models" / "Demo"
    source.mkdir(parents=True)
    (source / "SKILL.md").write_text("# Synthetic Demo\n", encoding="utf-8")
    (source / "kiss.yaml").write_text("kiss_manifest_version: 1\nmodel: Demo\n", encoding="utf-8")
    (source / "preflight_check.py").write_text("print('never launched by this test')\n", encoding="utf-8")
    source_helpers = library / "ki_tools_common"
    source_helpers.mkdir()
    (source_helpers / "helper.py").write_text("VALUE = 1\n", encoding="utf-8")
    helpers = tmp_path / PRIVATE / "helpers"
    prepare_helpers(library, helpers)
    project = (tmp_path / "project").resolve()
    shared = paths.KissConfig.default(tmp_path / "shared")
    shared.python = sys.executable
    shared.roles["ki_tools_common"] = helpers
    cfg = project_paths.model_config(project, "Demo", shared)
    ki = KI("Demo", project / "models" / "Demo" / "ki")
    man = Manifest(model="Demo")
    adapt.materialise(source, ki.root, cfg, model=ki.name, library_root=library, manifest=man)
    config = ki.root.parent / paths.CONFIG_NAME
    config.write_text(cfg.dumps(), encoding="utf-8")
    _select(project)
    return SimpleNamespace(project=project, ki=ki, man=man, cfg=cfg, config=config,
                           helpers=helpers, library=library)


def _inspect(project):
    service = RuntimeService(project)
    return service.call("inspect_bindings", {"project_id": service.project_id})


def _row(reply):
    assert reply["ok"] is True, reply
    result = reply["result"]
    assert result["selected_kis"] == ["Demo"]
    assert result["execution_enabled"] is False
    assert len(result["kis"]) == 1
    return result["kis"][0]


def _verify(c, monkeypatch):
    _passing(monkeypatch)
    result = pv.verify(c.project, c.ki, c.man)
    assert result["ok"], result
    return result["receipt"]


def test_current_signed_bindings_are_public_facts_without_execution(projected_case, monkeypatch):
    c = projected_case
    receipt = _verify(c, monkeypatch)
    projection = ki_data_lineage.require_projection(c.project, "Demo", c.ki.root, c.cfg)
    helper_digest = helper_identity.prepared_source_identity(c.helpers)
    before = _project_bytes(c.project)
    helper_before = _project_bytes(c.helpers)
    _forbid_external_work(monkeypatch)

    reply = _inspect(c.project)
    row = _row(reply)
    assert row["verification"] == {"state": "verified", "can_run": True}
    assert row["ki"] == {"state": "current", "sha256": receipt["ki_content_digest"]}
    assert row["runtime"] == {"state": "current", "binding_sha256": receipt["runtime_identity"]}
    assert row["helpers"] == {"state": "local_consistent", "source_sha256": helper_digest,
                              "lineage_match": True}
    assert row["adapter"]["state"] == "current"
    assert row["adapter"]["kind"] == "projection"
    assert row["adapter"]["upstream_sha256"] == projection["upstream_digest"]
    assert row["adapter"]["portable_sha256"] == projection["portable_digest"]
    assert row["adapter"]["projected_sha256"] == projection["projected_digest"]
    encoded = json.dumps(reply)
    assert PRIVATE not in encoded and str(c.project) not in encoded and "live_root" not in encoded
    assert _project_bytes(c.project) == before and _project_bytes(c.helpers) == helper_before


def test_projection_and_helpers_do_not_imply_project_preflight(projected_case, monkeypatch):
    c = projected_case
    _forbid_external_work(monkeypatch)
    row = _row(_inspect(c.project))
    assert row["verification"] == {"state": "unverified", "can_run": False}
    assert row["ki"] == {"state": "not_current", "sha256": None}
    assert row["runtime"] == {"state": "not_current", "binding_sha256": None}
    assert row["helpers"]["lineage_match"] is True
    assert row["adapter"]["state"] == "current"


@pytest.mark.parametrize("damage,expected", [("missing", "missing"), ("unmarked", "unmarked"),
                                              ("content", "unavailable"), ("marker", "unavailable")])
def test_invalid_helpers_cannot_retain_signed_lineage(projected_case, monkeypatch, damage, expected):
    c = projected_case
    marker = c.helpers / helper_identity.MARKER
    if damage == "missing":
        marker.unlink()
        (c.helpers / "helper.py").unlink()
        c.helpers.rmdir()
    elif damage == "unmarked":
        marker.unlink()
    elif damage == "content":
        (c.helpers / "helper.py").write_text("VALUE = 2\n", encoding="utf-8")
    else:
        marker.write_text(PRIVATE, encoding="utf-8")
    _forbid_external_work(monkeypatch)
    before = _project_bytes(c.project)
    row = _row(_inspect(c.project))
    assert row["helpers"]["state"] == expected
    assert row["helpers"]["source_sha256"] is None
    assert row["helpers"]["lineage_match"] is not True
    assert row["adapter"]["state"] == "unavailable"
    assert row["adapter"]["projected_sha256"] is None
    assert PRIVATE not in json.dumps(row)
    assert _project_bytes(c.project) == before


@pytest.mark.parametrize("legacy", [False, True])
def test_unsigned_consistent_helpers_are_not_authenticated_lineage(service_case, tmp_path, monkeypatch, legacy):
    project, _ki, _man, cfg, config = service_case
    library = tmp_path / "local-library"
    source = library / "ki_tools_common"
    source.mkdir(parents=True)
    (source / "helper.py").write_text("VALUE = 1\n", encoding="utf-8")
    helpers = tmp_path / "local-helpers"
    prepare_helpers(library, helpers)
    if legacy:
        binding = {"source_commit": "a" * 40, "source_tree": "b" * 40, "roles": {}}
        marker = {**binding, "binding_sha256": hashlib.sha256(json.dumps(binding, sort_keys=True).encode()).hexdigest(),
                  "files": helper_identity.package_files(helpers)}
        (helpers / helper_identity.MARKER).write_text(json.dumps(marker), encoding="utf-8")
    cfg.roles["ki_tools_common"] = helpers
    config.write_text(cfg.dumps(), encoding="utf-8")
    _forbid_external_work(monkeypatch)
    row = _row(_inspect(project))
    assert row["helpers"]["state"] == ("legacy" if legacy else "local_consistent")
    assert (row["helpers"]["source_sha256"] is None) is legacy
    assert row["helpers"]["lineage_match"] is None
    assert row["adapter"]["state"] == "unrecorded"


def test_forged_adapter_is_unavailable_without_publishing_private_record(projected_case, monkeypatch):
    c = projected_case
    location = adapt._location(c.ki.root)
    doc = json.loads(location.read_text(encoding="utf-8"))
    doc["context"]["helper_source_digest"] = "f" * 64
    doc["private_note"] = PRIVATE
    location.write_text(json.dumps(doc), encoding="utf-8")
    _forbid_external_work(monkeypatch)
    row = _row(_inspect(c.project))
    assert row["adapter"]["state"] == "unavailable"
    assert row["adapter"]["upstream_sha256"] is None
    assert row["helpers"]["lineage_match"] is None
    assert PRIVATE not in json.dumps(row)


def test_changed_saved_runtime_removes_current_receipt_hashes(projected_case, monkeypatch, tmp_path):
    c = projected_case
    _verify(c, monkeypatch)
    c.cfg.python = str(tmp_path / PRIVATE / "python.exe")
    c.config.write_text(c.cfg.dumps(), encoding="utf-8")
    _forbid_external_work(monkeypatch)
    before = _project_bytes(c.project)
    row = _row(_inspect(c.project))
    assert row["verification"] == {"state": "stale", "can_run": False}
    assert row["ki"]["sha256"] is None and row["runtime"]["binding_sha256"] is None
    assert row["adapter"]["state"] == "unavailable"
    assert PRIVATE not in json.dumps(row)
    assert _project_bytes(c.project) == before


def test_raw_binding_errors_are_replaced_by_fixed_public_states(projected_case, monkeypatch):
    c = projected_case
    def broken(*_args, **_kwargs):
        raise ValueError(PRIVATE)
    monkeypatch.setattr(helper_identity, "checked_marker", broken)
    monkeypatch.setattr(ki_data_lineage, "require_projection", broken)
    _forbid_external_work(monkeypatch)
    row = _row(_inspect(c.project))
    assert row["helpers"]["state"] == row["adapter"]["state"] == "unavailable"
    assert PRIVATE not in json.dumps(row)


@pytest.mark.parametrize("change", ["config", "helpers"])
def test_change_between_binding_observations_rejects_mixed_facts(projected_case, monkeypatch, change):
    c = projected_case
    _verify(c, monkeypatch)
    original = ki_data_lineage.require_projection
    changed = False
    def changing(*args, **kwargs):
        nonlocal changed
        result = original(*args, **kwargs)
        if not changed:
            changed = True
            if change == "config":
                c.config.write_text(c.config.read_text(encoding="utf-8") + "\n# changed during inspection\n", encoding="utf-8")
            else:
                (c.helpers / "helper.py").write_text("VALUE = 2\n", encoding="utf-8")
        return result
    monkeypatch.setattr(ki_data_lineage, "require_projection", changing)
    _forbid_external_work(monkeypatch)
    reply = _inspect(c.project)
    assert not reply["ok"] and reply["error"]["code"] == "project_changed"
    assert "result" not in reply


def test_project_report_cannot_add_a_binding_lookup(service_case, monkeypatch):
    project, *_ = service_case
    ctx = flowgate.load().states.FlowContext.load(project)
    ctx.selected_kis = []
    ctx.save()
    (project / "runs" / projectrun.STATE_FILE).write_text(json.dumps({"selected_kis": [PRIVATE]}), encoding="utf-8")
    def forbidden(*_args, **_kwargs):
        pytest.fail("Unsigned project report introduced a binding lookup")
    monkeypatch.setattr(runtime_bindings, "inspect_ki", forbidden)
    _forbid_external_work(monkeypatch)
    reply = _inspect(project)
    assert reply["ok"] and reply["result"]["selected_kis"] == [] and reply["result"]["kis"] == []
    assert PRIVATE not in json.dumps(reply)


def test_registry_revocation_during_binding_read_cannot_publish_results(service_case, monkeypatch):
    project, *_ = service_case
    original = runtime_bindings.inspect_ki
    before = _project_bytes(project)
    def revoking(*args, **kwargs):
        result = original(*args, **kwargs)
        location = flowgate.load().receipts.registry_entry(project)
        doc = json.loads(location.read_text(encoding="utf-8"))
        doc["current"]["state"] = "f" * 64
        doc["private_note"] = PRIVATE
        location.write_text(json.dumps(doc), encoding="utf-8")
        return result
    monkeypatch.setattr(runtime_bindings, "inspect_ki", revoking)
    _forbid_external_work(monkeypatch)
    reply = _inspect(project)
    assert not reply["ok"] and "result" not in reply
    assert reply["error"]["code"] in {"project_changed", "project_status_unavailable"}
    assert PRIVATE not in json.dumps(reply) and _project_bytes(project) == before


def test_maintenance_composition_uses_shared_lineage_reader(projected_case, monkeypatch):
    c = projected_case
    projection = ki_data_lineage.require_projection(c.project, "Demo", c.ki.root, c.cfg)
    # The shared reader owns maintenance authentication. This adapter-level
    # fixture verifies its composed result is retained and publicly redacted.
    composed = {"kind": "maintenance_data_lineage", "original_projection": projection,
                "projected_digest": projection["projected_digest"], "adoptions": [PRIVATE],
                "unchanged_ki_data_sha256": {PRIVATE: "a" * 64}}
    calls = []
    def maintained(project, name, live, cfg):
        calls.append((project, name, live))
        return composed
    monkeypatch.setattr(ki_data_lineage, "require_projection", maintained)
    _forbid_external_work(monkeypatch)
    row = _row(_inspect(c.project))
    assert calls and all(call == (c.project, "Demo", c.ki.root) for call in calls)
    assert row["adapter"]["state"] == "current" and row["adapter"]["kind"] == "maintenance_data_lineage"
    assert row["adapter"]["upstream_sha256"] == projection["upstream_digest"]
    assert row["helpers"]["lineage_match"] is True
    assert PRIVATE not in json.dumps(row)
