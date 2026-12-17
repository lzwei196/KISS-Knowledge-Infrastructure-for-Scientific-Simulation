"""Portable GeoForge API-agent runtime for Desktop (Windows/macOS/Linux) and standalone Python callers.

Unlike ``agent.py`` (which is the web server's headless CLI / RPC daemon wired to Linux bubblewrap
and server SQLite hooks via ``gate.py`` / ``server_tools.py``), this module has ZERO server paths or OS-specific
dependencies and safely unwraps ``kiss_cli.api`` after each turn so long-lived Desktop GUI processes can run
many turns in one Python process.

Features shared with Web:
  - Live SSE token & reasoning streaming + per-host HTTP/HTTPS keep-alive connection reuse (in ``kiss_cli.api``)
  - Parallel read-only tool batches (up to 4 concurrent workers)
  - Pi-style provider ``compat`` quirk flags + dynamic ``thinking_level_map`` (`off`/`low`/`medium`/`high`)
  - Isolated read-only ``delegate_scout`` subagent (automatically uses fast non-thinking ``scout_model``)
  - Live ``on_tool_progress`` / ``on_tool_result`` / ``on_subagent_event`` callbacks + mid-turn ``steer()`` / ``abort()``
  - Memory policies: ``statemem`` (default), ``kimem_v_three`` (KIMem 0.3.2), ``engine_default``, ``raw_append``
  - Portable multi-vendor OpenAI-compatible model catalog (``desktop_api_models.json``)
"""
from __future__ import annotations

import copy
import dataclasses
import json
import os
import queue
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Callable, Iterator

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


def _prepare_messages_thinking(payload: dict, compat: dict, *, keep_for_call: bool, strip_default: bool) -> dict:
    if keep_for_call and compat.get("requiresReasoningContentOnAssistantMessages"):
        msgs = payload.get("messages")
        if not isinstance(msgs, list):
            return payload
        out_msgs = []
        for m in msgs:
            if not isinstance(m, dict):
                out_msgs.append(m)
                continue
            if m.get("role") == "assistant" and m.get("tool_calls"):
                rc = m.get("reasoning_content")
                if not isinstance(rc, str):
                    rc = m.get("reasoning") if isinstance(m.get("reasoning"), str) else ""
                cleaned = {k: v for k, v in m.items() if k != "reasoning"}
                cleaned["reasoning_content"] = rc
                out_msgs.append(cleaned)
            elif "reasoning" in m and "reasoning_content" not in m:
                cleaned = {k: v for k, v in m.items() if k != "reasoning"}
                cleaned["reasoning_content"] = m["reasoning"]
                out_msgs.append(cleaned)
            else:
                out_msgs.append(m)
        return {**payload, "messages": out_msgs}
    return _drop_thinking(payload) if strip_default else payload


def _merge_thinking_extra(extra_body: dict | None, tmap: dict | None, thinking_level: str | None) -> dict:
    out = dict(extra_body or {})
    lvl = (thinking_level or "").strip() if isinstance(thinking_level, str) else ""
    if isinstance(tmap, dict) and lvl and lvl in tmap:
        for k, v in tmap[lvl].items():
            if v is None:
                out.pop(k, None)
            else:
                out[k] = v
    return out


def list_desktop_models(models_file: Path | None = None) -> list[dict]:
    """Return all configured OpenAI-compatible model entries for Desktop settings UI."""
    path = Path(models_file or DESKTOP_MODELS_FILE)
    doc = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for name, spec in (doc.get("models") or {}).items():
        env_key = spec.get("env_key", "")
        tmap = spec.get("thinking_level_map") or spec.get("thinkingLevelMap")
        row = {
            "name": name,
            "label": spec.get("label", name),
            "base_url": spec["base_url"],
            "model": spec["model"],
            "env_key": env_key,
            "has_env_key": bool(env_key and os.environ.get(env_key)),
            "key_url": spec.get("key_url", ""),
        }
        if isinstance(tmap, dict) and tmap:
            row["thinking_levels"] = list(tmap)
            row["default_thinking_level"] = (
                spec.get("default_thinking_level")
                or spec.get("defaultThinkingLevel")
                or next(iter(tmap))
            )
        if spec.get("scout_model"):
            row["scout_model"] = spec["scout_model"]
        out.append(row)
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
    compat: dict = dataclasses.field(default_factory=dict)
    scout_model: str = ""

    def key(self) -> str | None:
        return self.explicit_key or os.environ.get(self.env_key) or None

    def available(self) -> bool:
        return bool(self.key())


