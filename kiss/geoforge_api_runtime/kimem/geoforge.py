"""GeoForge slot: registers the KI-typed arms in the API agent's ContextPolicy table.

    import kimem.geoforge   # after context.py is importable (backend/api_agent on sys.path)

Then `--context-policy=ki_typed` (or ki_typed_arrival / ki_typed_records) picks an arm, as for A0-A7.
2026-11-23: also ki_typed_v3 (kimem 0.3.2, commit 46a61d5) and ki_typed_v4 (0.4 trial, note compression only),
for the live study trials. The 0.2 arms are unchanged.
The arms keep their state in the policy state the agent saves with the session.
"""

from __future__ import annotations

from context import POLICIES, ContextPolicy  # noqa: E402  (the agent's own module)

from .policy import ARMS
from .v3 import KITypedV3
from .v4 import KITypedV4

# 2026-11-23: the web backend accepts a chat's memory method name only as [a-z_]{1,40} (no digits;
# services/cli_process_manager.py), so the study uses these letter-only names for the same two arms.
ALIASES = {"kimem_v_three": KITypedV3, "kimem_v_four": KITypedV4}

for _name, _cls in {**ARMS, KITypedV3.name: KITypedV3, KITypedV4.name: KITypedV4, **ALIASES}.items():
    POLICIES[_name] = type(f"{_cls.__name__}Slot", (_cls, ContextPolicy), {"name": _name})
