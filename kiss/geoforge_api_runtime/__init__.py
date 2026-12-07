"""Portable GeoForge API-Agent Runtime (`StateMem`, `KIMem 0.3.2`, multi-vendor OpenAI models)."""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from desktop_runtime import (  # noqa: E402
    DESKTOP_MODELS_FILE,
    DesktopAgentSession,
    DesktopApiProvider,
    list_desktop_models,
    resolve_desktop_provider,
)

__all__ = [
    "DESKTOP_MODELS_FILE",
    "DesktopAgentSession",
    "DesktopApiProvider",
    "list_desktop_models",
    "resolve_desktop_provider",
]
