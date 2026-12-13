"""Portable GeoForge API-agent runtime for Desktop (Windows/macOS/Linux) and standalone Python callers.

Unlike ``agent.py`` (which is the web server's 1-process-per-turn headless CLI wired to Linux bubblewrap
and server SQLite hooks via ``gate.py`` / ``server_tools.py``), this module has ZERO server paths or OS-specific
dependencies and safely unwraps ``kiss_cli.api`` after each turn so long-lived Desktop GUI processes can run
many turns in one Python process.

Features shared with Web:
  - Live SSE token & reasoning streaming + per-host HTTP/HTTPS keep-alive connection reuse (in ``kiss_cli.api``)
  - Parallel read-only tool batches (up to 4 concurrent workers)
  - Memory policies: ``statemem`` (default), ``kimem_v_three`` (KIMem 0.3.2), ``engine_default``, ``raw_append``
  - Portable multi-vendor OpenAI-compatible model catalog (``desktop_api_models.json``)

Usage in GeoForge Desktop (``kiss_cli/gui.py`` or ``kiss_cli/cli.py``):

    from kiss_cli import api
    from desktop_runtime import DesktopAgentSession, resolve_desktop_provider

    prov, model_id, extra, helper_extra, timeout_s = resolve_desktop_provider(
        api, "qwen3.8-27b", user_key=my_api_key
    )
    with DesktopAgentSession(
        api, session_dir=project / ".geoforge" / "api_sessions",
        session_id=sid, policy="statemem",
        extra_body=extra, helper_extra_body=helper_extra, timeout_s=timeout_s,
    ) as sess:
        for chunk in sess.run(prov, ki, cfg, system, prompt, model=model_id, project_mode=True, flow=flow):
            emit(chunk)
        saved_sid = sess.session_id
"""
from __future__ import annotations

import copy
import dataclasses
import json
import os
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Iterator

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import context  # noqa: E402
import memory_methods  # noqa: E402,F401  (registers statemem, obs_masking, sliding_window, ...)
import kimem.geoforge  # noqa: E402,F401  (registers kimem_v_three / KIMem 0.3.2, ki_typed, ...)

DESKTOP_MODELS_FILE = HERE / "desktop_api_models.json"
HISTORY_CHARS = 8000
THINKING_FIELDS = ("reasoning_content", "reasoning")


def _drop_thinking(payload: dict) -> dict:
    msgs = payload.get("messages")
    if not isinstance(msgs, list) or not any(
        isinstance(m, dict) and any(k in m for k in THINKING_FIELDS) for m in msgs
    ):
        return payload
    return {
        **payload,
        "messages": [
            {k: v for k, v in m.items() if k not in THINKING_FIELDS} if isinstance(m, dict) else m
            for m in msgs
        ],
    }


def list_desktop_models(models_file: Path | None = None) -> list[dict]:
    """Return all configured OpenAI-compatible model entries for Desktop settings UI."""
    path = Path(models_file or DESKTOP_MODELS_FILE)
    doc = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for name, spec in (doc.get("models") or {}).items():
        env_key = spec.get("env_key", "")
        out.append({
            "name": name,
            "label": spec.get("label", name),
            "base_url": spec["base_url"],
            "model": spec["model"],
            "env_key": env_key,
            "has_env_key": bool(env_key and os.environ.get(env_key)),
            "key_url": spec.get("key_url", ""),
        })
    return out


@dataclasses.dataclass
class DesktopApiProvider:
    name: str
    label: str
    wire: str
    base_url: str
    env_key: str
    models: dict = dataclasses.field(default_factory=dict)
    default_model: str = ""
    signup: str = ""
    explicit_key: str = ""

    def key(self) -> str | None:
        return self.explicit_key or os.environ.get(self.env_key) or None

    def available(self) -> bool:
        return bool(self.key())


