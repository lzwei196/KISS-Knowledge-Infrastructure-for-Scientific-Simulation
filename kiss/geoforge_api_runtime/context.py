"""Memory (context) handling for the API agent: one ContextPolicy slot + raw logs.

The memory-methods study (Memory_Methods_Test_Plan.md) runs every method inside the
SAME loop, with everything but the memory policy held constant. This module is the
one place a method plugs in, and the one place the evidence is recorded.

How it attaches without editing the vendored engine (kiss_cli/api.py):
  * ``api._openai_turn`` is called once per model call with the engine's message list.
    ``Recorder.openai_turn`` hands that list (plus the earlier turns' raw messages) to
    the policy and sends what the policy returns. The engine's own list is never
    changed, so the raw history stays complete.
  * ``api._post`` returns the provider's JSON, which carries ``usage`` (DeepSeek adds
    prompt_cache_hit_tokens / prompt_cache_miss_tokens). ``Recorder.post`` logs it.
  * ``api.execute_tool`` runs one tool. ``Recorder.execute_tool`` logs the call and the
    full raw output, before any policy sees it.

Logs (JSON lines, outside the chat workspace so the agent cannot read them back):
  <session dir>/calls.jsonl   one row per model call
  <session dir>/steps.jsonl   one row per tool step
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Callable

# ----------------------------------------------------------------------------- policies


class ContextPolicy:
    """What the model sees on each call.

    ``prepare(prior, current)`` gets the earlier turns' raw messages (OpenAI wire,
    oldest first) and this turn's messages so far (the engine's list: the user task,
    the assistant tool calls and the tool results), and returns the messages to send
    after the system prompt, plus a small dict saying what it did (logged). If the first
    returned message has role "system", its text is added to the end of the agent's system
    prompt for that call (A7's state block); the agent's own system prompt is never replaced.

    ``uses_engine_history`` says whether the engine should also put its own text-only
    history of earlier turns into ``current`` (True only for the engine's default).
    """

    name = "base"
    uses_engine_history = False
    #: set by Recorder.bind: llm(system, user) -> text (a logged call to the agent's own model;
    #: system=None sends the user message alone),
    #: and state (a dict saved with the session, for policies that keep summaries etc.)
    llm = None
    state: dict = {}

    def prepare(self, prior: list[dict], current: list[dict]) -> tuple[list[dict], dict]:
        raise NotImplementedError

    def end_turn(self, messages: list[dict]) -> dict:
        """Called once when a turn has FINISHED, with every finished turn's raw messages (this one
        included), before the policy state is committed. Returns what it did (logged)."""
        return {}

    def carry_over(self) -> str:
        """What this method itself keeps as memory when a NEW session starts (the study's session
        break): its latest summary / state, as text. Raw-history methods keep nothing."""
        return ""


class EngineDefault(ContextPolicy):
    """GeoForge Desktop as shipped: earlier turns reach the model only as plain text
    (user message, final reply, each cut to 8000 characters by the engine); inside a
    turn every tool call and result is resent in full."""

    name = "engine_default"
    uses_engine_history = True

    def prepare(self, prior, current):
        return current, {"kept": len(current)}


#: OpenAI chat-message fields a provider accepts as input. A provider's reply can carry more
#: (DeepSeek's reasoning_content, which its API rejects when sent back in a later request).
WIRE_FIELDS = ("role", "content", "tool_calls", "tool_call_id", "name")


def wire(message: dict) -> dict:
    return {k: v for k, v in message.items() if k in WIRE_FIELDS}


class RawAppend(ContextPolicy):
    """Full raw history every call: every earlier turn's messages, tool calls and tool
    outputs included, then this turn's. Earlier turns are sent as their wire fields only
    (the stored record keeps everything)."""

    name = "raw_append"

    def prepare(self, prior, current):
        return [*(wire(m) for m in prior), *current], {"kept": len(prior) + len(current)}


POLICIES: dict[str, Callable[[], ContextPolicy]] = {
    EngineDefault.name: EngineDefault,
    RawAppend.name: RawAppend,
}


def make_policy(name: str) -> ContextPolicy:
    try:
        return POLICIES[name]()
    except KeyError:
        raise SystemExit(f"unknown context policy {name!r}; choose from {sorted(POLICIES)}") from None


# ----------------------------------------------------------------------------- recorder


def _chars(messages: list[dict]) -> int:
    return len(json.dumps(messages, ensure_ascii=False))


def _system_tokens(system, tools) -> int | None:
    """kimem 0.3.1: the real size of the system prompt + tool schemas sent with each call (chars / 3, as kimem
    counts); None when neither is given (kimem then uses its 15 000 guess)."""
    n = len(system or "") + (len(json.dumps(tools, ensure_ascii=False)) if tools else 0)
    return round(n / 3.0) or None


#: Wordings of refusals the ENGINE raises itself from the server gate's answers (these
#: reach the log without the gate's own marker).
_REFUSAL_MARKS = ("blocked by the server", "is not allowed in state", "cannot be used:",
                  "is not available here", "not available in the web chat",
                  "is not allowed by the server", "the server's tool rules could not be read",
                  "a server rule check failed", "accepts http(s) URLs only", "bad filename",
                  "download exceeds", "download took longer than")


def _in_subagent() -> bool:
    try:
        from kiss_cli import api as _api
        return _api.in_subagent()
    except Exception:
        return False


class Recorder:
    """Applies the policy to each model call and writes the per-call / per-step logs."""

    def __init__(self, policy: ContextPolicy, log_dir: Path, prior: list[dict], turn_id: str,
                 engine_history_messages: int = 0, prepare_fallback: bool | None = None):
        self.policy = policy
        # kimem 0.3.1: when the policy's prepare fails, "fail" the turn (default, as the study runs) or send the
        # last good note + this turn's messages. Off unless asked (argument, or env KIMEM_PREPARE_FALLBACK=1).
        if prepare_fallback is None:
            prepare_fallback = os.environ.get("KIMEM_PREPARE_FALLBACK", "") in ("1", "fallback")
        self.prepare_fallback = prepare_fallback
        # Under engine_default the engine's list starts with its own text copies of earlier
        # turns; they are not this turn's record (prior already holds the real ones).
        self.skip = engine_history_messages
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.prior = list(prior)
        self.turn_id = turn_id
        self.call_no = 0
        self.step_no = 0
        self._lock = threading.Lock()
        self._failed_steps: set[bytes] = set()
        self.last_current: list[dict] = []
        self._pending: dict = {}
        self._provider = None
        self._post_original = None

    def _write(self, name: str, row: dict) -> None:
        with self._lock:
            with (self.log_dir / name).open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    def bind(self, state: dict) -> None:
        """Give the policy its saved state and a logged way to call the agent's own model."""
        self.policy.state = state
        self.policy.llm = self.summarize

    def summarize(self, system: str | None, user: str, allow_empty: bool = False, **options) -> str:
        """One extra call to the same provider/model the agent uses (the plan: summaries use
        the agent's model). For DeepSeek's own reasoner endpoint, non-tool helper/encoder calls
        use deepseek-chat (matching Bailian's helper_extra_body thinking=false) to avoid 30s
        chain-of-thought overhead on JSON state updates."""
        if not self._provider:
            raise RuntimeError("no model call has been made yet in this turn")
        prov, model, key = self._provider
        helper_model = (
            "deepseek-chat"
            if model == "deepseek-reasoner" and getattr(prov, "base_url", "") == "https://api.deepseek.com/chat/completions"
            else model
        )
        started = time.time()
        row = {"turn": self.turn_id, "before_call": self.call_no, "policy": self.policy.name,
               "policy_call": True, "model": helper_model, "chars_sent": len(system or "") + len(user),
               "options": options, "ok": False}
        try:
            data = self._post_original(
                prov.base_url, {"Authorization": f"Bearer {key}"},
                {"model": helper_model, "messages": ([{"role": "system", "content": system}] if system else [])
                                                     + [{"role": "user", "content": user}], **options},
                provider=f"api:{getattr(prov, 'name', 'openai')}")
            row["usage"] = (data or {}).get("usage") or {}
            choice = ((data or {}).get("choices") or [{}])[0].get("message") or {}
            text = choice.get("content") or ""
            if not text.strip() and not allow_empty:
                raise RuntimeError("the summary call returned no text")
            row["ok"] = True
            return text
        except Exception as e:
            row["error"] = f"{type(e).__name__}: {e}"[:500]
            raise
        finally:
            row["seconds"] = round(time.time() - started, 3)
            self._write("calls.jsonl", row)

    # --- wraps api._openai_turn
    def openai_turn(self, original):
        def turn(prov, model, system, messages, tools, key, *extra_a, **extra_kw):
            if _in_subagent():
                started = time.time()
                ok = False
                err_txt = ""
                try:
                    res = original(prov, model, system, messages, tools, key, *extra_a, **extra_kw)
                    ok = True
                    return res
                except Exception as e:
                    err_txt = f"{type(e).__name__}: {e}"[:500]
                    raise
                finally:
                    srow = {
                        "turn": self.turn_id,
                        "subagent": "delegate_scout",
                        "policy": self.policy.name,
                        "model": model,
                        "messages_sent": len(messages) + 1,
                        "chars_sent": _chars(messages) + len(system or ""),
                        "ok": ok,
                        "seconds": round(time.time() - started, 3),
                    }
                    if err_txt:
                        srow["error"] = err_txt
                    self._write("calls.jsonl", srow)
            self._provider = (prov, model, key)
            self.call_no += 1
            self.last_current = messages
            try:
                if hasattr(self.policy, "set_model"):   # kimem 0.3.1: limits from the model's window
                    self.policy.set_model(model, system_tokens=_system_tokens(system, tools))
                sent, info = self.policy.prepare(self.prior, messages)
            except Exception as e:
                # a policy failure (incl. a failed summary call) fails the turn; log it as such
                self._write("calls.jsonl", {"turn": self.turn_id, "call": self.call_no,
                                            "policy": self.policy.name, "model": model,
                                            "policy_error": f"{type(e).__name__}: {e}"[:500]})
                self._pending = {}
                if not self.prepare_fallback:
                    raise
                # fallback: the last good note the policy built + the messages after its last compaction (the raw
                # view the policy would have sent without shortening); with no note, all messages
                st = self.policy.state if isinstance(self.policy.state, dict) else {}
                carry = str(st.get("carry") or "")
                cut = carry.rfind("\nkimem-state: ")        # the state is the carry's last line (review r1 F7)
                note = st.get("note") or (carry[:cut] if cut >= 0 else carry).strip()
                start = int(st.get("checkpoint") or 0) if note else 0
                out = getattr(self.policy, "outgoing", None)     # kimem 0.3.2: the state line stays hidden
                rest = [out(wire(m)) if out else wire(m) for m in [*self.prior, *messages][start:]]
                sent = [{"role": "system", "content": note}, *rest] if note else rest
                info = {"prepare_fallback": True, "with_note": bool(note),
                        "policy_error": f"{type(e).__name__}: {e}"[:500]}
            base_system = system
            if sent and sent[0].get("role") == "system":
                system = f"{system}\n\n{sent[0].get('content') or ''}"
                sent = sent[1:]
            self._pending = {
                "turn": self.turn_id, "call": self.call_no, "policy": self.policy.name,
                "policy_info": info, "model": model,
                "messages_sent": len(sent) + 1, "chars_sent": _chars(sent) + len(system),
                "messages_full": len(self.prior) + len(messages) - self.skip + 1,
                "chars_full": _chars(self.prior) + _chars(messages[self.skip:]) + len(base_system),
            }
            started = time.time()
            try:
                return original(prov, model, system, sent, tools, key, *extra_a, **extra_kw)
            finally:
                row = dict(self._pending, seconds=round(time.time() - started, 3))
                self._write("calls.jsonl", row)
                self._pending = {}
        return turn

    # --- wraps api._post (the provider's JSON reply carries `usage`)
    def post(self, original):
        self._post_original = original
        def post(url, headers, payload, *, provider, **extra_kw):
            data = original(url, headers, payload, provider=provider, **extra_kw)
            if not _in_subagent() and self._pending and isinstance(data, dict):     # only inside an agent model call
                usage = data.get("usage") or {}
                self._pending["usage"] = usage
                choices = data.get("choices")
                if isinstance(choices, list) and choices and isinstance(choices[0], dict):
                    self._pending["finish_reason"] = choices[0].get("finish_reason")
                    message = choices[0].get("message")
                    calls = message.get("tool_calls") if isinstance(message, dict) else None
                    self._pending["tool_calls"] = len(calls) if isinstance(calls, list) else 0
            return data
        return post

    def _repeat_hint(self, name, args, output):
        signature = json.dumps([name, args, output], sort_keys=True, ensure_ascii=True)
        digest = hashlib.sha256(signature.encode()).digest()
        with self._lock:
            if digest in self._failed_steps:
                return "\nThe same call returned this error earlier in this turn. Check the input or use the diagnostic output before retrying."
            self._failed_steps.add(digest)
        return ""

    # --- wraps api.execute_tool
    def execute_tool(self, original, tool_error):
        def execute(name, args, *a, **kw):
            with self._lock:
                self.step_no += 1
                step_no = self.step_no
                call_no = self.call_no
            started = time.time()
            row = {"turn": self.turn_id, "step": step_no, "after_call": call_no,
                   "tool": name, "args": args}
            if _in_subagent():
                row["subagent"] = "delegate_scout"
            try:
                out = original(name, args, *a, **kw)
                row.update(ok=True, output=out)
                if name in {"run_project_script", "run_server_script", "run_ki_tool", "ki_digest"}:
                    status = re.match(r"^exit_code=(-?\d+)(?:\n|$)", out)
                    if status:
                        code = int(status[1])
                        row.update(exit_code=code, ok=code == 0, blocked=False)
                        if code:
                            return out + self._repeat_hint(name, args, out)
                return out
            except tool_error as e:
                row.update(ok=False, output=f"ERROR: {e}",
                           blocked=getattr(e, "server_refusal", False)
                           or any(m in str(e) for m in _REFUSAL_MARKS))
                if not row["blocked"]:
                    hint = self._repeat_hint(name, args, str(e))
                    if hint:
                        raise tool_error(str(e) + hint) from None
                raise
            except BaseException as e:      # a crash or a stop: still a status in the log
                row.update(ok=False, blocked=False, output=f"{type(e).__name__}: {e}")
                raise
            finally:
                row["seconds"] = round(time.time() - started, 3)
                self._write("steps.jsonl", row)
        return execute

    def end_turn(self, messages: list[dict]) -> None:
        """Run the policy's end-of-turn step; a failure there is logged and never fails the
        finished turn (the policy keeps what it had)."""
        row = {"turn": self.turn_id, "policy": self.policy.name, "end_turn": True}
        try:
            info = self.policy.end_turn(messages)
            if not info:
                return                      # nothing done (every arm but A7): no row
            row["policy_info"] = info
        except Exception as e:  # noqa: BLE001
            row["policy_error"] = f"{type(e).__name__}: {e}"[:500]
        self._write("calls.jsonl", row)

    def turn_messages(self, final_reply: str) -> list[dict]:
        """This turn's raw messages for the next turn's `prior`: the engine's list plus the
        final reply (the engine returns that reply without appending it)."""
        msgs = list(self.last_current[self.skip:])
        if final_reply:
            msgs.append({"role": "assistant", "content": final_reply})
        return msgs
