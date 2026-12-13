"""Memory for API Agent chats (GeoForge API-agent upgrade, 2026-12-06).

A Desktop chat turn through an OpenAI-compatible API provider runs inside a
``geoforge_api_runtime.DesktopAgentSession``. The project then keeps the real messages of its
earlier turns (tool calls included; old tool outputs are masked) and, with StateMem, a ledger of
the user's requirements and decisions that flags choices depending on something that changed.

* The session lives in ``<project>/memory/api``, beside the chat transcript: conversation
  history, which inspection turns may grow while project documents stay unchanged. API tools
  cannot write there (only inputs/runs/outputs/artifacts/references are writable), and
  list_project_files and search_files skip folders named ``memory``.
* Turns the session did not run itself (a local CLI agent, a failed turn, or the whole chat before
  memory was switched on) are added from the chat log, so memory never misses a turn. On the first
  turn the earlier chat comes in as plain messages and StateMem's ledger starts there, instead of
  one extra model call per old turn.
* Execution turns label earlier conversation as history (execution_context.historical_messages:
  earlier claims are not current evidence, past approvals do not authorize a different plan).
  When the chat history arrives labelled, the session's own earlier turns are labelled the same
  way for that turn; the saved record stays unlabelled.
* Anthropic-wire providers and the "engine_default" choice keep the engine's own text history.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Iterator

HISTORY_CHARS = 8000     # what the engine keeps of one earlier message
SEEN_MAX = 400           # chat message ids remembered as already in the session
HISTORICAL = "[HISTORICAL CONVERSATION]"   # execution_context.historical_messages' label


def session_root(project: Path) -> Path:
    return Path(project) / "memory" / "api"


def _unlabelled(text: str) -> str:
    """A chat message as the user or assistant wrote it, without the execution turn's label."""
    if text.startswith(HISTORICAL):
        return text.split("\n", 1)[1] if "\n" in text else ""
    return text


def _labelled(messages: list[dict]) -> list[dict]:
    """The session's earlier turns with execution_context's historical label on what the user and
    the assistant said (tool calls and their results stay as they were)."""
    from .execution_context import historical_messages
    out = []
    for m in messages:
        content = m.get("content")
        if m.get("role") in ("user", "assistant") and isinstance(content, str) and content.strip():
            text = historical_messages([{"role": m["role"], "text": content}])[0]["text"]
            m = {**m, "content": text}
        out.append(m)
    return out


def _load(path: Path) -> dict:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".chat-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def _catalog_options(api_mod, prov, model: str | None) -> tuple[dict, dict, int | None]:
    """extra_body / helper_extra_body / timeout_s of the catalog entry behind this provider and model."""
    want = model or getattr(prov, "default_model", "")
    catalog = getattr(api_mod, "CATALOG_MODELS", {})
    spec = catalog.get((prov.name, want))
    if spec is None:                                     # the model named by its wire id
        spec = next((s for (p, _), s in catalog.items()
                     if p == prov.name and s.get("model") == prov.models.get(want, want)), None)
    if not spec:
        return {}, {}, None
    return (dict(spec.get("extra_body") or {}), dict(spec.get("helper_extra_body") or {}),
            int(spec["timeout_s"]) if spec.get("timeout_s") else None)


def _catch_up(sess, history: list[dict], meta: dict, policy: str) -> None:
    """Add the chat turns the session has not recorded (see the module docstring)."""
    first = not meta.get("session_id") and not sess.doc.get("raw_messages")
    seen = set(meta.get("seen") or [])
    new = [m for m in history if (m.get("id") and m["id"] not in seen) or (first and not m.get("id"))]
    if meta.get("own_turn") and new and new[0].get("role") == "user":
        new = new[1:]                                    # the session's own last turn: already recorded
        if new and new[0].get("role") == "assistant":
            new = new[1:]
    added = []
    for m in new:
        text = _unlabelled(str(m.get("text") or ""))[:HISTORY_CHARS]
        if text.strip():
            added.append({"role": "assistant" if m.get("role") == "assistant" else "user", "content": text})
    if added:
        sess.doc.setdefault("raw_messages", []).extend(added)
        sess.doc.setdefault("history", []).extend({"role": m["role"], "text": m["content"]} for m in added)
        if first and policy == "statemem":
            state = sess.doc.setdefault("policy_state", {}).setdefault("statemem", {})
            state["encoded_turns"] = sum(1 for m in sess.doc["raw_messages"] if m.get("role") == "user")
    ids = [m["id"] for m in history if m.get("id")]
    meta["seen"] = (list(meta.get("seen") or []) + [i for i in ids if i not in seen])[-SEEN_MAX:]


def run(api_mod, project, prov, ki, cfg, system: str, task: str, *,
        history: list[dict] | None = None, model: str | None = None, **kw) -> Iterator[str]:
    """``api.run`` for one chat turn, with the project's API memory (see the module docstring)."""
    from . import settings
    policy = settings.api_memory_policy()

    def plain() -> Iterator[str]:
        yield from api_mod.run(prov, ki, cfg, system, task, model=model, history=history, **kw)

    if policy == "engine_default" or getattr(prov, "wire", "") != "openai" or project is None:
        yield from plain()
        return
    try:
        from geoforge_api_runtime import DesktopAgentSession
    except Exception:  # noqa: BLE001 - a broken bundle must not break the chat
        yield from plain()
        return
    root = session_root(Path(project))
    meta_path = root / "chat.json"
    meta = _load(meta_path)
    extra, helper, timeout = _catalog_options(api_mod, prov, model)
    sess = DesktopAgentSession(api_mod, root / "sessions", session_id=meta.get("session_id"),
                               policy=policy, extra_body=extra, helper_extra_body=helper,
                               timeout_s=timeout)
    _catch_up(sess, list(history or []), meta, policy)
    done_before = len(sess.doc.get("policies") or [])
    meta["session_id"] = sess.session_id
    meta["own_turn"] = False
    _save(meta_path, meta)
    earlier = list(sess.doc.get("raw_messages") or [])
    label = any(str(m.get("text") or "").startswith(HISTORICAL) for m in history or [])
    if label:                                            # this turn only: see the module docstring
        sess.doc["raw_messages"] = _labelled(earlier)
    try:
        with sess:
            yield from sess.run(prov, ki, cfg, system, task, model=model, **kw)
    finally:
        if label:
            sess.doc["raw_messages"] = earlier + list(sess.doc.get("raw_messages") or [])[len(earlier):]
            _save(Path(sess.session_path), sess.doc)
        meta["own_turn"] = len(sess.doc.get("policies") or []) > done_before   # recorded = succeeded
        meta["policy"] = policy
        _save(meta_path, meta)