def resolve_desktop_provider(
    api_mod,
    entry_name: str,
    *,
    user_key: str = "",
    models_file: Path | None = None,
):
    """Resolve an entry from ``desktop_api_models.json`` (or built-in ``api.PROVIDERS['deepseek']``)
    into ``(provider, wire_model_id, extra_body, helper_extra_body, timeout_s)``."""
    path = Path(models_file or DESKTOP_MODELS_FILE)
    doc = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"models": {}}
    models = doc.get("models") or {}
    if entry_name not in models:
        raise ValueError(f"Unknown model entry {entry_name!r}; available: {sorted(models)}")
    spec = models[entry_name]
    prov = DesktopApiProvider(
        name=entry_name,
        label=spec.get("label") or entry_name,
        wire="openai",
        base_url=spec["base_url"],
        env_key=spec.get("env_key") or "DEEPSEEK_API_KEY",
        models={entry_name: spec["model"], spec["model"]: spec["model"]},
        default_model=spec["model"],
        signup=spec.get("key_url") or "",
        explicit_key=(user_key or "").strip(),
    )
    return (
        prov,
        spec["model"],
        dict(spec.get("extra_body") or {}),
        dict(spec.get("helper_extra_body") or {}),
        int(spec.get("timeout_s") or getattr(api_mod, "TIMEOUT", 300)),
    )


