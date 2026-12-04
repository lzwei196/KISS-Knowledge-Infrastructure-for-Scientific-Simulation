"""Versioned, assistant-safe inspection of one host-selected GeoForge project.

This service has no mutation operations. It reuses
Desktop's status/verification decisions, but never returns their private review
content, raw reports, delivery details or exceptions. The host binds an existing
absolute project directory at startup; callers cannot choose filesystem paths.

Inspection does not create/repair project files, approve, download or run checks.
Shared Flow may create its existing synchronization lock outside the project.
Dependency discovery describes this service interpreter, not a model runtime or
the separately packaged Desktop. It does not establish importability/readiness.
"""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import sys


SCHEMA_VERSION = "geoforge.runtime.v1"
MAX_RESPONSE_BYTES = 32 * 1024
_MAX_STATE_BYTES = 256 * 1024
_DEPENDENCIES = ("numpy", "netCDF4", "rasterio", "PIL", "scipy", "spotpy", "pymoo")
_ERRORS = {
    "invalid_project": "Select an existing absolute project directory in the host.",
    "project_mismatch": "The request does not identify this service's selected project.",
    "project_changed": "The selected project changed during inspection; inspect it again.",
    "project_state_missing": "This project has no saved Flow state to inspect.",
    "invalid_project_state": "The saved project state cannot be exposed through this interface.",
    "project_status_unavailable": "Project evidence could not be confirmed; inspect it in GeoForge.",
    "unknown_operation": "This service does not expose that operation.",
    "invalid_arguments": "The request does not match the operation's input schema.",
    "response_too_large": "The inspection exceeds this interface's response limit.",
    "inspection_unavailable": "The inspection could not be completed.",
}
_OPERATIONS = (
    {"name": "get_capabilities", "description": "Inspect this service's exposed capabilities.",
     "input_schema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"name": "inspect_project", "description": "Read the selected project's existing status and proof.",
     "input_schema": {"type": "object", "properties": {"project_id": {"type": "string"}},
                      "required": ["project_id"], "additionalProperties": False}},
    {"name": "inspect_bindings", "description": "Inspect the selected project's KI, runtime, helper and adapter evidence without changing it.",
     "input_schema": {"type": "object", "properties": {"project_id": {"type": "string"}},
                      "required": ["project_id"], "additionalProperties": False}},
)
_PROGRESS_ENUMS = {
    "flow_state": {"NEW", "RESOLVING_KIS", "PLANNING", "PLAN_REVIEW", "WAITING_FOR_USER",
                   "APPROVED", "ACQUIRING", "EXECUTING", "VERIFYING", "COMPLETED", "BLOCKED",
                   "FAILED", "FAILED_VALIDATION", "REPLAN_REQUIRED", "SETUP_REQUIRED",
                   "SETUP_RUNNING", "SETUP_VERIFIED"},
    "stage": {"understanding", "choosing_ki", "planning", "acquiring", "software",
              "researching", "preparing", "validating", "running", "results"},
    "status": {"idle", "working", "waiting_for_user", "complete", "failed"},
    "next_actor": {"user", "agent", "host", "host_and_user", "none"},
    "preflight_currentness": {"failed", "stale", "current", "unknown"},
    "completion_scope": {"data_preparation", "approved_execution"},
    "scientific_validation": {"not_established"},
}
_PROGRESS_FLAGS = ("execution_complete", "saved_flow_completed", "science_complete",
                   "data_preparation_complete", "ready_to_start")


