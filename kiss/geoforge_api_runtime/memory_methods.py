"""Published memory methods, ported into the ContextPolicy slot (context.py).

Phase 1 of the owner's study (Memory_Methods_Test_Plan.md). Each arm runs with the
setting its source publishes; every change needed for GeoForge is written down below
as an ADAPTATION, as the plan requires.

  A1 sliding_window  LangGraph-style trim: newest messages up to 50% of the context
                     window; the task message always kept.
  A2 obs_masking     the-complexity-trap `LastNObservations`, n=10, polling=1
                     (config default_no_demo_N=1_M=10.yaml).
  A3 llm_summary     the-complexity-trap `SummarizeEveryNTurns`, n=21, keep_last_m_turns=10
                     (config default_no_demo_turn_summaries_same_model_N=21_M=10.yaml), the
                     default summary prompt of sweagent/agent/agents.py, same model as the agent.
  A4 hybrid          `SummarizeEveryNTurns` n=43, m=10, static checkpointing, then
                     `LastNObservations` n=10 (config ..._openhands_N=43_M=10_masking_M=10.yaml).
  A5 openhands_condenser  OpenHands software-agent-sdk `LLMSummarizingCondenser`, max_size=240,
                     keep_first=2, its own summary prompts (condenser/prompts/*.j2).
  A6 acon            microsoft/acon observation (>256 tok) + history (>4096 tok, keep last turn, reset)
                     compression with the SHIPPED AppWorld compressor prompts (the optimised
                     guidelines are not released; see class Acon).
  A7 statemem        StateMem (arXiv 2608.19652): TurnEncoder per turn, supersession, Rechecker,
                     state block + recompute guidance in the system prompt; on top of A2.

ADAPTATIONS (all arms): GeoForge histories are OpenAI chat messages across several user
turns (scripted user, plan), not SWE-agent's single task:
  * an "observation" is a tool message; user messages are the user's words, never masked;
  * a "turn" (A3/A4) is one assistant message with tool calls plus all its tool results
    (SWE-agent: one call per step);
  * user messages and the agent's final replies are not (assistant, tool) turns: they are
    kept word for word where they are (SWE-agent has none after the task prompt);
  * A2: SWE-agent never masks its first observation because that is the task prompt; here
    the task is a user message, so every tool output may be masked;
  * A3/A4 run more than one summary in a call if several are due (only after a resume); with
    static checkpointing (A4) that call shows only the newest of them (the source makes one per
    call, so each is shown once); every later call shows all of them, as in the source;
  * A1 also keeps the CURRENT request (newest user message), not only the study's task, and
    moves a cut that falls inside a tool-result group back to include the group's call;
  * A3/A4: a failed summary call fails the turn (the source raises), visibly. A5: as in OpenHands,
    the event-count condensation is SOFT — a failed summary leaves the view uncondensed and the run
    goes on (logged as a failed policy call). An EMPTY summary reply counts as a failed call here
    (OpenHands would still forget the events with summary=None);
Token counts for A1 are estimated from characters (CHARS_PER_TOKEN); no local DeepSeek
tokenizer exists. Provider usage logs (calls.jsonl) remain the real counts.
"""

from __future__ import annotations

import json
import math
import re

from context import POLICIES, ContextPolicy, wire

CHARS_PER_TOKEN = 3.0
CONTEXT_WINDOW_TOKENS = 128_000          # deepseek-chat context length

# Verbatim (byte-exact): the-complexity-trap sweagent/agent/agents.py summary_system_template
# (default; used by A3s config, which has no override).
SUMMARY_SYSTEM = "You are maintaining a context-aware state summary for an interactive agent working on software engineering tasks (specifically, bug fixes within the SWE-bench framework). You will be given a list of turns corresponding to actions taken by the agent and their resulting observations, and the most recent previous summary if one exists. Track:\n\nUSER_CONTEXT: (Preserve essential user requirements, goals, and clarifications in concise form)\n\nCOMPLETED: (Sub-tasks completed so far, with brief results)\nPENDING: (Key sub-tasks that still need to be done)\nCURRENT_STATE: (Current variables, data structures, or relevant environmental state not covered elsewhere)\nCODE_STATE: (File paths, function signatures, data structures followed by their current state)\nTESTS: (Failing cases, error messages, outputs)\nCHANGES: (Code edits, variable updates)\nDEPS: (Dependencies, imports, external calls)\n\nPRIORITIZE:\n\n1. Capture key user requirements and goals (from the initial issue)\n2. Distinguish between completed and pending sub-tasks clearly\n3. Keep all sections concise and relevant to fixing the issue\n4. Focus on information that quantifies the agent's progress towards a solution\n\nExample format:\n\nUSER_CONTEXT: Fix a ZeroDivisionError in utils.calculate_ratio when denominator is zero. The function should return 0 in this case.\nCOMPLETED:\n1. Reproduced ZeroDivisionError with calculate_ratio(5, 0).\n2. Identified missing check for denominator == 0 in utils.py.\n3. Added test case test_calculate_ratio_zero_denominator to tests/test_utils.py.\n4. Modified utils.calculate_ratio to return 0 if denominator is 0.\n5. Verified test_calculate_ratio_zero_denominator now passes.\n6. All tests in tests/test_utils.py are passing. \nPENDING: \n1. Prepare final patch file for submission. \nCODE_STATE: \n1. app/utils.py: calculate_ratio function MODIFIED.\n2. tests/test_utils.py: test_calculate_ratio_zero_denominator ADDED. \nTESTS:\n1. tests/test_utils.py::test_calculate_ratio_zero_denominator: PASSED (previously FAILED).\n2. All tests in tests/test_utils.py: PASSED. \nCHANGES:\n1. app/utils.py: calculate_ratio(): Added conditional if denominator == 0: return 0.\n2. tests/test_utils.py: Added test_calculate_ratio_zero_denominator to assert behavior with zero denominator. \nDEPS: None modified.\n"
# Verbatim (byte-exact): summary_system_template of A4s config
# default_no_demo_checkpoint_same_model_openhands_N=43_M=10_masking_M=10.yaml (overrides the default).
A4_SUMMARY_SYSTEM = 'You are maintaining a context-aware state summary for an interactive agent. You will be given a list of events corresponding to actions taken by the agent, and the most recent previous summary if one exists. Track:\n\nUSER_CONTEXT: (Preserve essential user requirements, goals, and clarifications in concise form)\n\nCOMPLETED: (Tasks completed so far, with brief results)\nPENDING: (Tasks that still need to be done)\nCURRENT_STATE: (Current variables, data structures, or relevant state)\n\nFor code-specific tasks, also include:\nCODE_STATE: (File paths, function signatures, data structures)\nTESTS: (Failing cases, error messages, outputs)\nCHANGES: (Code edits, variable updates)\nDEPS: (Dependencies, imports, external calls)\nVERSION_CONTROL_STATUS: (Repository state, current branch, PR status, commit history)\n\nPRIORITIZE:\n1. Adapt tracking format to match the actual task type\n2. Capture key user requirements and goals\n3. Distinguish between completed and pending tasks\n4. Keep all sections concise and relevant\n\nSKIP: Tracking irrelevant details for the current task type\n\nExample formats:\n\nFor code tasks:\nUSER_CONTEXT: Fix FITS card float representation issue\nCOMPLETED: Modified mod_float() in card.py, all tests passing\nPENDING: Create PR, update documentation\nCODE_STATE: mod_float() in card.py updated\nTESTS: test_format() passed\nCHANGES: str(val) replaces f"{val:.16G}"\nDEPS: None modified\nVERSION_CONTROL_STATUS: Branch: fix-float-precision, Latest commit: a1b2c3d'
# Verbatim: the call to action that closes the published summary prompt (models.py).
SUMMARY_CALL = ("Now summarize the above turns, following the instructions from the beginning of "
                "the prompt. You are hard-working and must always perform this task without exceptions.")