def _atomic_write_json(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-sess-", suffix=".json")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


class DesktopAgentSession:
    """Context manager wrapping one Desktop chat turn with StateMem / KIMem + clean hook restoration."""

    def __init__(
        self,
        api_mod,
        session_dir: Path | str,
        *,
        session_id: str | None = None,
        policy: str = "statemem",
        conversation_id: str = "",
        extra_body: dict | None = None,
        helper_extra_body: dict | None = None,
        drop_thinking: bool | None = None,
        timeout_s: int | None = None,
    ):
        self.api = api_mod
        self.session_dir = Path(session_dir)
        self.session_dir.mkdir(parents=True, exist_ok=True)
        self.policy = context.make_policy(policy)
        self.conversation_id = conversation_id
        self.extra_body = dict(extra_body or {})
        self.helper_extra_body = dict(helper_extra_body or {})
        self.drop_thinking = bool(self.extra_body or self.helper_extra_body) if drop_thinking is None else drop_thinking
        self.timeout_s = timeout_s

        safe_sid = "".join(c for c in (session_id or "") if c.isalnum() or c in "-_")[:80]
        self.session_path = self.session_dir / f"{safe_sid}.json" if safe_sid else None
        loaded = None
        if self.session_path and self.session_path.is_file():
            loaded = json.loads(self.session_path.read_text(encoding="utf-8"))
            if loaded.get("conversation_id") and conversation_id and loaded["conversation_id"] != conversation_id:
                raise ValueError(f"Session {safe_sid!r} belongs to another conversation")
        if loaded is None:
            self.session_id = safe_sid or str(uuid.uuid4())
            self.session_path = self.session_dir / f"{self.session_id}.json"
            self.doc = {
                "conversation_id": conversation_id,
                "created_at": time.time(),
                "history": [],
                "user_texts": [],
                "raw_messages": [],
                "policy_state": {},
                "policies": [],
            }
        else:
            self.session_id = safe_sid
            self.doc = loaded

        self._saved_hooks: tuple | None = None
        self._turn_hooks: dict | None = None
        self._recorder: context.Recorder | None = None
        self._policy_state: dict = {}

    def _configured(self, base_post):
        """``base_post`` with the catalog entry's extra_body (agent calls) / helper_extra_body
        (memory helper calls) merged in, and thinking fields dropped when asked."""
        if not (self.extra_body or self.helper_extra_body or self.drop_thinking):
            return base_post
        extra = self.extra_body
        helper = self.helper_extra_body
        strip = self.drop_thinking

        def _configured_post(url, headers, payload, *, provider, **extra_kw):
            fields = extra if "tools" in payload else helper
            merged = {**payload, **fields}
            return base_post(url, headers, _drop_thinking(merged) if strip else merged,
                             provider=provider, **extra_kw)

        return _configured_post

    def __enter__(self) -> "DesktopAgentSession":
        # Desktop (kiss_cli.api.TURN_HOOKS): the hooks travel with this session's own api.run call,
        # so turns running at the same time in one long-lived process never see each other's
        # recorder. Otherwise (the web's one-process-per-turn engine) the module is patched and
        # restored on exit, as before.
        per_turn = bool(getattr(self.api, "TURN_HOOKS", False))
        if not per_turn:
            self._saved_hooks = (
                self.api._openai_turn,
                self.api._post,
                self.api.execute_tool,
                self.api.TIMEOUT,
            )
            if self.timeout_s:
                self.api.TIMEOUT = int(self.timeout_s)
            self.api._post = self._configured(self.api._post)

        turn_no = len(self.doc.get("user_texts", [])) + 1
        engine_hist = self.doc.get("history", []) if self.policy.uses_engine_history else []
        self._recorder = context.Recorder(
            self.policy,
            self.session_dir / self.session_id,
            prior=self.doc.get("raw_messages", []),
            turn_id=f"{self.session_id}:{turn_no}",
            engine_history_messages=sum(1 for m in engine_hist if str(m.get("text", ""))[:HISTORY_CHARS]),
        )
        self._policy_state = copy.deepcopy(self.doc.get("policy_state", {}).get(self.policy.name, {}))
        self._recorder.bind(self._policy_state)
        if per_turn:
            self._turn_hooks = {
                "post": self._recorder.post(self._configured(self.api._post)),
                "openai_turn": self._recorder.openai_turn(self.api._openai_turn),
                "execute_tool": self._recorder.execute_tool(self.api.execute_tool, self.api.ToolError),
            }
            if self.timeout_s:
                self._turn_hooks["timeout"] = int(self.timeout_s)
            return self
        self.api._openai_turn = self._recorder.openai_turn(self.api._openai_turn)
        self.api._post = self._recorder.post(self.api._post)
        self.api.execute_tool = self._recorder.execute_tool(self.api.execute_tool, self.api.ToolError)
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self._turn_hooks = None
        if self._saved_hooks is not None:
            (
                self.api._openai_turn,
                self.api._post,
                self.api.execute_tool,
                self.api.TIMEOUT,
            ) = self._saved_hooks
            self._saved_hooks = None

    def run(
        self,
        prov,
        ki,
        cfg,
        system: str,
        prompt: str,
        *,
        user_text: str | None = None,
        **kw,
    ) -> Iterator[str]:
        """Stream chunks for one turn (SSE live tokens + tool markers) and persist memory state on success."""
        assert self._recorder is not None, "Use DesktopAgentSession as a `with` context manager"
        self.doc.setdefault("user_texts", []).append(user_text if user_text is not None else prompt)
        _atomic_write_json(self.session_path, self.doc)

        engine_hist = self.doc.get("history", []) if self.policy.uses_engine_history else []
        kw.setdefault("history", engine_hist)
        if self._turn_hooks is not None:
            kw["turn_hooks"] = self._turn_hooks

        # If caller supplied no flow object, attach a tiny tracker so we know whether the provider finished
        flow = kw.get("flow")
        tracker = None
        if flow is None:
            class _Tracker:
                provider_succeeded = False
            tracker = _Tracker()

        final_parts: list[str] = []
        for piece in self.api.run(prov, ki, cfg, system, prompt, **kw):
            if not (piece.startswith("\n[[GEOF_TOOL:") and piece.endswith("]]\n")):
                final_parts.append(piece)
            yield piece

        reply = "".join(final_parts)
        # Desktop's api.run sets flow.provider_succeeded; a flow object without it (or no flow)
        # falls back to the reply itself
        succeeded = getattr(flow, "provider_succeeded", None) if flow is not None else None
        ok = bool(succeeded) if succeeded is not None else (
            bool(reply.strip()) and not reply.lstrip().startswith(f"[{prov.label} failed:")
        )
        if ok:
            self.doc.setdefault("history", []).extend([
                {"role": "user", "text": prompt[-HISTORY_CHARS:]},
                {"role": "assistant", "text": reply},
            ])
            turn_msgs = self._recorder.turn_messages(reply)
            if user_text and turn_msgs and turn_msgs[0].get("role") == "user":
                turn_msgs[0]["user_text"] = user_text
            self.doc.setdefault("raw_messages", []).extend(turn_msgs)
            self.doc.setdefault("policy_state", {})[self.policy.name] = self._policy_state
            self.doc.setdefault("policies", []).append(self.policy.name)
            self.doc["updated_at"] = time.time()
            _atomic_write_json(self.session_path, self.doc)
            self._recorder.end_turn(self.doc["raw_messages"])
            self.doc["updated_at"] = time.time()
            _atomic_write_json(self.session_path, self.doc)
