"""Fair-carry variants of the four summary arms (owner OK 2026-11-08; review 11-07 F1).

Inside a chat each variant runs EXACTLY its original arm's code (same class, same prompts, same triggers, same
settings): only `name` and `carry_over` differ. The policy state is saved under the variant's own name. One
known difference the agent can see: the project name holds the arm name (web_runner.py:801), so "fair" is in
the project path (review F4, blinding, open for the owner).

Why (root cause, study/fair_carry_build/ROOT_CAUSE.md): our port keeps the user's messages word for word
inside a chat (ADAPTATIONS in memory_methods.py), but the carry stub we wrote for the study's session break
sends ONLY the latest summary. So every user message the method's own view still held at the end of chat 1
is lost at the break, which no published method does on its own (none of them has a session break).

The fair carry = what the method's OWN view of the next call would show at the end of chat 1, in the view's
order: its own summary text, the user messages it still shows word for word, and (v2, owner 2026-11-09) the
agent's own text it still shows (assistant message text; not its tool calls, not tool output), with the
server's hc_event bookkeeping blocks stripped as the server strips them from the reply the user sees (owner
2026-11-09, review f06 #1: the agent text the USER saw):
  fair_llm_summary, fair_hybrid (SummarizeEveryNTurns): ALL checkpoints (every call shows all of them, except
      that with static checkpointing (hybrid) the call that MAKES one shows only the newest; the old stub sent
      only the latest), all user messages (they are never summarised or dropped in the view), and the agent
      text of every assistant message not inside a summarised block of turns (final replies are never in a
      block: a block is assistant-with-tool-calls + its tool results);
  fair_condenser (OpenHands): the user and agent messages OpenHands has not forgotten (the protected first message
      and the ones after the latest condensation); messages it condensed away stay lost (that is the method);
  fair_acon: the task (first user message), the newest user message, and the user and agent messages after
      ACON's latest reset cut; messages before the cut are only in ACON's summary (that is the method).
"User words" = the user's own text (raw message `user_text`; else its content), the engine's retry notes left
out, as every arm does. The server's run-approval phrases are replaced in the WHOLE carry (summaries too), as
kimem does with its whole note (kimem.render.no_gate_phrase: a pasted «start simulation» in a NEW chat would
approve a run; the old arms sent it in 14 of 24 carries). User and agent words are not clipped (the view held them
whole). NOT carried: tool calls (their names and arguments) and tool output, which the view also held (the
observations are large; masking / ACON refine them). So a fact that only a tool output held can still be lost
by our stub. An assistant message with no text (tool calls only) adds nothing.

One session break only: if any user message of chat 1 holds a carried block, a fair arm refuses (the block and the
user's break text cannot be told apart, and the block is not the user's words).
A fair arm needs chat 1's saved history: carry_over() without it raises (web_runner falls back to carry_over()
on TypeError, and runner.py never passes the history; neither may silently send the old carry).
"""
from __future__ import annotations

import re

import context
import memory_methods as M
from kimem.render import no_gate_phrase

# Verbatim copy of backend/services/research_regulator.py _EVENT_BLOCK + strip_events (the server's strip of the
# reply the user sees, api/chat.py:2351). Copied, not imported: the agent process must not load the server's
# services package. tests/test_fair_carry.py checks the copy against the server's own function.
_EVENT_BLOCK = re.compile(r"```hc_event\s*\n(.*?)```", re.DOTALL)


def strip_events(text: str) -> str:
    """Remove ```hc_event``` blocks from the visible message (machine bookkeeping)."""
    if not text:
        return text
    cleaned = _EVENT_BLOCK.sub("", text)
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip()

HEADER = ("What this memory method still showed at the end of the previous chat, in its own order: the "
          "user's own messages word for word ([k] user), the agent's own text as the user saw it ([agent]; its "
          "tool calls, the tool output and the server's hc_event bookkeeping blocks are left out) and the method's own summaries ([summary]). Run-approval phrases are "
          "replaced by [run approval].")
CARRIED_MARK = "[Memory carried over from the previous chat]"     # web_runner.py:923 puts it before a carried block


class NoHistory(RuntimeError):
    """A fair arm was asked for its carry without chat 1's history (not a TypeError on purpose)."""


class NestedCarry(RuntimeError):
    """A user message of chat 1 holds a carried block (a second session break): not supported. Every current
    adapter has one break (2026-11-09), so this is a guard for a future case."""


def _words(m: dict) -> str:
    t = m.get("user_text")
    return t if isinstance(t, str) else M._text(m)


def _is_user(m: dict) -> bool:
    return isinstance(m, dict) and m.get("role") == "user" and not M._text(m).startswith(M._RETRY_NOTE) \
        and not _words(m).startswith(M._RETRY_NOTE)


