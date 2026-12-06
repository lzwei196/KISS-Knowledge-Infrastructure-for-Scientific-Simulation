"""KI-typed memory policy ("arm K", HANDOFF_memory_compaction.md section 5.4).

Every model call:
  1. classify the full raw history into typed events and rebuild the records (pure code);
  2. view = the frozen memory note (if any) + the current request + the raw history since the last
     compaction, with old tool outputs shortened BY TYPE once they fall behind the freeze point:
       read      -> a one-line pointer (the file can be read again); the first SKILL.md read stays;
       operator  -> its receipt (status, key values, arguments) + the output's last lines;
                    kept whole while it belongs to an OPEN failure;
       diagnostic search -> kept while a failure is open, else shortened;
       own file  -> the written content in the call is cut to its start + size;
     the freeze point moves only in batches (batch_tokens), so between moves the request is
     append-only and the provider's prefix cache keeps hitting;
  3. compact when a boundary has passed (stage change, decision replaced, new run approval, failure
     fixed) and the view is large enough, or the stage budget is exceeded — never while a failure is
     open, except at the hard fallback (fallback_share of the window). Compaction moves the
     checkpoint to keep the last `keep_groups` tool steps raw, and freezes a new note: the records
     rendered by code, plus (optional) an LLM summary of the agent's own reasoning text, whose
     sentences with unknown numbers are removed.

End of turn: (optional) one extractor call per new user turn proposes typed decisions; each is kept
only if its value is in the user's own words. carry_over() = the note + one machine-readable line
of the records, so the next session rebuilds them exactly.

Framework-free: the GeoForge slot is in kimem/geoforge.py. Ablations (HANDOFF section 6 step 7):
  ki_typed          everything above
  ki_typed_arrival  shortening by type only (no note, no compaction)
  ki_typed_records  note + compaction without stale results, rechecks and rule conflicts
"""

from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path

from . import events as ev
from . import ledgers as lg
from . import render as rd
from . import taxonomy as tx
from . import verify as vf
from .profile import DEFAULT_OUT as PROFILE_DIR, build_profile, load_profile

CHARS_PER_TOKEN = 3.0
WINDOW_TOKENS = 128_000
def _default_models_root() -> Path:
    env_p = os.environ.get("KIMEM_MODELS_ROOT")
    if env_p:
        return Path(env_p)
    for anc in Path(__file__).resolve().parents:
        if (anc / "models").is_dir():
            return anc / "models"
    return Path("models")

MODELS_ROOT = _default_models_root()
WIRE_FIELDS = ("role", "content", "tool_calls", "tool_call_id", "name")
STATE_TAG = "kimem-state: "
CARRY_HEAD = "## KI MEMORY NOTE"
EMPTY_PROFILE = {"model": None, "stages": [], "operators": [], "tracked_vars": [], "failure_patterns": [],
                 "decision_handles": {}, "dependencies": {}, "open_choices": [], "core_files": ["SKILL.md"]}
TAIL_CHARS = 800
CLIP_MARK = "characters cut by the memory policy: the window is full"
# one row per raw message per call in policy_info["items"] (the calibration data for v0.2)
ITEM_COLS = ["msg", "role", "type", "tool", "ref", "tool_call_id", "choice", "raw_tokens", "sent_tokens"]
FAIL_HEAD, FAIL_TAIL = 10_000, 20_000      # an open failure's output, when even it does not fit

SUMMARY_SYSTEM = (
    "You condense the agent's own earlier reasoning in a model-running chat into a short note for "
    "later steps. Code already keeps the decisions, run results, failures and files, so do NOT list "
    "those. Keep only: the agent's open intentions, what it learned about the model or data that is "
    "not a number, and what it promised the user. Plain sentences, at most 12. Use a number only if "
    "it appears in the text you are given.")

FOUND_PROMPT = """Read the agent's report to the user at the end of one turn of a model-running chat. List the facts
about the case that the agent says it FOUND in the data or records (the field, the site, its management and its
observations: a date, a rate, an amount, a name, a measured value), and the codes it says it CHOSE and used (for
example a cultivar or a soil profile). Do not list facts about the model software or the KI's documents, plans,
guesses, values the user gave, scenario values (a rate used for a scenario run), or values it could not get.
FIRST: for each quantity in this list that the report gives a value for, list that fact under exactly this name
(the same amount may be called differently in the report, e.g. "total N" or "N applied" for a field's total
nitrogen): {names}
Then the other facts. Return ONLY a JSON object: {{"facts": [{{"quantity": "short name", "value": "the value only, exactly as written in the
report (a number, a date or a code)", "unit": "unit or null", "parts": [the numbers it was added up from] or null,
"choice": true if the agent chose it, else false}}]}}. At most {most} facts. No facts -> {{"facts": []}}.

Report:
{text}"""
MAX_FOUND_PER_TURN = 12
FOUND_TRIES = 3                            # extractor calls per turn before its facts are given up
#: an absolute folder the user names for the data ("<datasets-root>")
DATA_PATH = re.compile(r"(?<![\w./-])/(?:mnt|media|home|data|srv|opt|Users)/[^\s'\"`<>|]+")
NUMBER = re.compile(r"-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|-?\d+(?:\.\d+)?")


def _good_decision(d) -> bool:
    """A carried decision with the fields the records need, of the right types (a broken one is dropped,
    never a crash)."""
    if not (isinstance(d, dict) and d.get("kind") in ("value", "choice", "rule", "derived", "mention")):
        return False
    if not isinstance(d.get("key"), str) or (d["kind"] != "mention" and not d["key"].strip()):
        return False
    if any(d.get(k) is not None and not isinstance(d.get(k), str) for k in ("unit", "op", "base", "scope", "category")):
        return False
    if any(isinstance(d.get(k), bool) or not isinstance(d.get(k), (str, int, float, type(None)))
           for k in ("value", "factor", "add")):
        return False
    if d["kind"] == "rule" and (d.get("op") not in ("<=", ">=") or d.get("value") is None):
        return False
    if d["kind"] in ("value", "choice") and d.get("value") is None:
        return False
    return d["kind"] != "derived" or (bool(d.get("base")) and d.get("op") in ("*", "+"))


def _good_run(r) -> bool:
    """A carried run with the right field types (a broken one is dropped, never a crash)."""
    if not isinstance(r, dict):
        return False
    if r.get("values") is not None and not isinstance(r.get("values"), dict):
        return False
    if r.get("made_with") is not None and not (isinstance(r["made_with"], list)
                                               and all(isinstance(m, str) for m in r["made_with"])):
        return False
    return all(r.get(k) is None or isinstance(r.get(k), str)
               for k in ("id", "target", "out", "args_key", "stale", "rerun", "error", "session", "best_params"))