def _text(m: dict) -> str:
    c = m.get("content")
    return c if isinstance(c, str) else json.dumps(c, ensure_ascii=False) if c else ""


def _tokens(m: dict) -> float:
    return len(json.dumps(m, ensure_ascii=False)) / CHARS_PER_TOKEN


def _full(prior, current) -> list[dict]:
    return [*(wire(m) for m in prior), *current]


def _turns(msgs: list[dict]) -> list[tuple[int, int]]:
    """(start, end) index ranges of (assistant-with-tool-calls, its tool results) turns."""
    out, i = [], 0
    while i < len(msgs):
        m = msgs[i]
        if m.get("role") == "assistant" and m.get("tool_calls"):
            j = i + 1
            while j < len(msgs) and msgs[j].get("role") == "tool":
                j += 1
            out.append((i, j))
            i = j
        else:
            i += 1
    return out


# ----------------------------------------------------------------------------- A1


class SlidingWindow(ContextPolicy):
    """Newest messages up to `share` of the context window. Always kept: the study's task (the
    chat's first user message, per the plan) and the CURRENT request (the newest user message).
    The cut never splits a tool call from its results: a cut inside a result group moves back
    to include the group's call (slightly over budget rather than orphaned or lost results)."""

    name = "sliding_window"

    def __init__(self, share: float = 0.5, window: int = CONTEXT_WINDOW_TOKENS):
        self.budget = share * window

    def prepare(self, prior, current):
        msgs = _full(prior, current)
        # The engine's own text-tool retry (kiss_cli/api.py): its note, and the assistant reply it
        # answers, are engine machinery — always kept, never "the user's request", and they do not
        # take the newest-message slot (so the newest REAL message, e.g. a big tool result, keeps it).
        notes = [i for i, m in enumerate(msgs) if m.get("role") == "user"
                 and _text(m).startswith("Your previous response printed internal tool-call markup")]
        machinery = set(notes) | {i - 1 for i in notes if i > 0 and msgs[i - 1].get("role") == "assistant"
                                  and not msgs[i - 1].get("tool_calls")}
        users = [i for i, m in enumerate(msgs) if m.get("role") == "user" and i not in machinery]
        first_user = users[0] if users else None
        last_user = users[-1] if users else None
        pinned = sorted(set(i for i in (first_user, last_user) if i is not None) | machinery)
        budget = self.budget - sum(_tokens(msgs[i]) for i in set(pinned))
        start, used = len(msgs), 0.0
        for idx in range(len(msgs) - 1, -1, -1):
            if idx in pinned:
                continue
            t = _tokens(msgs[idx])
            if used + t > budget and start < len(msgs):
                break
            start, used = idx, used + t
        while 0 < start < len(msgs) and msgs[start].get("role") == "tool":
            start -= 1                                   # include the call these results belong to
        keep = sorted(set(range(start, len(msgs))) | set(pinned))
        out = [msgs[i] for i in keep]
        return out, {"kept": len(out), "dropped": len(msgs) - len(out),
                     "est_tokens": round(sum(_tokens(m) for m in out))}


# ----------------------------------------------------------------------------- A2