def _agent_text(m: dict) -> str:
    """The agent's text as the user saw it: hc_event blocks stripped (the server's own rule)."""
    return strip_events(M._text(m))


def _is_agent(m: dict) -> bool:
    """An assistant message with text left after the strip (tool calls or event blocks alone add nothing)."""
    return isinstance(m, dict) and m.get("role") == "assistant" and bool(_agent_text(m).strip())


def _need(raw):
    if raw is None:
        raise NoHistory("a fair_* arm needs chat 1's raw_messages for its carry; refusing to send the old carry")
    for m in raw:
        if _is_user(m) and CARRIED_MARK in _words(m):
            raise NestedCarry("a chat-1 user message holds a carried block; fair_* arms support one session break only")
    return raw


def render(items: list[tuple[str, str]]) -> str:
    """items: ("user", words) / ("agent", text) / ("summary", text), in the view's order. "" if nothing."""
    if not items:
        return ""
    out, k = [], 0
    for kind, text in items:
        if kind == "user":
            k += 1
            out.append(f"[{k}] user:\n{text}")
        elif kind == "agent":
            out.append(f"[agent]\n{text}")
        else:
            out.append(f"[summary]\n{text}")
    return no_gate_phrase(HEADER + "\n\n" + "\n\n".join(out))


def _user(raw, i):
    return ("user", _words(raw[i]))


def _agent(raw, i):
    return ("agent", _agent_text(raw[i]))


def _msg(raw, i):
    """The carried item of a raw message the view shows, or None (tool output, retry note, empty assistant)."""
    m = raw[i]
    if _is_user(m):
        return _user(raw, i)
    if _is_agent(m):
        return _agent(raw, i)
    return None


class _SummaryFair:
    def carry_over(self, raw_messages: list[dict] | None = None) -> str:
        """Next-call view of SummarizeEveryNTurns.prepare: each checkpoint placed before the first message of
        its block of turns (every checkpoint: with static checkpointing only the call that MAKES one shows the
        newest alone), every user message where it is (never summarised), the agent text of every assistant
        message outside the summarised blocks (the view drops exactly those blocks)."""
        raw = _need(raw_messages)
        msgs = [M.wire(m) for m in raw]
        summaries = self.state.get("summaries") or []
        turns = M._turns(msgs)
        place = {turns[s * self.n][0]: s for s in range(len(summaries))}
        drop = {j for s in range(len(summaries)) for a, b in turns[s * self.n:(s + 1) * self.n] for j in range(a, b)}
        items = []
        for i in range(len(raw)):
            if i in place:
                items.append(("summary", self._checkpoint(place[i], summaries)))
            if i not in drop and (it := _msg(raw, i)) is not None:
                items.append(it)
        return render(items)


class LLMSummaryFair(_SummaryFair, M.LLMSummary):
    name = "fair_llm_summary"


class HybridFair(_SummaryFair, M.Hybrid):
    name = "fair_hybrid"


class OpenHandsFair(M.OpenHandsCondenser):
    name = "fair_condenser"

    def carry_over(self, raw_messages: list[dict] | None = None) -> str:
        """OpenHandsCondenser.prepare's view: the items not forgotten, in order; a summary where it sits."""
        raw = _need(raw_messages)
        msgs = [M.wire(m) for m in raw]
        conds = self.state.get("condensations") or []
        items = []
        for kind, i in self._view(msgs, conds):
            if kind == "s":
                items.append(("summary", conds[i]["summary"]))
            elif (it := _msg(raw, i)) is not None:
                items.append(it)
        return render(items)


class AconFair(M.Acon):
    name = "fair_acon"

    def carry_over(self, raw_messages: list[dict] | None = None) -> str:
        """Acon.prepare's session(): the task, then its summary (inside the task message), then the newest user
        message if the summary already covers it (cut after it), then the user and agent messages at or after
        the cut, in order."""
        raw = _need(raw_messages)
        users = [i for i, m in enumerate(raw) if _is_user(m)]
        if not users:            # no task: the view is the (empty) task + summary, then every message from the cut (0)
            items = [("summary", self.state["summary"])] if self.state.get("summary") else []
            items += [it for i in range(max(self.state.get("cut", 0), 0), len(raw)) if (it := _msg(raw, i)) is not None]
            return render(items)
        first = users[0]
        last = users[-1] if users[-1] != first else None
        cut = self.state.get("cut", first + 1)
        summary = self.state.get("summary")
        items = [_user(raw, first)]
        if summary is not None:
            items.append(("summary", summary))
        if last is not None and last < cut:
            items.append(_user(raw, last))
        items += [it for i in range(max(cut, 0), len(raw)) if i != first and (it := _msg(raw, i)) is not None]
        return render(items)


FAIR = (LLMSummaryFair, HybridFair, OpenHandsFair, AconFair)
context.POLICIES.update({c.name: c for c in FAIR})