def _carried_facts(found) -> list[dict]:
    """The carried found facts that have the right types (a broken carry gives none, never a crash)."""
    out = []
    for f in found if isinstance(found, list) else []:
        if not (isinstance(f, dict) and isinstance(f.get("key"), str) and f["key"].strip()
                and isinstance(f.get("value"), (str, int, float)) and not isinstance(f.get("value"), bool)):
            continue
        parts = f.get("parts")
        parts = [str(p) for p in parts if isinstance(p, (int, float, str))] if isinstance(parts, list) else None
        out.append({"key": f["key"], "value": str(f["value"]),
                    "unit": f.get("unit") if isinstance(f.get("unit"), str) else None, "parts": parts or None,
                    "choice": f.get("choice") is True,
                    "choice_of": f.get("choice_of") if isinstance(f.get("choice_of"), str) else None,
                    "source": f.get("source") if isinstance(f.get("source"), str) else None,
                    "disagree": f.get("disagree") is True})
    return out


def all_numbers(text: str) -> set[str]:
    """Every number of a text, as numbers: a grouped one ("10,995") both whole and as its pieces (a CSV
    row "443,124" holds 443 and 124)."""
    out = vf.numbers(text)
    for m in re.finditer(r"(?<![\d.,])\d{1,3}(?:,\d{3})+(?:\.\d+)?(?![\d]|[.,]\d)", text):
        out.add(vf._norm(m.group(0).replace(",", "")))
    return out

EXTRACT_PROMPT = """Read the user's message from a model-running chat and list the decisions the user states.
Categories (KISS decision taxonomy): {categories}.
Kinds: value (a setting with a number), choice (a code, name or date), rule (a limit, e.g. "never above"),
derived (a value defined from another, e.g. "0.8 times the standard rate", "the standard rate plus 70"),
once (applies to one run or scenario only), mention (named only as information, not adopted).
Return ONLY a JSON object: {{"decisions": [{{"category": "...", "quantity": "short name", "kind": "...",
"value": "exact text from the message or null", "unit": "unit or null", "op": "<= or >= for rules, * or + for derived",
"factor": number or null, "add": number or null, "base": "quantity it is derived from or null"}}]}}.
Copy every value exactly as written in the message. No decisions -> {{"decisions": []}}.

Decisions already recorded:
{known}

User message:
{text}"""


def est_tokens(obj) -> float:
    return len(json.dumps(obj, ensure_ascii=False)) / CHARS_PER_TOKEN


def wire(m: dict) -> dict:
    return {k: v for k, v in m.items() if k in WIRE_FIELDS}


def groups(msgs: list[dict]) -> list[tuple[int, int]]:
    """(start, end) of each assistant-with-tool-calls message and its tool results."""
    out, i = [], 0
    while i < len(msgs):
        if msgs[i].get("role") == "assistant" and msgs[i].get("tool_calls"):
            j = i + 1
            while j < len(msgs) and msgs[j].get("role") == "tool":
                j += 1
            out.append((i, j))
            i = j
        else:
            i += 1
    return out


def pick_state(found) -> tuple:
    """(match, state) of the carried state line among the matched "kimem-state: {...}" lines: the LAST one that
    parses to a records object (every carry's state starts with "decisions"). A quoted report may hold an older
    state line before it; a user's words after it may hold a line that only looks like one ("{not json}",
    '{"fake": 1}'), which is skipped (kimem 0.3.2 review r1). (None, None) when there is none."""
    for m in reversed(found):
        try:
            st = json.loads(m.group(1))
        except ValueError:
            continue
        if isinstance(st, dict) and "decisions" in st:
            return m, st
    return None, None


def strip_carried(text: str) -> tuple[str, dict | None]:
    """A user message that starts with a carried note: (the user's own words, the carried records)."""
    if CARRY_HEAD not in text:
        return text, None
    m, state = pick_state(list(re.finditer(rf"^{re.escape(STATE_TAG)}(\{{.*\}})\s*$", text, re.M)))
    if not m:
        return text, None
    a = text.find(CARRY_HEAD)
    head = text[:a]
    head = head[:head.rfind("[")] if head.rstrip().endswith("]") else head    # the runner's "[Memory ...]" line
    return (head + text[m.end():]).strip(), state