class ServiceError(ValueError):
    """A fixed public diagnostic, never an underlying exception message."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(_ERRORS[code])


def _enum(value, choices):
    return value if isinstance(value, str) and value in choices else None


def _count(value):
    return value if type(value) is int and 0 <= value <= 1_000_000_000 else None


def _digest(value):
    return value if isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) else None


def _ki_name(value):
    return (isinstance(value, str) and 0 < len(value) <= 128 and value not in {".", ".."}
            and all(c.isalnum() or c in "._-+" for c in value))


def _dependency(module: str) -> dict:
    try:
        detection = "found" if importlib.util.find_spec(module) is not None else "missing"
    except Exception:
        detection = "unknown"
    return {"detection": detection, "usability": "not_checked"}


def operation_schemas() -> list[dict]:
    """Return the same bounded operation catalogue to transports and clients."""
    return copy.deepcopy(list(_OPERATIONS))


class RuntimeService:
    """One immutable project binding shared by host adapters.

    ``call`` is the external boundary. Operation names and arguments are strictly
    checked; public errors and JSON results are bounded and contain no raw paths.
    Nothing here supplies execution or approval authority.
    """

    def __init__(self, project: Path):
        try:
            path = Path(project).expanduser()
            if not path.is_absolute():
                raise ServiceError("invalid_project")
            self._project = path.resolve(strict=True)
            info = self._project.stat()
            if not stat.S_ISDIR(info.st_mode):
                raise ServiceError("invalid_project")
            self._directory_identity = (info.st_dev, info.st_ino)
        except (OSError, ValueError, TypeError, RuntimeError):
            raise ServiceError("invalid_project") from None
        self._project_id = hashlib.sha256(os.path.normcase(str(self._project)).encode("utf-8")).hexdigest()

    @property
    def project_id(self) -> str:
        return self._project_id

    def _bound_project(self) -> Path:
        try:
            info = self._project.stat()
            if (self._project.resolve(strict=True) != self._project or not stat.S_ISDIR(info.st_mode)
                    or (info.st_dev, info.st_ino) != self._directory_identity):
                raise ServiceError("project_changed")
        except (OSError, ValueError, RuntimeError):
            raise ServiceError("project_changed") from None
        return self._project

    def call(self, operation: str, arguments: dict) -> dict:
        try:
            if not isinstance(operation, str) or operation not in {row["name"] for row in _OPERATIONS}:
                raise ServiceError("unknown_operation")
            if not isinstance(arguments, dict):
                raise ServiceError("invalid_arguments")
            expected = set() if operation == "get_capabilities" else {"project_id"}
            if set(arguments) != expected:
                raise ServiceError("invalid_arguments")
            if operation != "get_capabilities":
                if not isinstance(arguments["project_id"], str):
                    raise ServiceError("invalid_arguments")
                if arguments["project_id"] != self.project_id:
                    raise ServiceError("project_mismatch")
            self._bound_project()
            result = {"get_capabilities": self.get_capabilities, "inspect_project": self.inspect_project,
                      "inspect_bindings": self.inspect_bindings}[operation]()
            response = {"schema_version": SCHEMA_VERSION, "ok": True, "result": result}
            if len(json.dumps(response, ensure_ascii=False, allow_nan=False).encode("utf-8")) > MAX_RESPONSE_BYTES:
                raise ServiceError("response_too_large")
            return response
        except ServiceError as error:
            code = error.code
        except Exception:
            code = "inspection_unavailable"
        return {"schema_version": SCHEMA_VERSION, "ok": False,
                "error": {"code": code, "message": _ERRORS[code]}}

    def get_capabilities(self) -> dict:
        self._bound_project()
        return {
            "project_id": self.project_id,
            "operations": operation_schemas(),
            "mutation_operations": False,
            "runtime": {"python": ".".join(map(str, sys.version_info[:3])), "platform": sys.platform},
            "dependencies": {name: _dependency(name) for name in _DEPENDENCIES},
            "database": {"integration": "implemented", "exposure": "not_exposed",
                         "authentication": "not_checked", "connectivity": "not_checked"},
        }

    def _state_stamp(self) -> str:
        path = self._project / "runs" / "flow-state.json"
        try:
            for candidate in (path.parent, path):
                if candidate.resolve() != candidate:
                    raise ServiceError("invalid_project_state")
            info = path.lstat()
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or getattr(info, "st_file_attributes", 0) & 0x400):
                raise ServiceError("invalid_project_state")
            with path.open("rb") as stream:
                payload = stream.read(_MAX_STATE_BYTES + 1)
            if len(payload) > _MAX_STATE_BYTES:
                raise ServiceError("invalid_project_state")
            return hashlib.sha256(payload).hexdigest()
        except FileNotFoundError:
            raise ServiceError("project_state_missing") from None

    def inspect_project(self) -> dict:
        from . import flowgate, project_status, project_verification
        from .catalog import KI

        project = self._bound_project()
        before = self._state_stamp()
        try:
            # Only authenticated Flow selection can identify KIs. The Desktop
            # display may fall back to unverified agent-reported selections.
            ctx = flowgate.load().states.FlowContext.load(project)
            selected = list(ctx.selected_kis)
            if len(selected) > 20 or not all(_ki_name(name) for name in selected):
                raise ServiceError("invalid_project_state")
            snapshot = project_status.snapshot(project)
            if snapshot.get("errors"):
                raise ServiceError("project_status_unavailable")
            source = snapshot["progress"]
            progress = {key: _enum(source.get(key), choices) for key, choices in _PROGRESS_ENUMS.items()}
            progress.update({key: source.get(key) if type(source.get(key)) is bool else None
                             for key in _PROGRESS_FLAGS})
            rows = []
            preflights = {row["name"]: row for row in snapshot["project_preflights"]}
            for name in selected:
                checked = project_verification.status(project, KI(name, project / "models" / name / "ki"))
                state = _enum(checked.get("state"), {"unverified", "pending", "verified", "failed", "cancelled", "stale"})
                current = state == "verified" and checked.get("can_run") is True
                if name in preflights and (state != preflights[name]["state"] or current != preflights[name]["can_run"]):
                    raise ServiceError("project_changed")
                identity = None
                if current:
                    receipt = checked.get("receipt") or {}
                    identity = {"ki_sha256": _digest(receipt.get("ki_content_digest")),
                                "runtime_binding_sha256": _digest(receipt.get("runtime_identity")),
                                "manifest_sha256": _digest(receipt.get("effective_manifest_digest"))}
                    if any(value is None for value in identity.values()):
                        raise ServiceError("project_status_unavailable")
                rows.append({"name": name, "verification": {"state": state, "can_run": current},
                             "identity": identity, "helper_identity": "not_checked", "adapter_identity": "not_checked"})
            data = snapshot["data_summary"]
            result = {"project_id": self.project_id, "selected_kis": selected, "progress": progress,
                      "kis": rows, "execution_enabled": False,
                      "data": {"available": _count(data.get("available")), "total": _count(data.get("total")),
                               "severity": _enum(data.get("severity"), {"", "warn", "block"})}}
            # The current-pointer registry can be revoked without changing the
            # workspace bytes. Reauthenticate after the remaining observations.
            # This is still a status observation, not an atomic execution gate.
            flowgate.load().states.FlowContext.load(project)
        except ServiceError:
            raise
        except Exception:
            raise ServiceError("project_status_unavailable") from None
        self._bound_project()
        if before != self._state_stamp():
            raise ServiceError("project_changed")
        return result

    def inspect_bindings(self) -> dict:
        from . import flowgate, runtime_bindings

        project = self._bound_project()
        before = self._state_stamp()
        try:
            ctx = flowgate.load().states.FlowContext.load(project)
            selected = list(ctx.selected_kis)
            if len(selected) > 20 or not all(_ki_name(name) for name in selected):
                raise ServiceError("invalid_project_state")
            rows = [runtime_bindings.inspect_ki(project, name) for name in selected]
            flowgate.load().states.FlowContext.load(project)
        except runtime_bindings.BindingChanged:
            raise ServiceError("project_changed") from None
        except ServiceError:
            raise
        except Exception:
            raise ServiceError("project_status_unavailable") from None
        self._bound_project()
        if before != self._state_stamp():
            raise ServiceError("project_changed")
        return {"project_id": self.project_id, "selected_kis": selected, "kis": rows,
                "execution_enabled": False}