def resolve_desktop_provider(
    api_mod,
    entry_name: str,
    *,
    user_key: str = "",
    thinking_level: str | None = None,
    models_file: Path | None = None,
):
    """Resolve an entry from ``desktop_api_models.json`` into
    ``(provider, wire_model_id, extra_body, helper_extra_body, timeout_s)``."""
    path = Path(models_file or DESKTOP_MODELS_FILE)
    doc = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"models": {}}
    models = doc.get("models") or {}
    if entry_name not in models:
        raise ValueError(f"Unknown model entry {entry_name!r}; available: {sorted(models)}")
    spec = models[entry_name]
    tmap = spec.get("thinking_level_map") or spec.get("thinkingLevelMap")
    extra = _merge_thinking_extra(spec.get("extra_body"), tmap, thinking_level)
    scout_m = str(spec.get("scout_model") or "")
    model_map = {entry_name: spec["model"], spec["model"]: spec["model"]}
    if scout_m:
        model_map[scout_m] = scout_m
    prov = DesktopApiProvider(
        name=entry_name,
        label=spec.get("label") or entry_name,
        wire="openai",
        base_url=spec["base_url"],
        env_key=spec.get("env_key") or "DEEPSEEK_API_KEY",
        models=model_map,
        default_model=spec["model"],
        signup=spec.get("key_url") or "",
        explicit_key=(user_key or "").strip(),
        compat=dict(spec.get("compat") or {}),
        scout_model=scout_m,
    )
    return (
        prov,
        spec["model"],
        extra,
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
        compat: dict | None = None,
        scout_model: str | None = None,
        drop_thinking: bool | None = None,
        timeout_s: int | None = None,
        on_tool_progress: Callable[[str, str, str], None] | None = None,
        on_tool_result: Callable[[str, str, str, bool], None] | None = None,
        on_subagent_event: Callable[[str, str, str], None] | None = None,
    ):
        self.api = api_mod
        self.session_dir = Path(session_dir)
        self.session_dir.mkdir(parents=True, exist_ok=True)
        self.policy = context.make_policy(policy)
        self.conversation_id = conversation_id
        self.extra_body = dict(extra_body or {})
        self.helper_extra_body = dict(helper_extra_body or {})
        self.compat = dict(compat or {})
        self.scout_model = scout_model
        self.drop_thinking = bool(self.extra_body or self.helper_extra_body) if drop_thinking is None else drop_thinking
        self.timeout_s = timeout_s
        self.on_tool_progress = on_tool_progress
        self.on_tool_result = on_tool_result
        self.on_subagent_event = on_subagent_event
        self.steer_queue: "queue.Queue[str]" = queue.Queue()
        self.follow_up_queue: "queue.Queue[str]" = queue.Queue()
        self.abort_event = threading.Event()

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
        self._recorder: context.Recorder | None = None
        self._policy_state: dict = {}

    def steer(self, message: str) -> None:
        """Inject a mid-turn steering message right after the current tool batch completes."""
        if message and message.strip():
            self.steer_queue.put(message.strip())

    def follow_up(self, message: str) -> None:
        """Queue a follow-up message to run automatically before ending the turn."""
        if message and message.strip():
            self.follow_up_queue.put(message.strip())

    def abort(self) -> None:
        """Abort the active turn cleanly without corrupting saved session state."""
        self.abort_event.set()

    def __enter__(self) -> "DesktopAgentSession":
        self._saved_hooks = (
            self.api._openai_turn,
            self.api._post,
            self.api.execute_tool,
            self.api.TIMEOUT,
            getattr(self.api, "_COMPAT", None),
            getattr(self.api, "_TOOL_PROGRESS_SINK", None),
            getattr(self.api, "_TOOL_RESULT_SINK", None),
            getattr(self.api, "_SUBAGENT_EVENT_SINK", None),
        )
        if self.timeout_s:
            self.api.TIMEOUT = int(self.timeout_s)
        if hasattr(self.api, "_COMPAT"):
            self.api._COMPAT = dict(self.compat)
        if hasattr(self.api, "_TOOL_PROGRESS_SINK") and self.on_tool_progress is not None:
            self.api._TOOL_PROGRESS_SINK = self.on_tool_progress
        if hasattr(self.api, "_TOOL_RESULT_SINK") and self.on_tool_result is not None:
            self.api._TOOL_RESULT_SINK = self.on_tool_result
        if hasattr(self.api, "_SUBAGENT_EVENT_SINK") and self.on_subagent_event is not None:
            self.api._SUBAGENT_EVENT_SINK = self.on_subagent_event

        if self.extra_body or self.helper_extra_body or self.drop_thinking or self.compat:
            base_post = self.api._post
            extra = self.extra_body
            helper = self.helper_extra_body
            strip = self.drop_thinking
            in_sub = getattr(self.api, "in_subagent", lambda: False)

            def _configured_post(url, headers, payload, *, provider, **extra_kw):
                is_main_tool_call = ("tools" in payload) and not in_sub()
                fields = extra if is_main_tool_call else helper
                merged = _prepare_messages_thinking(
                    {**payload, **fields}, self.compat,
                    keep_for_call=is_main_tool_call, strip_default=strip,
                )
                return base_post(url, headers, merged, provider=provider, **extra_kw)

            self.api._post = _configured_post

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
        self.api._openai_turn = self._recorder.openai_turn(self.api._openai_turn)
        self.api._post = self._recorder.post(self.api._post)
        self.api.execute_tool = self._recorder.execute_tool(self.api.execute_tool, self.api.ToolError)
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._saved_hooks is not None:
            (
                self.api._openai_turn,
                self.api._post,
                self.api.execute_tool,
                self.api.TIMEOUT,
                old_compat,
                old_prog,
                old_res,
                old_sub,
            ) = self._saved_hooks
            if hasattr(self.api, "_COMPAT"):
                self.api._COMPAT = old_compat or {}
            if hasattr(self.api, "_TOOL_PROGRESS_SINK"):
                self.api._TOOL_PROGRESS_SINK = old_prog
            if hasattr(self.api, "_TOOL_RESULT_SINK"):
                self.api._TOOL_RESULT_SINK = old_res
            if hasattr(self.api, "_SUBAGENT_EVENT_SINK"):
                self.api._SUBAGENT_EVENT_SINK = old_sub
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
        # Inherit provider compat / scout_model automatically if resolve_desktop_provider built prov
        if not self.compat and getattr(prov, "compat", None) and hasattr(self.api, "_COMPAT"):
            self.compat = dict(prov.compat)
            self.api._COMPAT = dict(prov.compat)
        effective_scout = self.scout_model or getattr(prov, "scout_model", None) or None

        self.doc.setdefault("user_texts", []).append(user_text if user_text is not None else prompt)
        _atomic_write_json(self.session_path, self.doc)

        engine_hist = self.doc.get("history", []) if self.policy.uses_engine_history else []
        kw.setdefault("history", engine_hist)
        # Forward optional Pi-inspired kwargs only if the underlying kiss_cli.api.run accepts **kw
        import inspect as _inspect
        run_sig = _inspect.signature(getattr(self.api, "_run", self.api.run))
        if "steer_queue" in run_sig.parameters:
            kw.setdefault("steer_queue", self.steer_queue)
            kw.setdefault("follow_up_queue", self.follow_up_queue)
            kw.setdefault("abort_event", self.abort_event)
            if effective_scout:
                kw.setdefault("scout_model", effective_scout)

        flow = kw.get("flow")
        final_parts: list[str] = []
        for piece in self.api.run(prov, ki, cfg, system, prompt, **kw):
            if not (piece.startswith("\n[[GEOF_TOOL:") and piece.endswith("]]\n")):
                final_parts.append(piece)
            yield piece

        reply = "".join(final_parts)
        ok = bool(flow.provider_succeeded) if flow is not None else (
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