def mask_observations(msgs: list[dict], n: int = 10, polling: int = 1) -> tuple[list[dict], int]:
    """LastNObservations: every tool output but the last n (moved in steps of `polling`)
    is replaced by the published placeholder."""
    obs = [i for i, m in enumerate(msgs) if m.get("role") == "tool"]
    last_removed = max(0, (len(obs) // polling) * polling - n)
    omit = set(obs[:last_removed])
    out = []
    for i, m in enumerate(msgs):
        if i in omit:
            m = dict(m)
            m["content"] = f"Old environment output: ({len(_text(m).splitlines())} lines omitted)"
        out.append(m)
    return out, len(omit)


class ObservationMasking(ContextPolicy):
    name = "obs_masking"

    def __init__(self, n: int = 10, polling: int = 1):
        self.n, self.polling = n, polling

    def prepare(self, prior, current):
        out, masked = mask_observations(_full(prior, current), self.n, self.polling)
        return out, {"kept": len(out), "masked": masked}


# ----------------------------------------------------------------------------- A3 / A4


class SummarizeEveryNTurns(ContextPolicy):
    """Summaries of the oldest n turns once n + m unsummarized turns exist. State (the
    summaries made so far) lives in self.state and is saved with the session."""

    name = "llm_summary"

    def __init__(self, n: int = 21, keep_last_m_turns: int = 10, static: bool = False,
                 mask_n: int | None = None, system: str = SUMMARY_SYSTEM):
        self.n, self.m, self.static, self.mask_n = n, keep_last_m_turns, static, mask_n
        self.system = system

    def _summarize(self, context: str, msgs: list[dict], turns: list[tuple[int, int]]) -> str:
        prompt = context
        for k, (a, b) in enumerate(turns):
            prompt += f"\n<TURN-{k}>\n"
            for item in msgs[a:b]:
                prompt += f"{item['role'].upper()}: {_text(item)}\n"
                for call in item.get("tool_calls") or []:
                    fn = call.get("function") or {}
                    prompt += f"ACTION: {fn.get('name')}({fn.get('arguments')})\n"
            prompt += f"\n</TURN-{k}>\n"
        prompt += SUMMARY_CALL
        return self.llm(self.system, prompt)

    def _checkpoint(self, k: int, summaries: list[str]) -> str:
        return f"Checkpoint for the last {self.n} turns:\n{summaries[k]}"

    def carry_over(self) -> str:
        """The latest checkpoint (each one is written with the previous one as its context)."""
        summaries = self.state.get("summaries") or []
        return self._checkpoint(len(summaries) - 1, summaries) if summaries else ""

    def prepare(self, prior, current):
        msgs = _full(prior, current)
        turns = _turns(msgs)
        summaries: list[str] = self.state.setdefault("summaries", [])
        info: dict = {}
        first_user = next((m for m in msgs if m.get("role") == "user"), None)
        made_now = False
        while len(turns) - len(summaries) * self.n >= self.n + self.m:
            done = len(summaries) * self.n
            # source: the previous checkpoint MESSAGE (with its "Checkpoint for ..." prefix)
            context = (f"<PREVIOUS_CHECKPOINT>\n{self._checkpoint(len(summaries) - 1, summaries)}\n"
                       f"</PREVIOUS_CHECKPOINT>\n" if summaries
                       else f"<PROBLEM_STATEMENT>\n{_text(first_user or {})}\n</PROBLEM_STATEMENT>\n")
            # A failed summary call raises, as in the source (models.py query_for_summary): the
            # turn fails visibly instead of the arm silently turning into raw history.
            summaries.append(self._summarize(context, msgs, turns[done:done + self.n]))
            made_now = True
            info["summarized_turns"] = info.get("summarized_turns", 0) + self.n
        covered = len(summaries) * self.n
        drop: set[int] = set()
        place: dict[int, str] = {}
        # source static checkpointing: the call that MAKES a summary shows only the latest one;
        # every other call shows the processed cache, i.e. all summaries.
        only_latest = self.static and made_now
        for s_idx in range(len(summaries)):
            block = turns[s_idx * self.n:(s_idx + 1) * self.n]
            for a, b in block:
                drop.update(range(a, b))
            if not only_latest or s_idx == len(summaries) - 1:
                place[block[0][0]] = self._checkpoint(s_idx, summaries)
        out: list[dict] = []
        for i, m in enumerate(msgs):
            if i in place:
                out.append({"role": "assistant", "content": place[i]})
            if i not in drop:
                out.append(m)
        info.update(kept=len(out), turns=len(turns), turns_summarized=covered,
                    summaries=len(summaries))
        if self.mask_n is not None:
            out, masked = mask_observations(out, self.mask_n)
            info["masked"] = masked
        return out, info


class LLMSummary(SummarizeEveryNTurns):
    name = "llm_summary"

    def __init__(self):
        super().__init__(n=21, keep_last_m_turns=10)


class Hybrid(SummarizeEveryNTurns):
    name = "hybrid"

    def __init__(self):
        super().__init__(n=43, keep_last_m_turns=10, static=True, mask_n=10, system=A4_SUMMARY_SYSTEM)


# ----------------------------------------------------------------------------- A5

# Verbatim template sources: OpenHands software-agent-sdk condenser/prompts/summarizing_system.j2
# and summarizing_events.j2, rendered as OpenHands' render_template does: a default jinja2
# Environment (autoescape off), then .strip().
_OH_SYSTEM_J2 = 'You are maintaining a context-aware state summary for an interactive agent.\nYou will be given a list of events corresponding to actions taken by the agent, which will include previous summaries.\nIf the events being summarized contain ANY task-tracking, you MUST include a TASK_TRACKING section to maintain continuity.\nWhen referencing tasks make sure to preserve exact task IDs and statuses.\n\nTrack:\n\nUSER_CONTEXT: (Preserve essential user requirements, goals, and clarifications in concise form)\n\nTASK_TRACKING: {Active tasks, their IDs and statuses - PRESERVE TASK IDs}\n\nCOMPLETED: (Tasks completed so far, with brief results)\nPENDING: (Tasks that still need to be done)\nCURRENT_STATE: (Current variables, data structures, or relevant state)\n\nFor code-specific tasks, also include:\nCODE_STATE: {File paths, function signatures, data structures}\nTESTS: {Failing cases, error messages, outputs}\nCHANGES: {Code edits, variable updates}\nDEPS: {Dependencies, imports, external calls}\nVERSION_CONTROL_STATUS: {Repository state, current branch, PR status, commit history}\n\nPRIORITIZE:\n1. Adapt tracking format to match the actual task type\n2. Capture key user requirements and goals\n3. Distinguish between completed and pending tasks\n4. Keep all sections concise and relevant\n\nSKIP: Tracking irrelevant details for the current task type\n\nExample formats:\n\nFor code tasks:\nUSER_CONTEXT: Fix FITS card float representation issue\nCOMPLETED: Modified mod_float() in card.py, all tests passing\nPENDING: Create PR, update documentation\nCODE_STATE: mod_float() in card.py updated\nTESTS: test_format() passed\nCHANGES: str(val) replaces f"{val:.16G}"\nDEPS: None modified\nVERSION_CONTROL_STATUS: Branch: fix-float-precision, Latest commit: a1b2c3d\n\nFor other tasks:\nUSER_CONTEXT: Write 20 haikus based on coin flip results\nCOMPLETED: 15 haikus written for results [T,H,T,H,T,H,T,T,H,T,H,T,H,T,H]\nPENDING: 5 more haikus needed\nCURRENT_STATE: Last flip: Heads, Haiku count: 15/20\n'
_OH_EVENTS_J2 = '{% for event in events %}\n<EVENT>\n{{ event }}\n</EVENT>\n{% endfor %}\n\nNow summarize the events using the rules above.\n'


def _oh_render(source: str, **ctx) -> str:
    import jinja2
    return jinja2.Environment(autoescape=False).from_string(source).render(**ctx).strip()


# The system template has no Jinja tags, so rendering it is the identity plus .strip(); computing it
# directly keeps jinja2 a dependency of the OpenHands/ACON baselines only (Desktop does not ship it).
OH_SUMMARY_SYSTEM = _OH_SYSTEM_J2.strip()


def _event_str(m: dict) -> str:
    """ADAPTATION: OpenHands renders an Event object with str(event); here one chat message."""
    out = f"{m.get('role', '').upper()}: {_text(m)}"
    for call in m.get("tool_calls") or []:
        fn = call.get("function") or {}
        out += f"\nACTION: {fn.get('name')}({fn.get('arguments')})"
    return out


class OpenHandsCondenser(ContextPolicy):
    """OpenHands LLMSummarizingCondenser (max_size=240, keep_first=2), event-count trigger.

    A rolling condenser: when the view holds more than max_size events, the events after
    the protected prefix up to the tail of max_size//2 - keep_first - 1 events are forgotten
    (both ends moved forward to a point that does not split a tool call from its results)
    and one summary, shown to the model as a USER message, takes their place. A later
    condensation forgets earlier summaries too (they are events in the view).
    ADAPTATIONS: OpenHands' first event is the system prompt; here the system prompt is sent
    separately, so keep_first=2 counts it — the first message of this list is protected
    (keep_first - 1 = 1). An event is one chat message. Only the event-count trigger is used
    (the plan's published setting); token-based and requested condensation are not.
    State: the list of condensations (forgotten view items + summary + offset) in self.state.
    """

    name = "openhands_condenser"

    def __init__(self, max_size: int = 240, keep_first: int = 2, minimum_progress: float = 0.1):
        self.max_size, self.keep_first, self.minimum_progress = max_size, keep_first, minimum_progress

    @staticmethod
    def _view(msgs, condensations):
        items = [("m", i) for i in range(len(msgs))]
        for k, c in enumerate(condensations):
            forget = {tuple(x) for x in c["forget"]}
            items = [it for it in items if it not in forget]
            items.insert(c["offset"], ("s", k))
        return items

    @staticmethod
    def _boundary(items, msgs, i):
        """Smallest index >= i where a cut does not separate tool results from their call."""
        while i < len(items) and items[i][0] == "m" and msgs[items[i][1]].get("role") == "tool":
            i += 1
        return i

    def prepare(self, prior, current):
        msgs = _full(prior, current)
        conds = self.state.setdefault("condensations", [])
        info: dict = {}
        items = self._view(msgs, conds)
        if len(items) + 1 > self.max_size:          # + the system prompt, event 0 in OpenHands
            tail = self.max_size // 2 - self.keep_first - 1
            start = self._boundary(items, msgs, self.keep_first - 1)
            end = self._boundary(items, msgs, len(items) - tail)
            # source: forgetting fewer than minimum_progress (10%) of the view is "no condensation
            # available"; for the SOFT event-count trigger the view is then sent uncondensed.
            # (With the event-count trigger alone at least max_size//2 + 1 items are forgotten,
            # so this does not fire at the published settings; kept for fidelity.)
            if end > start and (end - start) < (len(items) + 1) * self.minimum_progress:
                info["skipped"] = "below minimum progress"
            elif end > start:
                forgotten = items[start:end]
                texts = [(_event_str(msgs[i]) if kind == "m" else conds[i]["summary"])
                         for kind, i in forgotten]
                prompt = _oh_render(_OH_EVENTS_J2, events=texts)
                # As in OpenHands RollingCondenser.condense: a failed summary call raises
                # NoCondensationAvailableException, and for the event-count trigger (a SOFT
                # requirement) the view is returned UNcondensed and the run goes on. The failure
                # is logged (policy_call row ok=False + policy_info.summary_error).
                try:
                    summary = self.llm(OH_SUMMARY_SYSTEM, prompt)
                    conds.append({"forget": [list(x) for x in forgotten], "summary": summary,
                                  "offset": start})
                    info["condensed_events"] = len(forgotten)
                    items = self._view(msgs, conds)
                except Exception as e:  # noqa: BLE001
                    info["summary_error"] = f"{type(e).__name__}: {e}"[:300]
        out = [msgs[i] if kind == "m" else {"role": "user", "content": conds[i]["summary"]}
               for kind, i in items]
        info.update(kept=len(out), condensations=len(conds))
        return out, info

    def carry_over(self) -> str:
        """The latest condensation summary (earlier summaries are among the events it forgot)."""
        conds = self.state.get("condensations") or []
        return conds[-1]["summary"] if conds else ""


# ----------------------------------------------------------------------------- A6

# Verbatim: microsoft/acon experiments/appworld/prompts/context_opt/*.jinja (the compressor prompts
# the AppWorld configs use: gpt-4.1_obs.yaml -> system_prompt + prompt_user,
# gpt-4.1_history.yaml -> system_prompt + prompt_history_v2). These are the SHIPPED base guidelines:
# ACON's optimised guidelines are produced by running its prompt optimiser and are not released.
_ACON_SYSTEM_J2 = 'You are an agent tasked with extracting and refining a concise and optimized version of the context based on the user instruction and other provided information.'
_ACON_OBS_J2 = 'Your task is to generate a "Reasoning" and a "Refined Observation" based on the inputs below.\n\nIn the "Reasoning", analyze the user instruction and history to identify what information from the current observation is necessary to complete the remaining steps.  \nThink about what parts can be summarized or transformed to reduce length, while ensuring that future actions can still be executed based on the refined observation alone.\n\nIn the "Refined Observation", include only the information that is minimal but sufficient for the next steps.\n\n[Information source]\n# User Instruction\n{{ task }}\n\n# History of interactions\n{{ history }}\n\n# Observation at the current time step\n{{ observation }}\n\n[Output format]\n# Reasoning\n... your reasoning for what matters and how to optimize it ...\n# Refined Observation\n... reduced and actionable observation ...'
_ACON_HISTORY_J2 = 'You are maintaining a structured context-aware summary for a productivity agent. You will be given the user instruction for the agent, a list of interactions corresponding to actions taken by the agent, and the most recent previous summary if one exists. Produce the following:\n\n### REASONING\nSummarize key progress, decisions made, important observed outcomes, and rationale behind actions taken so far. Include how earlier steps influenced later ones and why certain data is retained in the summary.\n\n### COMPLETED\nList completed subtasks or successful outcomes, with brief results if applicable.\n\n---\n\n## [Information Source]\n\n### USER INSTRUCTION\n\n{{ task }}\n\n## [PREVIOUS SUMMARY] (if any)\n\n{{ prev_summary }}\n\n## [HISTORY OF INTERACTIONS]\n\n{{ history }}\n\n---\n\n## PRIORITIZE\n\n1. Keep all sections relevant and concise.  \n2. Use reusable structured formats when summarizing artifacts.  \n3. Ensure agent can resume task with no loss of information.\n4. Include key info from errors or failed attempts to prevent repeated mistakes.\n5. Preserve all essential artifacts and data needed to complete the task.\n\n---\n\n### [Output Format]\n\nDo **not** include the input or any additional explanation. Only return the formatted summary.'


def _acon_render(source: str, **ctx) -> str:
    import jinja2
    return jinja2.Environment(autoescape=False).from_string(source).render(**ctx)


def _acon_tokens(text: str) -> int:
    """ACON BaseContextOptimizer.count_tokens fallback (no tokenizer for DeepSeek): chars // 4."""
    return max(1, len(text) // 4) if text else 0


def _acon_history_text(msgs: list[dict]) -> str:
    """ACON convert_llm_history_to_text: USER:/ASSISTANT: blocks. ADAPTATION: a tool result is an
    observation, which AppWorld sends as a user message, so it is written as USER; an assistant's
    tool calls are written after its text as ACTION lines."""
    out = ""
    for m in msgs:
        role = m.get("role")
        content = _text(m)
        for call in m.get("tool_calls") or []:
            fn = call.get("function") or {}
            content += f"\nACTION: {fn.get('name')}({fn.get('arguments')})"
        if role in ("user", "tool"):
            out += f"USER:\n{content}\n\n"
        elif role == "assistant":
            out += f"ASSISTANT:\n{content}\n\n"
    return out.strip()


def _acon_parse(response: str, keyword: str) -> str:
    """ACON BaseContextOptimizer.parse_output."""
    return response[response.index(keyword) + len(keyword):].strip() if keyword in response else response


class Acon(ContextPolicy):
    """ACON (microsoft/acon) observation + history compression, AppWorld settings:
    obs_summarization_threshold=256 (gpt-4.1_obs.yaml), history_summarization_threshold=4096,
    preserve_last_k_turns=1, history_summary_rule="reset" (gpt-4.1_history.yaml).

    Observation: every tool result over 256 tokens is replaced, once, by the compressor's
    "# Refined Observation" (prompt: task, history of the current session, the observation).
    History: when the session's summarizable part (previous summary + messages after the task and
    before the last turn) exceeds 4096 tokens, it is summarised (prompt_history_v2, with the previous
    summary) and the session restarts as: task + "<HISTORY_SUMMARY>" block, then the last turn.
    ADAPTATIONS: tool messages are ACON's observations (AppWorld: user messages); the last "turn"
    is the last assistant message with all its tool results (or, with no tool turn, the newest user
    message and the assistant message before it); the newest user request is always shown word for
    word after the summary (all arms keep user words); the compressor is the agent's own model with
    ACON's call options except seed; tokens use ACON's own fallback (chars // 4). As in ACON, a
    failed compressor call is caught: the observation stays raw, the history stays as it is. State: refined observations by tool-call id,
    the latest summary, and where the summarised part ends.
    """

    name = "acon"

    def __init__(self, obs_threshold: int = 256, history_threshold: int = 4096, keep_turns: int = 1):
        self.obs_threshold, self.history_threshold, self.keep_turns = (
            obs_threshold, history_threshold, keep_turns)

    #: ACON's compressor call (llm.py get_model_options defaults; base temperature 0.0). `seed`=42
    #: is not sent: DeepSeek's API does not document it (ADAPTATION).
    OPTIONS = {"temperature": 0.0, "max_tokens": 1024, "top_p": 1.0}
    #: ACON takes an empty compressor reply as a (empty) result, not an error.
    CALL = dict(OPTIONS, allow_empty=True)

    def prepare(self, prior, current):
        msgs = _full(prior, current)
        st = self.state
        refined: dict = st.setdefault("refined", {})          # "index:tool_call_id" -> text or None
        info: dict = {}
        notes = {i for i, m in enumerate(msgs) if m.get("role") == "user"
                 and _text(m).startswith("Your previous response printed internal tool-call markup")}
        users = [i for i, m in enumerate(msgs) if m.get("role") == "user" and i not in notes]
        first_user = users[0] if users else None
        last_user = users[-1] if users and users[-1] != first_user else None
        task = _text(msgs[first_user]) if first_user is not None else ""
        cut = st.get("cut", (first_user + 1) if first_user is not None else 0)
        summary = st.get("summary")
        system = _acon_render(_ACON_SYSTEM_J2)

        def key(i, m):
            return f"{i}:{m.get('tool_call_id')}"

        def session(view_upto: int, repeat: bool = True) -> list[dict]:
            """The current session: task (+ summary); the newest user request word for word if the
            summary already covers it (ACON keeps the last user message; all arms keep user words);
            then the messages after the summarised part. repeat=False leaves that repeated request
            out (it was already summarised once, so it must not count toward the next summary)."""
            head = task + (f"\n\n<HISTORY_SUMMARY>\n{summary}\n</HISTORY_SUMMARY>" if summary is not None else "")
            out = [{"role": "user", "content": head}]
            if repeat and last_user is not None and last_user < cut:
                out.append(msgs[last_user])
            for i in range(cut, view_upto):
                m = msgs[i]
                r = refined.get(key(i, m)) if m.get("role") == "tool" else None
                out.append(dict(m, content=r) if r is not None else m)
            return out

        # 1) observation compression, once per tool result, as it arrives. ACON (unified_agent.run)
        #    catches a failed compression and keeps the raw observation; recorded as None.
        for i, m in enumerate(msgs):
            if m.get("role") != "tool" or i < cut or key(i, m) in refined:
                continue
            if _acon_tokens(_text(m)) <= self.obs_threshold:
                continue
            hist = _acon_history_text(session(i)[1:])
            prompt = _acon_render(_ACON_OBS_J2, task=task, history=hist, observation=_text(m))
            try:
                refined[key(i, m)] = _acon_parse(self.llm(system, prompt, **self.CALL).strip(),
                                                 "# Refined Observation")
                info["obs_compressed"] = info.get("obs_compressed", 0) + 1
            except Exception as e:  # noqa: BLE001
                refined[key(i, m)] = None
                info["obs_error"] = f"{type(e).__name__}: {e}"[:300]

        # 2) history compression (reset rule), keeping the last turn: the last assistant-with-tool-
        #    calls and its results; with no tool turn after the cut, the newest user message and
        #    the assistant message before it (ACON extract_last_k_turns: last assistant + user pair).
        #    The kept tail starts at the LATER of the two (only the last turn is ever kept).
        turns = [t for t in _turns(msgs) if t[0] >= cut]
        starts = []
        if turns:
            starts.append(turns[-self.keep_turns][0])
        if last_user is not None and last_user >= cut:
            starts.append(last_user - 1 if last_user - 1 >= cut and msgs[last_user - 1].get("role") == "assistant"
                          and not msgs[last_user - 1].get("tool_calls") else last_user)
        keep_from = max(starts) if starts else len(msgs)
        if keep_from > cut:
            hist_text = _acon_history_text(session(keep_from, repeat=False)[1:])
            check = f"{summary}\n{hist_text}" if summary else hist_text
            if hist_text.strip() and _acon_tokens(check) > self.history_threshold:
                prev = f"<PREVIOUS_SUMMARY>\n{summary}\n</PREVIOUS_SUMMARY>" if summary else ""
                prompt = _acon_render(_ACON_HISTORY_J2, task=task, prev_summary=prev, history=hist_text)
                try:
                    summary = _acon_parse(self.llm(system, prompt, **self.CALL).strip(),
                                          "# History Summary")
                    st["summary"], st["cut"], cut = summary, keep_from, keep_from
                    info["history_compressed"] = True
                except Exception as e:  # noqa: BLE001 — ACON: warning, history left as is
                    info["history_error"] = f"{type(e).__name__}: {e}"[:300]

        out = session(len(msgs))
        info.update(kept=len(out), summarized_upto=cut, refined=sum(1 for v in refined.values() if v is not None))
        return out, info

    def carry_over(self) -> str:
        """The latest history summary (made with the previous one as <PREVIOUS_SUMMARY>)."""
        return self.state.get("summary") or ""


# ----------------------------------------------------------------------------- A7

# Verbatim from the StateMem paper (arXiv 2608.19652), Appendix E.1 "TurnEncoder System Prompt".
# Only typesetting was undone: the paper's rendered quote marks around `coupled_with`, `derived_from`
# and `triggers` are backticks again, curly apostrophes are ', layout spaces are plain spaces.
STATEMEM_TURN_ENCODER = 'You are a state maintenance system for a task-executing agent. After each conversation turn, you update the agent\'s tracked state.\n\n## Current conversation state (from prior turns):\n{current_state}\n\n## Latest turn (turn {turn_number}):\n{latest_turn}\n\n{task_context}\n\n## Your job:\nAnalyze the latest turn and determine what state updates are needed. You can:\n\n1. ADD new units: New constraints, commitments, or facts that emerged this turn.\n  - From USER statements: explicit requests, preferences, corrections\n  - From TOOL results: new facts revealed by tool calls (e.g., membership level, flight status, reservation details, payment info)\n{action_watching_instructions}\n\n2. SUPERSEDE existing units: When new information contradicts or updates an existing unit.\n  - Example: user changes payment preference from credit card to gift card\n  - Example: tool result shows user is silver, not gold as claimed earlier\n  - Include the ID of the unit being superseded.\n  - Look ACTIVELY for supersession patterns: "actually", "instead", "no longer", "switched to", "moved off", "cancelled", "replaced X with Y", "now Y not X".\n\n3. TRACK PROGRESS: If the user requested multiple actions (e.g., "downgrade all 5 reservations", "cancel these 3 flights"), track what has been completed and what remains.\n  - Add a progress unit like: "Completed 2 of 5 reservation downgrades. Remaining: X7BYG1, EQ1G6C, BOH180"\n  - Update this unit each turn as more items are completed.\n  - Mark as "hard" priority so the agent doesn\'t forget remaining items.\n\n4. LINK CASCADE / DERIVED dependencies: When a new unit\'s validity depends on another unit\'s status or value, surface that link.\n  - Use `coupled_with: [unit_id]` when this unit\'s validity depends on the STATUS of another unit (active/closed/superseded).\n    Example: "Netflix autopay on Card 3" is coupled_with the unit declaring Card 3\'s status — if Card 3 closes, the Netflix routing must be re-evaluated.\n  - Use `derived_from: [unit_id]` when this unit\'s VALUE was computed from another unit\'s value.\n    Example: "monthly savings $1,800" is derived_from the unit "take-home pay $6,000" via a savings-rate rule — if take-home changes, savings derives differently.\n  - Use `triggers: [{"kind": "date_passed", "payload": {"date": "YYYY-MM-DD"}}]` when this unit becomes operationally relevant on a specific date or condition.\n    Allowed kinds: "date_passed", "entity_closed", "supersession_announced", "cascade".\n\n5. NO CHANGE: If the turn contains no new state-relevant information, or if the state already captures everything.\n\n## Rules:\n- Only create units for information RELEVANT to future decisions\n- Do NOT duplicate information already in an existing unit — check the current state first\n- Priority "hard" for: verified facts, binding commitments, remaining obligations, things that constrain future actions\n- Priority "soft" for: preferences, nice-to-haves, things that can yield\n- Keep content concise — one clear sentence per unit\n- Type and scope are free-form labels you assign\n- For coupled_with / derived_from / triggers: only include when there is a REAL dependency. Leave empty otherwise.\n\n## Output format:\nReturn a JSON object:\n{\n  "add": [\n    {\n      "content": "string",\n      "priority": "hard" | "soft",\n      "source_type": "user" | "action" | "tool_result",\n      "type": "string (free-form category label)",\n      "scope": "string (what this applies to)",\n      "coupled_with": ["unit_id_a", "unit_id_b"],\n      "derived_from": ["unit_id_c"],\n      "triggers": [{"kind": "date_passed", "payload": {"date": "2026-06-15"}, "description": "tax deadline"}]\n    }\n  ],\n  "supersede": [\n    {\n      "unit_id": "string (ID of existing unit to supersede)",\n      "reason": "string (why it\'s being superseded)",\n      "replacement": {\n         "content": "string (new version)",\n         "priority": "hard" | "soft",\n         "source_type": "user" | "action" | "tool_result",\n         "type": "string",\n         "scope": "string",\n         "coupled_with": [],\n         "derived_from": [],\n         "triggers": []\n      }\n    }\n  ]\n}\n\nIf no updates are needed, return: {"add": [], "supersede": []}\nOutput ONLY the JSON object, no other text.'

# Verbatim, Appendix E.3 "State Injection — Recompute Guidance".
STATEMEM_GUIDANCE = (
    "When answering, work through each relevant piece of state. Specifically:\n"
    " - Hard constraints (medical, scope-bound) take priority over recent soft preferences.\n"
    " - A unit flagged NEEDS RECHECK is STALE: an input it was derived\n"
    "  from has changed, so its baked-in value is now wrong. Do NOT use\n"
    "  that number. RECOMPUTE it: take its stated derivation (e.g.\n"
    "  'X = A * 2'), substitute the CURRENT value of each input from the\n"
    "  active state above, and evaluate. If the result feeds another\n"
    "  NEEDS RECHECK unit, recompute that one from the value you just\n"
    "  derived — propagate through the chain in order before answering.\n"
    "  Only recompute units on the path to the question; leave others.\n"
    " - For cascade-coupled units, surface the downstream implication explicitly.")

_RETRY_NOTE = "Your previous response printed internal tool-call markup"


def _user_turns(msgs: list[dict]) -> list[list[dict]]:
    """Split a raw history into conversation turns: each starts at a user message (the engine's
    retry notes are part of the turn they interrupt)."""
    out: list[list[dict]] = []
    for m in msgs:
        if m.get("role") == "user" and not _text(m).startswith(_RETRY_NOTE) or not out:
            out.append([])
        out[-1].append(m)
    return out


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    head = limit * 3 // 4
    return f"{text[:head]}\n[... {len(text) - limit} characters cut ...]\n{text[-(limit - head):]}"


def _parse_json_object(text: str) -> dict:
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else ""
        t = t.rsplit("```", 1)[0]
    try:
        obj = json.loads(t)
    except ValueError:
        i, j = t.find("{"), t.rfind("}")
        if i < 0 or j <= i:
            raise ValueError("the encoder reply has no JSON object") from None
        obj = json.loads(t[i:j + 1])
    if not isinstance(obj, dict):
        raise ValueError("the encoder reply is not a JSON object")
    return obj


def _ids(value) -> list[str]:
    """A dependency list as unit ids: a bare id string counts as a one-item list; non-strings drop."""
    if isinstance(value, str):
        value = [value]
    return [v.strip() for v in value if isinstance(v, str) and v.strip()] if isinstance(value, list) else []


_TE_SLOTS = re.compile(r"\{(current_state|turn_number|latest_turn|task_context|action_watching_instructions)\}")


class StateMem(ContextPolicy):
    """StateMem (arXiv 2608.19652, Section 5 + Appendix E) on top of A2 observation masking.

    Ingestion: when a conversation turn has finished, ONE TurnEncoder call (the paper's prompt)
    gets the compact rendering of all active units and the turn, and returns units to add and
    units to supersede. Update: supersessions are applied (the old unit stays in the store as
    superseded, inactive; the replacement is a new active unit); then the deterministic
    Rechecker flags every EARLIER active unit whose derived_from / coupled_with points to a unit
    whose status just changed as needs_recheck, with the trigger, and carries the flag down the
    chain (units added by the same update are new, not stale). Every model call: the state block
    (BINDING — THIS CONVERSATION / PREFERENCES / ! NEEDS RECHECK, deterministic, no LLM) and the
    recompute guidance are added to the system prompt, as the paper's probe-time injection does;
    the messages are A2's (last 10 tool outputs).
    ADAPTATIONS: a "turn" is one user message and everything the agent did until its reply (the
    paper's turns are chat utterances); the user part is the USER'S OWN WORDS (the web server
    wraps them in its instructions; the record keeps both); the turn is shown to the encoder as
    speaker-labelled lines with user text, assistant text, tool arguments and tool results cut
    (USER_CHARS / TEXT_CHARS / ARG_CHARS / TOOL_CHARS; the paper's turns are short); the turn is
    encoded at the end of the turn (end_turn), and a turn still pending is retried once at the first
    model call of each later turn; task_context and action_watching_instructions are empty (the paper reports
    results without task_context and does not print the other); the encoder prompt goes as the
    user message of a call with no system message (the call needs a user message; the paper
    prints it as a system prompt); no PolicyEncoder (no per-scenario policy document; the agent
    keeps its own system prompt), so BINDING — POLICY RULES is never filled, and empty sections
    are left out; triggers are stored and shown but not evaluated (the study has no dates); the
    encoder uses the agent's model with default call options; a bare id string is read as a
    one-id dependency list and priority is read case-blind. An encoder reply is applied as a
    whole or not at all; a failed call (or a reply that is not usable JSON) is retried once at the first
    model call of each later turn (end_turn does not retry an older turn; later turns wait), and after
    MAX_ATTEMPTS failures that turn is skipped (logged).
    State: units, the number of turns already encoded, the next unit number, attempts, errors.
    """

    name = "statemem"
    TOOL_CHARS = 4000
    ARG_CHARS = 2000
    TEXT_CHARS = 4000
    USER_CHARS = 8000
    MAX_ATTEMPTS = 3

    def __init__(self, n: int = 10, polling: int = 1):
        self.n, self.polling = n, polling

    # ---- rendering
    def _active(self) -> list[dict]:
        return [u for u in self.state.get("units", []) if u["status"] != "superseded"]

    def encoder_state(self) -> str:
        lines = []
        for u in self._active():
            deps = "".join(f"; {k}: {', '.join(u[k])}" for k in ("coupled_with", "derived_from") if u.get(k))
            flag = f" [NEEDS RECHECK: {u.get('trigger')}]" if u["status"] == "needs_recheck" else ""
            lines.append(f"- [{u['id']}] ({u['priority']}, {u.get('type') or '-'}, scope: "
                         f"{u.get('scope') or '-'}{deps}) {u['content']}{flag}")
        return "\n".join(lines) if lines else "(no state yet)"

    def block(self) -> str:
        units = self._active()
        sections = [
            ("## BINDING — THIS CONVERSATION",
             [u for u in units if u["priority"] == "hard" and u["status"] == "active"], False),
            ("## PREFERENCES (yield if necessary)",
             [u for u in units if u["priority"] != "hard" and u["status"] == "active"], False),
            ("## ! NEEDS RECHECK — may be stale due to recent events",
             [u for u in units if u["status"] == "needs_recheck"], True),
        ]
        out = []
        for head, us, flagged in sections:
            if not us:
                continue
            rows = [head]
            for u in us:
                rows.append(f"- [{u.get('type') or 'state'}] {u['content']}")
                if flagged:
                    rows.append(f" -> trigger: {u.get('trigger')}")
            out.append("\n".join(rows))
        return "\n\n".join(out)

    def render_turn(self, turn: list[dict]) -> str:
        names = {}
        lines = []
        for m in turn:
            role = m.get("role")
            if role == "assistant":
                if _text(m).strip():
                    lines.append(f"assistant: {_clip(_text(m), self.TEXT_CHARS)}")
                for c in m.get("tool_calls") or []:
                    f = c.get("function") or {}
                    names[c.get("id")] = f.get("name")
                    lines.append(f"assistant called {f.get('name')}"
                                 f"({_clip(str(f.get('arguments')), self.ARG_CHARS)})")
            elif role == "tool":
                lines.append(f"tool result ({names.get(m.get('tool_call_id'), 'tool')}): "
                             f"{_clip(_text(m), self.TOOL_CHARS)}")
            elif role == "user":
                words = m.get("user_text") if isinstance(m.get("user_text"), str) else _text(m)
                lines.append(f"user: {_clip(words, self.USER_CHARS)}")
            else:
                lines.append(f"{role}: {_clip(_text(m), self.TEXT_CHARS)}")
        return "\n".join(lines)

    # ---- ingestion + update
    @staticmethod
    def _unit(raw, turn_no: int, known: set, next_id: list) -> dict | None:
        if not isinstance(raw, dict):
            return None
        content = str(raw.get("content") or "").strip()
        if not content:
            return None
        next_id[0] += 1
        return {"id": f"u{next_id[0]}", "content": content,
                "priority": "hard" if str(raw.get("priority") or "").strip().lower() == "hard" else "soft",
                "source": {"turn": turn_no, "speaker": str(raw.get("source_type") or "user")},
                "type": str(raw.get("type") or ""), "scope": str(raw.get("scope") or ""),
                "coupled_with": [d for d in _ids(raw.get("coupled_with")) if d in known],
                "derived_from": [d for d in _ids(raw.get("derived_from")) if d in known],
                "triggers": raw.get("triggers") if isinstance(raw.get("triggers"), list) else [],
                "status": "active"}

    def apply(self, update: dict, turn_no: int) -> dict:
        """Apply one encoder reply to the store as a whole (built on a copy, committed at the end)."""
        import copy as _copy
        units: list = _copy.deepcopy(self.state.get("units", []))
        next_id = [self.state.get("next_id", 0)]
        by_id = {u["id"]: u for u in units}
        before = set(by_id)
        changed: dict[str, str] = {}
        stats = {"added": 0, "superseded": 0, "ignored": 0, "flagged": 0}
        sup = update.get("supersede") or []
        add = update.get("add") or []
        if not isinstance(sup, list) or not isinstance(add, list):
            raise ValueError("encoder reply: add / supersede must be lists")
        for s in sup:
            old = by_id.get(str(s.get("unit_id"))) if isinstance(s, dict) else None
            if not old or old["status"] == "superseded":
                stats["ignored"] += 1
                continue
            old["status"], old["superseded_at"] = "superseded", turn_no
            old["reason"] = str(s.get("reason") or "")
            changed[old["id"]] = f"{old['id']} superseded at turn {turn_no}: {old['reason']}"
            stats["superseded"] += 1
            new = self._unit(s.get("replacement"), turn_no, set(by_id), next_id)
            if new:
                new["replaces"] = old["id"]
                units.append(new); by_id[new["id"]] = new; stats["added"] += 1
        for a in add:
            new = self._unit(a, turn_no, set(by_id), next_id)
            if new:
                units.append(new); by_id[new["id"]] = new; stats["added"] += 1
            else:
                stats["ignored"] += 1
        # Rechecker: EARLIER active units depending on a changed unit -> needs_recheck, down the chain
        frontier = dict(changed)
        while frontier:
            nxt = {}
            for u in units:
                if u["status"] != "active" or u["id"] not in before:
                    continue
                hit = [d for d in (*u["derived_from"], *u["coupled_with"]) if d in frontier]
                if hit:
                    u["status"], u["trigger"] = "needs_recheck", frontier[hit[0]]
                    nxt[u["id"]] = f"input {u['id']} needs recheck ({frontier[hit[0]]})"
                    stats["flagged"] += 1
            frontier = nxt
        self.state["units"], self.state["next_id"] = units, next_id[0]
        return stats

    def _encode(self, turns: list[list[dict]], info: dict) -> None:
        st = self.state
        for k in range(st.get("encoded_turns", 0), len(turns)):
            turn_no = k + 1
            try:
                fill = {"current_state": self.encoder_state(), "turn_number": str(turn_no),
                        "latest_turn": self.render_turn(turns[k]), "task_context": "",
                        "action_watching_instructions": ""}
                prompt = _TE_SLOTS.sub(lambda m: fill[m.group(1)], STATEMEM_TURN_ENCODER)
                update = _parse_json_object(self.llm(None, prompt))
                stats = self.apply(update, turn_no)
                info.setdefault("encoded", []).append(dict(stats, turn=turn_no))
            except Exception as e:  # noqa: BLE001 — the store is unchanged; retried next time
                attempts = st.setdefault("encode_attempts", {})
                attempts[str(turn_no)] = attempts.get(str(turn_no), 0) + 1
                st.setdefault("encode_errors", []).append(
                    {"turn": turn_no, "attempt": attempts[str(turn_no)], "error": f"{type(e).__name__}: {e}"[:300]})
                info.setdefault("encode_error", []).append(turn_no)
                if attempts[str(turn_no)] < self.MAX_ATTEMPTS:
                    return                       # keep the order: later turns wait for this one
                info.setdefault("encode_skipped", []).append(turn_no)
            st["encoded_turns"] = turn_no

    def end_turn(self, messages):
        """Encode the turn that just finished. If an OLDER turn is still pending (its encode failed),
        do nothing: that turn is retried once at the next turn's first model call (prepare), and
        later turns wait for it, so its MAX_ATTEMPTS are spread over separate turns."""
        info: dict = {}
        turns = _user_turns(messages)
        if self.state.get("encoded_turns", 0) < len(turns) - 1:
            info["waiting_for_turn"] = self.state.get("encoded_turns", 0) + 1
            return info
        self._encode(turns, info)
        return info

    def prepare(self, prior, current):
        info: dict = {}
        # A turn still pending (its end-of-turn encode failed or was cut off) is retried ONCE per
        # agent turn, at that turn's first model call — not on every call of the turn.
        if self.state.get("retried_at_prior") != len(prior) and \
                self.state.get("encoded_turns", 0) < len(_user_turns(prior)):
            self.state["retried_at_prior"] = len(prior)
            self._encode(_user_turns(prior), info)
        out, masked = mask_observations(_full(prior, current), self.n, self.polling)
        block = self.block()
        info.update(kept=len(out), masked=masked, units=len(self._active()),
                    recheck=sum(1 for u in self._active() if u["status"] == "needs_recheck"))
        if block:
            out = [{"role": "system", "content": f"{block}\n\n{STATEMEM_GUIDANCE}"}, *out]
        return out, info

    def carry_over(self) -> str:
        """What this arm holds across a session break: the state block, with the recompute
        guidance it is always shown with."""
        block = self.block()
        return f"{block}\n\n{STATEMEM_GUIDANCE}" if block else ""


# ----------------------------------------------------------------------------- DeepSeek-V3.2 baselines


class DeepSeekDiscard(ContextPolicy):
    """DeepSeek-V3.2 report, section 4.4 (arXiv 2512.02556; memory_baselines/deepseek_v32): context
    management "when the token usage exceeds 80% of the context window length": "(2) Discard-75%,
    which discards the first 75% tool call history in the trajectory to free up spaces; (3) Discard-all,
    which resets the context by discarding all previous tool call history".

    Tool call history = an assistant tool-call message with its tool results, one group, never split.
    Everything else (user messages, the agent's replies) is kept; an assistant message that has text
    AND tool calls keeps its text without the calls. The discard is remembered (state "discarded" =
    how many of the oldest groups, counted over the whole history, which only grows) and fires again
    whenever the request again passes the trigger. Adaptation: the newest group is kept while its
    results are still unanswered (the request ends with them), so the agent sees its own last call.
    Raw-history method: nothing is carried over a session break."""

    name = "ds_discard_all"
    share = 1.0

    def __init__(self, trigger: float = 0.8, window: int = CONTEXT_WINDOW_TOKENS):
        self.limit = trigger * window

    @staticmethod
    def _apply(msgs, groups, n_disc):
        drop, strip = set(), set()
        for a, b in groups[:n_disc]:
            if _text(msgs[a]).strip():
                strip.add(a)
            else:
                drop.add(a)
            drop.update(range(a + 1, b))
        out = []
        for i, m in enumerate(msgs):
            if i in drop:
                continue
            if i in strip:
                m = {"role": "assistant", "content": _text(m)}
            out.append(m)
        return out

    def prepare(self, prior, current):
        msgs = _full(prior, current)
        groups = _turns(msgs)
        pending = 1 if groups and groups[-1][1] == len(msgs) else 0    # unanswered newest results
        movable = len(groups) - pending
        n_disc = min(int(self.state.get("discarded", 0)), movable)
        fired = 0
        out = self._apply(msgs, groups, n_disc)
        est = sum(_tokens(m) for m in out)
        while est > self.limit and n_disc < movable:
            left = movable - n_disc
            n_disc += left if self.share >= 1 else max(1, math.ceil(self.share * left))
            fired += 1
            out = self._apply(msgs, groups, n_disc)
            est = sum(_tokens(m) for m in out)
        self.state["discarded"] = n_disc
        return out, {"kept": len(out), "discarded_groups": n_disc, "groups": len(groups),
                     "fired": fired, "est_tokens": round(est)}


class DeepSeekDiscard75(DeepSeekDiscard):
    name = "ds_discard_three_quarters"   # letters only: the server accepts [a-z_] names
    share = 0.75


POLICIES.update({
    DeepSeekDiscard.name: DeepSeekDiscard,
    DeepSeekDiscard75.name: DeepSeekDiscard75,
    StateMem.name: StateMem,
    Acon.name: Acon,
    OpenHandsCondenser.name: OpenHandsCondenser,
    SlidingWindow.name: SlidingWindow,
    ObservationMasking.name: ObservationMasking,
    LLMSummary.name: LLMSummary,
    Hybrid.name: Hybrid,
})