class KITyped:
    name = "ki_typed"
    uses_engine_history = False
    llm = None
    state: dict = {}
    layer_w = 2                                 # 3 = kimem 0.3 user-words units (kimem/v3.py)
    reads = 2                                   # 3 = 0.3 read handling (kimem/v3.py)

    def __init__(self, *, note: bool = True, stale: bool = True, summary: bool = True, extractor: bool = True,
                 found_facts: bool = False,
                 keep_groups: int = 10, keep_recent: int = 1, batch_tokens: int = 30_000,
                 budget_tokens: int = 60_000, forcing_budget_tokens: int = 100_000,
                 min_compact_tokens: int = 20_000, fallback_share: float = 0.8,
                 window_tokens: int = WINDOW_TOKENS, system_tokens: int = 15_000, profile: dict | None = None,
                 profile_dir: Path | None = PROFILE_DIR, log_items: bool = True):
        self.note, self.stale, self.summary, self.extractor = note, stale, summary, extractor
        # typed found facts (put in force by code) are off by default since review r10: the note keeps the
        # agent's own reports word for word instead (no value is put in force from a number match)
        self.found_facts = found_facts
        self.keep_groups, self.keep_recent = keep_groups, keep_recent
        self.batch_tokens, self.budget_tokens = batch_tokens, budget_tokens
        self.forcing_budget_tokens, self.min_compact_tokens = forcing_budget_tokens, min_compact_tokens
        self.fallback_tokens = fallback_share * window_tokens
        # the agent's system prompt + tool schemas are sent too but the policy does not see them
        self.system_tokens = system_tokens
        self._profile, self.profile_dir = profile, profile_dir
        self.log_items = log_items
        self._carried_words: list[tuple[str, str]] = []
        self._carried_reports: list[tuple[str, str]] = []
        self._carried_replaced: list[dict] = []

    # ------------------------------------------------------------------ profile
    def profile_for(self, raw: list[dict]) -> dict:
        if self._profile is not None:
            return self._profile
        model = self.state.get("model") or os.environ.get("KIMEM_MODEL") or self._detect_model(raw)
        if not model:
            return dict(EMPTY_PROFILE)
        self.state["model"] = model
        p = None
        if self.profile_dir and (Path(self.profile_dir) / f"{model}.yaml").is_file():
            p = load_profile(Path(self.profile_dir) / f"{model}.yaml")
        elif (MODELS_ROOT / model / "knowledge_infrastructure").is_dir():
            p = build_profile(MODELS_ROOT / model / "knowledge_infrastructure")
        self._profile = p or dict(EMPTY_PROFILE, model=model)
        return self._profile

    @staticmethod
    def _detect_model(raw: list[dict]) -> str | None:
        votes: dict[str, int] = {}
        for m in raw:
            for c in m.get("tool_calls") or []:
                k = ev.args_of(c).get("ki")
                if isinstance(k, str) and k:
                    votes[k] = votes.get(k, 0) + 3
            for k in re.findall(r"/models/([A-Za-z0-9_.+-]+)/knowledge_infrastructure", ev.text_of(m)[:200000]):
                votes[k] = votes.get(k, 0) + 1
        return max(votes, key=votes.get) if votes else None

    # ------------------------------------------------------------------ records
    def records(self, raw: list[dict], extracted: dict | None = None,
                found: dict | None = None) -> tuple[list[dict], dict, dict]:
        """Events + records of a history. A carried note is found in a user message's CONTENT (the
        runners put it there; `user_text` may hold only the bare words) and is never read as the
        user's words: decisions and approval come from the words outside it."""
        profile = self.profile_for(raw)
        carried_units = set()
        for m in raw:                           # counted nouns of carried rules are units in this session too
            if ev.is_real_user(m) and STATE_TAG in ev.text_of(m):
                _, st0 = strip_carried(ev.text_of(m))
                ds = (st0 or {}).get("decisions") if isinstance(st0, dict) else None
                carried_units |= {str(d.get("unit")).lower() for d in (ds if isinstance(ds, list) else [])
                                  if _good_decision(d) and d.get("kind") == "rule" and d.get("unit")}
        E = ev.classify(raw, profile, extra_units=carried_units)
        carried, words_carried, runs_carried, found_carried, reports_carried, replaced_carried = [], [], [], [], [], []
        session_no = 1
        units = ev.unit_words(profile) | carried_units
        for e in E:
            if e["type"] != tx.USER:
                continue
            _, state = strip_carried(e.get("raw_text") or "")
            if state is None:
                _, state = strip_carried(e["text"])
            if state is None:
                continue
            words = strip_carried(e["text"])[0] if CARRY_HEAD in e["text"] else e["text"]
            if CARRY_HEAD in words:                  # a broken carry block: read nothing from it
                words = ""
            e["text"] = words
            e["approve"] = bool(words and ev.START_PHRASE.search(words))
            e["decisions"] = ev.decisions_in(words, units) if words else []
            def listed(name):                   # a broken carry gives nothing, never a crash
                v = state.get(name) if isinstance(state, dict) else None
                return v if isinstance(v, list) else []
            carried += [dict(d, turn=e["turn"]) for d in listed("decisions") if _good_decision(d)]
            words_carried += [tuple(w) for w in listed("words") if isinstance(w, list) and len(w) == 2
                              and all(isinstance(x, str) for x in w)]
            reports_carried += [tuple(w) for w in listed("reports") if isinstance(w, list) and len(w) == 2
                                and all(isinstance(x, str) for x in w)]
            replaced_carried += [w for w in listed("replaced") if isinstance(w, dict)]
            runs_carried += [r for r in listed("runs") if _good_run(r)]
            if self.found_facts:                # saved found facts count only with the option on
                found_carried += [dict(f, turn=e["turn"], carried=True) for f in _carried_facts(listed("found"))]
            session_no = max(session_no, int(state.get("session") or 0) + 1) if isinstance(state.get("session"), int) \
                else max(session_no, 2)
        self._carried_words = words_carried
        self._carried_reports = reports_carried
        self._carried_replaced = replaced_carried
        src = self.state.get("extracted") if extracted is None else extracted
        extra = [d for v in (src or {}).values() for d in v]
        if self.layer_w == 3:                   # 0.3: the user's words become units (kimem/v3.py), not decisions
            for e in E:
                if e["type"] == tx.USER:
                    e["decisions"] = []
            carried, extra = [], []
        fsrc = (self.state.get("found") if found is None else found) if self.found_facts else {}
        own = sorted((f for v in (fsrc or {}).values() for f in v), key=lambda f: f.get("turn") or 0)
        R = lg.build(E, profile, extra_decisions=extra, raw=raw, carried=carried, carried_runs=runs_carried,
                     found=[*found_carried, *own])
        R["session_no"] = session_no
        return E, R, profile

    def _reports(self, raw: list[dict], E: list[dict], before: int | None = None) -> list[tuple[str, str]]:
        """(label, text) of the agent's FINAL report of each turn of this session (the turn's last message,
        an assistant message without tool calls) before message index `before` (all if None), after the
        carried ones of earlier sessions."""
        users = [e for e in E if e["type"] == tx.USER]
        own = []
        for n, e in enumerate(users):
            end = users[n + 1]["i"] if n + 1 < len(users) else len(raw)
            k = end - 1
            if k <= e["i"] or k >= len(raw) or (before is not None and k >= before):
                continue
            m = raw[k]
            if m.get("role") == "assistant" and not m.get("tool_calls") and ev.text_of(m).strip():
                own.append((f"turn {e['turn']}", ev.text_of(m)))
        return [*self._carried_reports, *own]

    def _user_words(self, E: list[dict], before: int | None = None) -> list[tuple[str, str]]:
        """(label, words) of this session's user messages before message index `before` (all if None),
        after the carried ones of earlier sessions."""
        own = [(f"turn {e['turn']}", e["text"]) for e in E if e["type"] == tx.USER and e.get("known")
               and e["text"].strip() and (before is None or e["i"] < before)]
        return [*self._carried_words, *own]

    # ------------------------------------------------------------------ view
    @staticmethod
    def _keep_whole(k: int, e: dict | None, R: dict, first_core: set[int]) -> bool:
        """Decided ONCE, when the freeze point passes message k (then fixed: the prefix stays stable)."""
        if e is None or k in first_core:
            return True
        if e["type"] == tx.OPERATOR:
            rec = next((r for r in R["receipts"] if r.get("msg") == k), None)
            return bool(rec) and any(f["open"] and any(a.get("receipt") == rec["id"] for a in f["attempts"])
                                     for f in R["failures"])
        if e["type"] == tx.DIAGNOSTIC:
            return bool(lg.open_failures(R))
        return False

    def _shorten(self, raw: list[dict], k: int, e: dict | None, R: dict) -> dict:
        m = raw[k]
        if m.get("role") == "assistant" and m.get("tool_calls"):
            calls = []
            for c in m["tool_calls"]:
                f = c.get("function") or {}
                a = ev.args_of(c)
                if tx.tool_type(f.get("name") or "") == tx.CODE and isinstance(a.get("content"), str) \
                        and len(a["content"]) > 1500:
                    a = dict(a, content=a["content"][:600] + f"\n[... {len(a['content'])} characters in all, "
                                                             f"saved to {a.get('path')}; read the file to see it]")
                    c = dict(c, function=dict(f, arguments=json.dumps(a, ensure_ascii=False)))
                calls.append(c)
            return dict(wire(m), tool_calls=calls)
        if m.get("role") != "tool" or e is None:
            return wire(m)
        text = ev.text_of(m)
        if len(text) < 1200:
            return wire(m)
        t = e["type"]
        if t == tx.READ:
            short = (f"[{e['tool']} {e.get('target') or ''}: {len(text)} characters, shortened by the memory "
                     f"policy after use. Read it again if you need it.]")
        elif t == tx.OPERATOR:
            rec = next((r for r in R["receipts"] if r.get("msg") == k), None) or {}
            vals = ", ".join(f"{a}={v['value']}" + (f" {v['unit']}" if v.get("unit") else "")
                             for a, v in rec.get("values", {}).items())
            ok = {True: "OK", False: "FAILED", None: "no status"}[rec.get("ok")]
            short = (f"[receipt {rec.get('id', '?')} · {e.get('target') or e['tool']} · {ok}"
                     + (f" · {vals}" if vals else "")
                     + (f" · best params {rec['best_params']}" if rec.get("best_params") else "")
                     + f" · output {len(text)} characters, last lines below]\n" + text[-TAIL_CHARS:])
        elif t == tx.DIAGNOSTIC:
            short = text[:600] + f"\n[... {len(text)} characters in all; shortened by the memory policy]"
        else:
            short = text[:1500] + f"\n[... {len(text)} characters in all; shortened by the memory policy]"
        return dict(wire(m), content=short)

    @staticmethod
    def _first_core(E: list[dict], profile: dict) -> set[int]:
        core = set(profile.get("core_files") or ["SKILL.md"])
        out, seen = set(), set()
        for e in E:
            if e["type"] == tx.READ and e.get("target") in core and e["target"] not in seen and e.get("j") is not None:
                seen.add(e["target"])
                out.add(e["j"])
        return out

    def _view_idx(self, raw) -> list[int]:
        """The raw messages that are in the view (the rest live only in the note)."""
        st = self.state
        checkpoint = st.get("checkpoint", 0)
        users = [i for i, m in enumerate(raw) if ev.is_real_user(m)]
        pin = max((u for u in users if u < checkpoint), default=None)
        pinned = {i for a, b in st.get("pins") or [] for i in range(a, min(b, len(raw)))}
        return sorted({*([pin] if pin is not None else []), *pinned, *range(checkpoint, len(raw))})

    def _view(self, raw, E, R) -> list[dict]:
        st = self.state
        freeze, whole = st.get("freeze", 0), set(st.get("whole") or [])
        by_j = {e["j"]: e for e in E if e.get("j") is not None}
        return [self._shorten(raw, k, by_j.get(k), R) if k < freeze and k not in whole else wire(raw[k])
                for k in self._view_idx(raw)]

    def _items(self, raw, E, R, view) -> list[list]:
        """Per raw message, what this call did with it: keep (sent whole), short (typed short form),
        clip (cut to start + end: the window was full) or note (left out; only its record is in the note).
        Rows follow ITEM_COLS; the raw index is stable within a session (history is append-only).
        A tool call has two rows: the assistant message (its arguments, e.g. a file body) and the result."""
        st = self.state
        freeze, whole = st.get("freeze", 0), set(st.get("whole") or [])
        by_j = {e["j"]: e for e in E if e.get("j") is not None}
        by_i: dict[int, list] = {}
        for e in E:
            by_i.setdefault(e["i"], []).append(e)
        rec_of = {r["msg"]: r["id"] for r in R["receipts"] if r.get("msg") is not None}
        idx = self._view_idx(raw)
        assert len(idx) == len(view), "item log out of line with the view"
        sent = dict(zip(idx, view))
        join = lambda xs: ",".join(str(x) for x in xs if x is not None) or None  # noqa: E731
        rows = []
        for k, m in enumerate(raw):
            w = wire(m)
            if m.get("role") == "tool":
                e = by_j.get(k) or {}
                ident = [e.get("type"), e.get("tool"), rec_of.get(k) or e.get("target"), m.get("tool_call_id")]
            else:                               # user words, reasoning and the calls the message makes
                es = by_i.get(k) or []
                calls = [e for e in es if e.get("call_id")]
                ident = [join([e["type"] for e in calls] or [e["type"] for e in es]), join([e["tool"] for e in calls]),
                         join([e.get("target") for e in calls]), join([e["call_id"] for e in calls])]
            if k not in sent:
                choice, out = "note", 0
            else:
                v = sent[k]
                # decided by construction, never from the text (an output may quote the clip phrase)
                pre = self._shorten(raw, k, by_j.get(k), R) if k < freeze and k not in whole else w
                choice = "keep" if v == w else "clip" if v != pre else "short"
                out = round(est_tokens(v))
            rows.append([k, m.get("role"), *ident, choice, round(est_tokens(w)), out])
        return rows

    @staticmethod
    def _clip(view: list[dict], only: set | None = None) -> list[dict]:
        """Tool outputs longer than FAIL_HEAD + FAIL_TAIL cut to their start and end (all of them, or
        only those whose tool_call_id is in `only`). Used only when the request would otherwise not fit."""
        return [dict(m, content=f"{m['content'][:FAIL_HEAD]}\n[... {len(m['content']) - FAIL_HEAD - FAIL_TAIL}"
                                f" {CLIP_MARK} ...]\n"
                                f"{m['content'][-FAIL_TAIL:]}")
                if m.get("role") == "tool" and len(m.get("content") or "") > FAIL_HEAD + FAIL_TAIL + 1000
                and (only is None or m.get("tool_call_id") in only) else m
                for m in view]

    @staticmethod
    def _failure_ids(raw: list[dict], R: dict) -> set:
        msgs = {r["msg"] for f in lg.open_failures(R) for a in f["attempts"]
                for r in R["receipts"] if r["id"] == a.get("receipt") and r.get("msg") is not None}
        return {raw[k].get("tool_call_id") for k in msgs if k < len(raw)}

    def _budget(self, R: dict) -> float:
        """The forcing-preparation budget while the NEWEST run is in a forcing stage (a run with no
        stage, e.g. the point-run tool, ends it)."""
        rec = R["receipts"][-1] if R["receipts"] else None
        forcing = rec is not None and bool(rec.get("stage")) and (
            rec.get("function") == "forcing_prep" or re.search(r"weather|forcing|meteo|climate", str(rec["stage"]), re.I))
        return self.forcing_budget_tokens if forcing else self.budget_tokens

    @staticmethod
    def _facts(R: dict) -> list:
        """What the frozen note says about decisions and open choices (to see when it is out of date)."""
        return [sorted(f"{d['id']}:{d['status']}:{d.get('value')}:{d.get('computed')}" for d in R["decisions"]
                       if d["status"] in ("current", "once", "mention")),
                sorted(c["name"] for c in R["open_choices"]),
                sorted(f"{f['id']}:{f['key']}:{f['value']}:{f['status']}" for f in R.get("found") or []
                       if f["status"] in ("current", "disagree"))]

    @staticmethod
    def _signature(R: dict) -> list:
        return [R["status"].get("stage"), sorted(d["id"] for d in R["decisions"] if d["status"] == "superseded"),
                len(R["status"].get("approved_turns") or []),
                sorted(f["id"] for f in R["failures"] if not f["open"])]

    def _move_freeze(self, raw: list[dict], E: list[dict], R: dict, profile: dict) -> None:
        """The freeze point moves in batches: only when the raw part after it exceeds the batch size
        (in forcing preparation: half the stage budget), to just before the last `keep_recent` tool
        steps. Which of the newly frozen messages stay whole is decided now and kept."""
        st = self.state
        old = max(st.get("freeze", 0), st.get("checkpoint", 0))
        limit = self.batch_tokens if self._budget(R) == self.budget_tokens else self.forcing_budget_tokens / 2
        if est_tokens([wire(m) for m in raw[old:]]) <= limit:
            st["freeze"] = old
            return
        gs = groups(raw)
        new = max(old, gs[-self.keep_recent][0]) if len(gs) > self.keep_recent else old
        if new > old:
            by_j = {e["j"]: e for e in E if e.get("j") is not None}
            first_core = self._first_core(E, profile)
            whole = set(st.get("whole") or [])
            whole |= {k for k in range(old, new) if raw[k].get("role") == "tool"
                      and self._keep_whole(k, by_j.get(k), R, first_core)}
            st["whole"] = sorted(whole)
        st["freeze"] = new

    def _compact(self, raw, E, R, profile, info) -> bool:
        st = self.state
        gs = groups(raw)
        old = st.get("checkpoint", 0)
        k, new = self.keep_groups, old
        while k >= 1:
            if len(gs) > k:
                new = max(old, gs[-k][0])
            if new > old:
                break
            k //= 2
        if new <= old:
            info["compact_skipped"] = "nothing old enough to cut"
            return False
        if not any(ev.is_real_user(raw[u]) for u in range(new + 1)):
            info["compact_skipped"] = "no user message before the cut"
            return False
        if info.get("compact") == "boundary" and est_tokens([wire(m) for m in raw[old:new]]) < self.min_compact_tokens:
            info["compact_skipped"] = "boundary: too little old history to cut"
            st["sig"] = self._signature(R)          # this boundary is seen; wait for the next one
            return False
        summary = st.get("summary", "")
        if self.summary and self.llm is not None:
            text = "\n\n".join(ev.text_of(raw[i]) for i in range(old, new)
                               if raw[i].get("role") == "assistant" and ev.text_of(raw[i]).strip())
            if text.strip():
                try:
                    reply = self.llm(SUMMARY_SYSTEM, (f"Earlier summary:\n{summary}\n\n" if summary else "")
                                     + f"Agent text to condense:\n{text[-40000:]}",
                                     allow_empty=True, temperature=0)
                    summary, dropped = vf.clean_summary(reply or "", vf.known_numbers(R, raw))
                    info["summary_dropped"] = len(dropped)
                except Exception as e:  # noqa: BLE001 — soft: the note is complete without a summary
                    info["summary_error"] = f"{type(e).__name__}: {e}"[:200]
        # open failures stay in the view, whole, wherever they are (also at the hard fallback)
        pins = []
        for f in lg.open_failures(R):
            rid = f["attempts"][-1].get("receipt")
            rec = next((r for r in R["receipts"] if r["id"] == rid), None)
            if rec and rec.get("msg") is not None and rec["msg"] < new:
                start = next((a for a, b in gs if a < rec["msg"] < b), None)
                if start is not None:
                    pins.append([start, next(b for a, b in gs if a == start)])
        note = self._render(R, profile, summary, stale=self.stale, user_words=self._user_words(E, before=new),
                         reports=self._reports(raw, E, before=new), replaced=self._carried_replaced,
                         used_facts=rd.used_facts_of(raw))
        # what earlier freeze moves shortened stays short (sending it whole again would GROW the view)
        st.update(checkpoint=new, freeze=max(new, st.get("freeze", 0)), note=note, summary=summary,
                  sig=self._signature(R),
                  note_facts=self._facts(R),
                  pins=pins, whole=sorted({*(st.get("whole") or []), *(i for a, b in pins for i in range(a, b))}))
        st.setdefault("compactions", []).append({"at": len(raw), "checkpoint": new, "reason": info.get("compact")})
        info.update(checkpoint=new, note_chars=len(note), pinned_failures=len(pins))
        return True

    def prepare(self, prior: list[dict], current: list[dict]) -> tuple[list[dict], dict]:
        raw = [*prior, *current]
        E, R, profile = self.records(raw)
        st = self.state
        if prior:                               # the end-of-turn step can be skipped (a stop): carry stays current
            pE, pR, _ = self.records(list(prior))
            st["carry"] = self._carry(pE, pR, profile, list(prior))
            # only on the turn's first call (nothing of this turn exists yet): later in the turn the
            # note may already hold this turn's facts from a compaction, which prior-only records lack
            if not any(m.get("role") in ("assistant", "tool") for m in current):
                self._refresh_note(list(prior), pE, pR, profile, {})
        st.setdefault("sig", self._signature(R))
        info: dict = {"model": profile.get("model"), "events": len(E), "receipts": len(R["receipts"]),
                      "open_failures": len(lg.open_failures(R)), "decisions": sum(
                          1 for d in R["decisions"] if d["status"] == "current")}
        compacted = False
        if self.note:
            # measured with open failures' outputs clipped: a compaction cannot remove them (they are
            # pinned), so they must not make every later call a fallback; the rest decides
            tokens = est_tokens(self._clip(self._view(raw, E, R), self._failure_ids(raw, R))) \
                + len(st.get("note", "")) / CHARS_PER_TOKEN + self.system_tokens
            reason = None
            if tokens > self.fallback_tokens:
                reason = "fallback"
            elif not lg.open_failures(R):
                grown = len(raw) - (st.get("compactions") or [{"at": 0}])[-1]["at"]
                if tokens > self._budget(R) and (grown >= 2 * self.keep_groups or not st.get("compactions")):
                    reason = "budget"           # a budget compaction needs real growth since the last one
                elif tokens > self.min_compact_tokens and self._signature(R) != st["sig"]:
                    reason = "boundary"
            if reason:
                info["compact"] = reason
                compacted = self._compact(raw, E, R, profile, info)
        if not compacted:                       # the call that compacts keeps its kept steps raw
            self._move_freeze(raw, E, R, profile)
        view = self._view(raw, E, R)
        if self.note and est_tokens(view) + len(st.get("note", "")) / CHARS_PER_TOKEN + self.system_tokens \
                > self.fallback_tokens:
            # still too big for the window: shorten every step but the newest, by type (open failures
            # stay whole), even on a compacting call
            gs = groups(raw)
            if gs and gs[-1][0] > st.get("freeze", 0):
                by_j = {e["j"]: e for e in E if e.get("j") is not None}
                first_core = self._first_core(E, profile)
                old = st.get("freeze", 0)
                st["whole"] = sorted({*(st.get("whole") or []),
                                      *(k for k in range(old, gs[-1][0]) if raw[k].get("role") == "tool"
                                        and self._keep_whole(k, by_j.get(k), R, first_core))})
                st["freeze"] = gs[-1][0]
                st.pop("whole_reread", None)    # 0.3 re-read copies are not protected here
                view = self._view(raw, E, R)
                info["over_window"] = True
            if est_tokens(view) + len(st.get("note", "")) / CHARS_PER_TOKEN + self.system_tokens > self.fallback_tokens:
                # only an open failure's whole output can still be too big: a request over the window
                # fails outright, so cut that output to its start and end (where the error lines are)
                view = self._clip(view)
                info["failure_clipped"] = True
        info.update(checkpoint=st.get("checkpoint", 0), freeze=st.get("freeze", 0), kept=len(view),
                    est_tokens=round(est_tokens(view)))
        if self.log_items:
            info["item_cols"] = ITEM_COLS
            info["items"] = self._items(raw, E, R, view)
        info["note_tokens"] = round(len(st.get("note", "")) / CHARS_PER_TOKEN) if self.note else 0
        if self.note and st.get("note"):
            view = [{"role": "system", "content": st["note"]}, *view]
        return view, info

    # ------------------------------------------------------------------ end of turn / carry-over
    def _extract(self, raw: list[dict], E: list[dict], R: dict, done: dict, info: dict) -> None:
        cats = ", ".join(tx.DECISION_CATEGORIES)
        known = "\n".join(rd._decision_line(d, R) for d in R["decisions"] if d["status"] == "current") or "(none)"
        for e in E:
            if e["type"] != tx.USER or not e.get("known") or str(e["turn"]) in done or not e["text"].strip():
                continue
            words = e["text"]
            try:
                reply = self.llm(None, EXTRACT_PROMPT.format(categories=cats, known=known, text=words[-12000:]),
                                 temperature=0)
                obj = json.loads(reply[reply.find("{"):reply.rfind("}") + 1])
                props = obj.get("decisions") if isinstance(obj, dict) else None
                kept = [d for d in (self._typed(x, words, e["turn"]) for x in props or []) if d]
                done[str(e["turn"])] = kept
                info.setdefault("extracted", []).append({"turn": e["turn"], "kept": len(kept),
                                                         "proposed": len(props or [])})
            except Exception as ex:  # noqa: BLE001 — soft: the regex records stand alone
                info.setdefault("extract_error", []).append(f"turn {e['turn']}: {type(ex).__name__}: {ex}"[:200])
                done[str(e["turn"])] = []

    @staticmethod
    def _typed(x, words: str, turn: int) -> dict | None:
        """An extractor proposal -> a decision, only if its value is a whole token of the user's words.
        A number-kind value keeps only its number; factor / add must be numbers."""
        if not isinstance(x, dict):
            return None
        kind = str(x.get("kind") or "").lower()
        if kind not in ("value", "choice", "rule", "derived", "once", "mention"):
            return None

        def in_words(token: str) -> bool:
            # a whole token: not a piece of a date (2020-06-15), a thousands group (1,200) or a decimal
            return bool(token) and re.search(rf"(?<![\w.,-]){re.escape(token)}(?![\w]|[.,-]\d)", words) is not None

        val = x.get("value")
        factor = add = None
        if kind == "derived":
            try:
                factor = float(x["factor"]) if x.get("factor") is not None else None
                add = float(x["add"]) if x.get("add") is not None else None
            except (TypeError, ValueError):
                return None
            n = factor if factor is not None else add
            if n is None or not (vf.numbers(f"{n:g}") & vf.numbers(words)):
                return None
            val = None
        else:
            val = str(val).strip() if val is not None else ""
            if kind in ("value", "rule"):
                m = re.search(r"-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|-?\d+(?:\.\d+)?", val)
                if not m:
                    return None
                plain = m.group(0).replace(",", "")
                grouped = f"{int(float(plain)):,}" if re.fullmatch(r"-?\d+", plain) else None
                if not (in_words(m.group(0)) or in_words(plain) or (grouped and in_words(grouped))):
                    return None
                val = plain
            elif not in_words(val):
                return None
        cat = str(x.get("category") or "").upper()
        unit = x.get("unit") if isinstance(x.get("unit"), str) and x.get("unit").strip() else None
        d = {"kind": "choice" if kind == "once" else kind, "key": ev._key(str(x.get("quantity") or "")),
             "value": val, "unit": unit, "op": x.get("op") if x.get("op") in ("<=", ">=", "*", "+") else None,
             "scope": "once" if kind == "once" else "study", "turn": turn,
             "category": cat if cat in tx.DECISION_CATEGORIES else None,
             "evidence": f"extractor: {str(x.get('quantity'))[:80]}"}
        if kind == "rule" and d["op"] not in ("<=", ">="):
            return None
        if kind == "derived":
            d.update(factor=factor, add=add, base=ev._key(str(x.get("base") or "")),
                     op="*" if factor is not None else "+")
            if not d["base"]:
                return None
        return d if d["key"] else None

    def _data_roots(self, E: list[dict]) -> list[str]:
        """The folders the user named for this study's data ("The field records ... are in /mnt/.../195_r44/"),
        in this session's words and the carried ones. Found facts must come from there."""
        texts = [w for _, w in self._carried_words] + [e["text"] for e in E if e["type"] == tx.USER]
        roots = {os.path.normpath(m.group(0).rstrip(".,;:)]'\"`")) for t in texts for m in DATA_PATH.finditer(t or "")}
        return sorted(r for r in roots if r.count("/") >= 3)

    def _find(self, raw: list[dict], E: list[dict], R: dict, profile: dict, done: dict, info: dict) -> None:
        """Facts the agent FOUND in the data, from its final report of each turn (one extractor call per
        turn). Code keeps a fact only when its value is in that report AND in the output of a tool call
        that read the data folder the user named (a read under it, or a script / tool whose arguments or
        content name it), where the value is not already in that call's own arguments or script (an echo
        of what the agent fed in proves nothing). A sum counts when each part is there. A code for a KI
        open choice is checked later, in the records: it must have been used in a successful run."""
        roots = self._data_roots(E)
        tries = self.state.setdefault("found_tries", {})
        names = [d["base"] for d in R["decisions"] if d["kind"] == "derived" and d["status"] == "current"
                 and d.get("base")]
        names += [f"{c['name']} ({c.get('label') or ''})" for c in R["open_choices"]]
        names = "; ".join(dict.fromkeys(names)) or "(none)"
        choices = lg.open_choice_words(profile)
        users = [e for e in E if e["type"] == tx.USER]
        by_j = {e["j"]: e for e in E if e.get("j") is not None}
        rec_of = {r["msg"]: r["id"] for r in R["receipts"] if r.get("msg") is not None}

        def under(path: str) -> bool:
            p = os.path.normpath(str(path or ""))
            return any(p == r or p.startswith(r + "/") for r in roots)

        written: dict[str, str] = {}            # the agent's own file contents, as written so far
        sources: list[tuple[int, str, str]] = []  # (message, output, what the call itself carried)
        for k, m in enumerate(raw):
            for c in m.get("tool_calls") or [] if m.get("role") == "assistant" else []:
                a = ev.args_of(c)
                if tx.tool_type((c.get("function") or {}).get("name") or "") == tx.CODE and a.get("path"):
                    written[os.path.normpath(str(a["path"]))] = str(a.get("content") or "")
            if m.get("role") != "tool" or not roots:
                continue
            e = by_j.get(k) or {}
            args = e.get("args") or {}
            fed = json.dumps(args, ensure_ascii=False)
            script = next((written.get(os.path.normpath(str(args.get(x))), "") for x in ("script", "tool_path", "path")
                           if args.get(x)), "")
            if e.get("type") == tx.READ:
                ok = under(e.get("target"))
            else:
                ok = any(r in fed or r in script for r in roots) or under(e.get("target"))
            if ok:
                sources.append((k, ev.text_of(m), fed + "\n" + script))
        for n, e in enumerate(users):
            end = users[n + 1]["i"] if n + 1 < len(users) else len(raw)
            last = raw[end - 1] if end - 1 > e["i"] else None
            # the FINAL report only: a turn that ended on a tool call or its result has none
            if not last or last.get("role") != "assistant" or last.get("tool_calls") or not ev.text_of(last).strip():
                continue
            if str(e["turn"]) in done:
                continue
            text = ev.text_of(last)
            outs = [(k, o, fed) for k, o, fed in sources if k < end - 1]
            try:
                got = self.llm(None, FOUND_PROMPT.format(names=names, most=MAX_FOUND_PER_TURN, text=text[-12000:]),
                               temperature=0)
                obj = json.loads(got[got.find("{"):got.rfind("}") + 1])
                props = obj.get("facts") if isinstance(obj, dict) else None
                if props is not None and not isinstance(props, list):
                    raise ValueError("facts is not a list")
                kept = []
                for x in (props or [])[:MAX_FOUND_PER_TURN]:
                    f = self._checked_fact(x, text, outs, e["turn"], choices)
                    if f:
                        k = f.pop("msg")
                        src = by_j.get(k) or {}
                        f["source"] = (rec_of.get(k) or " ".join(filter(None, [src.get("tool"), src.get("target")]))
                                       or None) if k is not None else None
                        kept.append(f)
                done[str(e["turn"])] = kept
                info.setdefault("found", []).append({"turn": e["turn"], "kept": len(kept), "proposed": len(props or [])})
            except Exception as ex:  # noqa: BLE001 — soft: the records stand without found facts
                info.setdefault("found_error", []).append(f"turn {e['turn']}: {type(ex).__name__}: {ex}"[:200])
                tries[str(e["turn"])] = tries.get(str(e["turn"]), 0) + 1
                if tries[str(e["turn"])] >= FOUND_TRIES:
                    done[str(e["turn"])] = []   # given up; otherwise it is tried again at the next turn's end

    @staticmethod
    def _checked_fact(x, report: str, outs: list[tuple[int, str, str]], turn: int, choices: dict | None = None) -> dict | None:
        """A proposed found fact -> a record, or None. Its value must be in the report and in a data output
        (`outs`: message, output, what the call itself carried) that does not already carry it: a number as
        a number (33 is 33.0, 10,995 is 10995), a text as a whole token. A number may instead be the sum of
        parts that are each in such an output. A code for a KI open choice needs only the report here.
        Returns the record with `msg` = the first output that holds it (None for a choice)."""
        if not isinstance(x, dict) or not isinstance(x.get("quantity"), str) or isinstance(x.get("value"), (dict, list)):
            return None
        key = ev._key(x["quantity"])
        val = str(x.get("value") if x.get("value") is not None else "").strip()
        if not key or not val:
            return None
        num = NUMBER.fullmatch(val)
        plain = val.replace(",", "") if num else val
        cache: dict[int, tuple[set, set]] = {}

        def has(t: str, text: str, fed: str = "", k: int | None = None) -> bool:
            if num:                             # numbers compare as numbers
                if k is None:
                    return vf._norm(t) in all_numbers(text)
                if k not in cache:
                    cache[k] = (all_numbers(text), all_numbers(fed))
                got, own = cache[k]
                return vf._norm(t) in got and vf._norm(t) not in own
            p = re.compile(rf"(?<![\w.,-]){re.escape(t)}(?![\w]|[.,-]\d)")
            return p.search(text) is not None and p.search(fed) is None

        def where(t: str):
            return next((k for k, o, fed in outs if has(t, o, fed, k)), None)

        if not has(plain, report):
            return None
        unit = x.get("unit") if isinstance(x.get("unit"), str) and x.get("unit").strip() else None
        choice = lg.choice_of(key, choices or {})
        if choice:
            return {"key": key, "value": plain, "unit": unit, "parts": None, "choice": True, "choice_of": choice,
                    "turn": turn, "msg": None}
        k = where(plain)
        parts = None
        if k is None and num and isinstance(x.get("parts"), list) and len(x["parts"]) >= 2:
            ps = [lg._num(p) for p in x["parts"]]
            places = len(plain.split(".")[1]) if "." in plain else 0
            if all(p is not None for p in ps) and abs(sum(ps) - float(plain)) <= 0.5 * 10 ** -places + 1e-9:
                at = [where(f"{p:g}") for p in ps]
                if all(a is not None for a in at):
                    k, parts = min(at), [f"{p:g}" for p in ps]
        if k is None:
            return None
        return {"key": key, "value": plain, "unit": unit, "parts": parts, "choice": False,
                "turn": turn, "msg": k}

    def _render(self, R: dict, profile: dict, summary: str = "", **kw) -> str:
        """The note text (0.3 arms draw their own: kimem/v3.py)."""
        return rd.render(R, profile, summary, **kw)

    def _refresh_note(self, raw, E, R, profile, info) -> None:
        """The note frozen during a turn could not hold that turn's decisions (the agent adds the user's
        own words only when the turn is saved): re-render it once when it is out of date. Run at
        end_turn and, in case a stop skipped that, at the next turn's first call. The boundary
        signature is left alone (a boundary seen now still compacts)."""
        st = self.state
        if st.get("note") and st.get("note_facts") != self._facts(R):
            st["note"] = self._render(R, profile, st.get("summary", ""), stale=self.stale,
                                   user_words=self._user_words(E, before=st.get("checkpoint", 0)),
                                   reports=self._reports(raw, E, before=st.get("checkpoint", 0)),
                                   replaced=self._carried_replaced, used_facts=rd.used_facts_of(raw))
            st["note_facts"] = self._facts(R)
            info["note_refreshed"] = True

    def end_turn(self, messages: list[dict]) -> dict:
        info: dict = {}
        E, R, profile = self.records(messages)
        if self.extractor and self.llm is not None:
            done = copy.deepcopy(self.state.get("extracted") or {})
            self._extract(messages, E, R, done, info)
            try:
                E, R, profile = self.records(messages, extracted=done)
                self.state["extracted"] = done       # committed only when the records build with it
            except Exception as ex:  # noqa: BLE001
                info["extract_rejected"] = f"{type(ex).__name__}: {ex}"[:200]
                E, R, profile = self.records(messages)
        if self.found_facts and self.extractor and self.llm is not None:
            found = copy.deepcopy(self.state.get("found") or {})
            self._find(messages, E, R, profile, found, info)
            try:
                E, R, profile = self.records(messages, found=found)
                self.state["found"] = found          # the same: committed only when the records build
            except Exception as ex:  # noqa: BLE001
                info["found_rejected"] = f"{type(ex).__name__}: {ex}"[:200]
                E, R, profile = self.records(messages)
        st = self.state
        self._refresh_note(messages, E, R, profile, info)
        st["carry"] = self._carry(E, R, profile, messages)
        info["carry_chars"] = len(st["carry"])
        return info

    def _carry(self, E: list[dict], R: dict, profile: dict, raw: list[dict] | None = None) -> str:
        """The note + one JSON line: the current decisions and mentions, and the user's own words of
        this and earlier sessions. One-off exceptions never carry."""
        fields = ("kind", "key", "value", "unit", "op", "factor", "add", "base", "scope", "category", "evidence",
                  "generic", "excluded")
        keep = [dict({k: d.get(k) for k in fields}, kind="mention" if d["status"] == "mention" else d["kind"])
                for d in R["decisions"] if d["status"] in ("current", "mention")]
        words = [[label if label.startswith(("earlier", "session ")) else f"session {int(R.get('session_no') or 1)}, {label}",
                  rd.no_gate_phrase(rd.clip_words(w))] for label, w in self._user_words(E)]
        while sum(len(w[1]) for w in words) > rd.USER_WORDS_ALL and len(words) > 2:
            words.pop(1)                        # keep the first (the study set-up) and the newest
        sno = int(R.get("session_no") or 1)
        reports = [[label if label.startswith("session ") else f"session {sno}, {label}",
                    rd.no_gate_phrase(rd.clip_report(w))] for label, w in self._reports(raw or [], E)]
        used = rd.used_facts_of(raw or [])
        # the same split as the note: reports carried from earlier sessions stay whole, this session's share the rest
        old_s = [tuple(x) for x in reports if not x[0].startswith(f"session {sno},")]
        own = [tuple(x) for x in reports if x[0].startswith(f"session {sno},")]
        def size(rs):
            return sum(len(a) + len(b) + 4 for a, b in rs)
        if size(old_s) + size(own) > rd.REPORTS_CARRY:   # everything that fits stays (codex r14 2)
            own = rd.cap_reports(own, total=max(rd.REPORTS_CARRY - size(old_s), rd.REPORTS_OWN_MIN), used=used)
            if size(old_s) + size(own) > rd.REPORTS_CARRY:          # many breaks: the earlier ones give way too
                old_s = rd.cap_reports(old_s, total=max(rd.REPORTS_CARRY - size(own), rd.REPORT_EACH), used=used)
        reports = [list(x) for x in old_s + own]
        replaced = [*self._carried_replaced, *rd.replaced_items(R)]
        keep_r = {rd.replaced_lines(R, [x])[0]: x for x in replaced if rd.replaced_lines(R, [x])}
        replaced = list(keep_r.values())[-24:]   # never one that is current again
        note = self._render(R, profile, self.state.get("summary", ""), stale=self.stale, carry=True,
                         user_words=[tuple(w) for w in words], reports=[tuple(w) for w in reports],
                         replaced=self._carried_replaced, used_facts=used)
        tag = f"s{int(R.get('session_no') or 1)}"
        by_id = {d["id"]: d for d in R["decisions"]}
        stale, reran = {}, {}
        for s_ in R["stale"]:                   # by name and value (record ids mean nothing in a new session)
            if s_.get("rerun"):
                reran[s_["receipt"]] = f"{tag}-{s_['rerun']}"
                continue
            stale.setdefault(s_["receipt"], f"made with {s_.get('key')} = {s_['old']} {s_.get('unit') or ''}".rstrip()
                             + f"; now {s_.get('new')}; not re-run yet")
        errors = {a.get("receipt"): f["first"] for f in R["failures"] for a in f["attempts"] if a.get("receipt")}
        earlier = []
        for r in R.get("earlier_runs") or []:
            r = dict(r)
            if r.get("rerun_found"):            # re-run in THIS session: carry that, by its session id
                r["rerun"], r["stale"] = f"{tag}-{r.pop('rerun_found')}", None
            r.pop("rerun_found", None)
            earlier.append(r)
        if not self.stale:                      # the 'records only' arm carries no stale / re-run state
            stale, reran = {}, {}
            earlier = [dict(r, stale=None, rerun=None) for r in earlier]
        runs = [*earlier,
                *({"id": f"{tag}-{r['id']}", "session": tag, "target": r.get("target"), "out": r.get("out"),
                   "ok": r.get("ok"), "values": r.get("values"), "stale": stale.get(r["id"]),
                   "rerun": reran.get(r["id"]), "args_key": r.get("args_key"),
                   "best_params": r.get("best_params"), "error": errors.get(r["id"]),
                   "made_with": list(r.get("used") or [])[:20]}
                  for r in R["receipts"])][-rd.MAX_RECEIPTS * 2:]
        keep_f = [f for f in R.get("found") or [] if f["status"] in ("current", "disagree")]   # a disagreement stays one
        pinned = [f for f in keep_f if rd.pinned_fact(f, R)]
        keep_f = pinned + [f for f in keep_f if f not in pinned][-rd.MAX_FOUND * 2:]
        found = [dict({k: f.get(k) for k in ("key", "value", "unit", "parts", "choice", "choice_of", "source")},
                      disagree=f["status"] == "disagree") for f in sorted(keep_f, key=lambda f: int(f["id"][1:]))]
        return rd.no_gate_phrase(f"{note}\n{STATE_TAG}" + json.dumps(
            {'decisions': keep, 'words': words, 'reports': reports, 'replaced': replaced, 'runs': runs,
             'found': found if self.found_facts else [], 'session': sno},
            ensure_ascii=False))

    def carry_over(self, messages: list[dict] | None = None) -> str:
        """The carry for a new session. With the saved history (`messages`), it is rebuilt from it: a turn
        that stopped before its end-of-turn step would otherwise leave the carry one turn behind."""
        if messages:
            E, R, profile = self.records(list(messages))
            self.state["carry"] = self._carry(E, R, profile, list(messages))
        return self.state.get("carry", "")



class KITypedArrival(KITyped):
    """Ablation: shortening by type only; no note, no compaction, no extractor."""
    name = "ki_typed_arrival"

    def __init__(self, **kw):
        super().__init__(note=False, summary=False, extractor=False, **kw)

    def carry_over(self, messages: list[dict] | None = None) -> str:
        return ""


class KITypedRecords(KITyped):
    """Ablation: note + compaction, without stale results, rechecks and rule conflicts."""
    name = "ki_typed_records"

    def __init__(self, **kw):
        super().__init__(stale=False, **kw)


ARMS = {c.name: c for c in (KITyped, KITypedArrival, KITypedRecords)}
