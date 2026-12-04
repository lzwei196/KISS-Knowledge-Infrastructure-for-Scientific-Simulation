"""Read-only public identities for one project-selected KI.

This observes existing receipts and lineage; it never repairs configuration,
prepares helpers, refreshes provenance or runs preflight. Helper markers prove
local consistency only. Matching a signed lineage is reported separately.
The composed observation is not an atomic execution gate. Native Windows is
the initial accepted runtime; existing WSL identity readers may inspect a guest.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import stat

from . import helper_identity, ki_data_lineage, paths, project_verification
from . import software_verification
from .catalog import KI


_STATES = {"unverified", "pending", "verified", "failed", "cancelled", "stale"}
_MAX_CONFIG_BYTES = 256 * 1024


class BindingChanged(ValueError):
    """Evidence changed while the public binding observation was assembled."""


def _digest(value):
    return value if isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) else None


def _fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    allow_nan=False).encode("utf-8")).hexdigest()


def _file_stamp(path, limit):
    """Bounded private evidence stamp, never a path or file payload in output."""
    try:
        info = path.lstat()
        if (path.resolve() != path or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info, "st_file_attributes", 0) & 0x400):
            return "unavailable"
        with path.open("rb") as stream:
            payload = stream.read(limit + 1)
        if len(payload) > limit:
            return "unavailable"
        return hashlib.sha256(payload).hexdigest()
    except FileNotFoundError:
        return "missing"
    except (OSError, ValueError, RuntimeError):
        return "unavailable"


def _helpers(cfg):
    result = {"state": "unbound", "source_sha256": None, "lineage_match": None}
    target = cfg.roles.get("ki_tools_common")
    if target is None:
        return result, None
    try:
        root = Path(target)
        info = root.lstat()
        if (not root.is_absolute() or root.resolve() != root or not stat.S_ISDIR(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & 0x400):
            raise ValueError("Unavailable helper location")
        marker = _file_stamp(root / helper_identity.MARKER, 8 * 1024 * 1024)
        if marker == "missing":
            result["state"] = "unmarked"
            return result, _fingerprint(helper_identity.package_files(root))
        if marker == "unavailable":
            raise ValueError("Unavailable helper marker")
        binding, actual, legacy = helper_identity.checked_marker(root)
        result["state"] = "legacy" if legacy else "local_consistent"
        if not legacy:
            # Match helper_identity.source_identity's existing canonicalization.
            result["source_sha256"] = hashlib.sha256(
                json.dumps(binding["source_files"], sort_keys=True).encode()).hexdigest()
        return result, _fingerprint([marker, binding, actual, legacy])
    except FileNotFoundError:
        result["state"] = "missing"
    except Exception:
        result["state"] = "unavailable"
    return result, None


def _adapter(project, name, live, cfg):
    result = {"state": "unavailable", "kind": None, "policy_sha256": None,
              "upstream_sha256": None, "portable_sha256": None, "projected_sha256": None}
    try:
        doc = ki_data_lineage.require_projection(project, name, live, cfg)
        if doc is None:
            return {**result, "state": "unrecorded"}, None, None
        kind = doc.get("kind")
        if kind not in {"projection", "maintenance_data_lineage"}:
            raise ValueError("Unknown projection kind")
        origin = doc if kind == "projection" else doc["original_projection"]
        context = origin["context"]
        values = {"upstream_sha256": _digest(origin.get("upstream_digest")),
                  "portable_sha256": _digest(origin.get("portable_digest")),
                  "projected_sha256": _digest(doc.get("projected_digest"))}
        if any(value is None for value in values.values()):
            raise ValueError("Incomplete projection identity")
        policy = context.get("path_normalizer")
        expected = context.get("helper_source_digest")
        if ((policy is not None and _digest(policy) is None)
                or (expected is not None and _digest(expected) is None)):
            raise ValueError("Invalid projection context identity")
        fingerprint = _fingerprint(doc)
        result.update(state="current", kind=kind, policy_sha256=policy, **values)
        return result, expected, fingerprint
    except Exception:
        return result, None, None


def _observe(project, name):
    home = project / "models" / name
    live = home / "ki"
    checked = project_verification.status(project, KI(name, live))
    state = checked.get("state")
    state = state if isinstance(state, str) and state in _STATES else None
    current = state == "verified" and checked.get("can_run") is True
    receipt = checked.get("receipt")
    ki_digest = _digest(receipt.get("ki_content_digest")) if current and isinstance(receipt, dict) else None
    runtime_digest = _digest(receipt.get("runtime_identity")) if current and isinstance(receipt, dict) else None
    if current and (ki_digest is None or runtime_digest is None):
        raise ValueError("Project binding evidence is unavailable")
    row = {"name": name, "verification": {"state": state, "can_run": current},
           "ki": {"state": "current" if current else "not_current", "sha256": ki_digest},
           "runtime": {"state": "current" if current else "not_current", "binding_sha256": runtime_digest},
           "helpers": {"state": "unavailable", "source_sha256": None, "lineage_match": None},
           "adapter": {"state": "unavailable", "kind": None, "policy_sha256": None,
                       "upstream_sha256": None, "portable_sha256": None, "projected_sha256": None}}
    config_stamp = _file_stamp(home / paths.CONFIG_NAME, _MAX_CONFIG_BYTES)
    proof = {"config": config_stamp, "receipt": _fingerprint(receipt)}
    if config_stamp in {"missing", "unavailable"}:
        if current:
            raise BindingChanged("Project bindings changed during inspection")
        return row, proof
    try:
        cfg = project_verification._config(project, home, name)
    except Exception:
        if current:
            raise BindingChanged("Project bindings changed during inspection") from None
        return row, proof
    try:
        observed_runtime = software_verification.runtime_identity(cfg) if current else None
    except Exception:
        raise BindingChanged("Project bindings changed during inspection") from None
    if current and observed_runtime != runtime_digest:
        raise BindingChanged("Project bindings changed during inspection")
    row["helpers"], proof["helpers"] = _helpers(cfg)
    row["adapter"], expected, proof["adapter"] = _adapter(project, name, live, cfg)
    if expected is not None:
        row["helpers"]["lineage_match"] = row["helpers"]["source_sha256"] == expected
    return row, proof


def inspect_ki(project: Path, name: str) -> dict:
    """Return bounded public identities, rejecting changed composed observations.

    The caller authenticates project selection and validates the KI name. Two
    complete reads compare private evidence fingerprints as well as public
    fields. Nothing here grants execution or plan-approval authority.
    """
    first, before = _observe(Path(project), name)
    second, after = _observe(Path(project), name)
    if first != second or before != after:
        raise BindingChanged("Project bindings changed during inspection")
    return second
