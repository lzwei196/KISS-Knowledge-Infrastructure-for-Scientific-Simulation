"""kimem 0.3, Layer W: the user's words kept as sentence units (docs/PLAN_v0.3.md).

Adapted from StateMem (arXiv 2608.19652; our port: work/api_agent/memory_methods.py class StateMem): one encoder
call per rule turn proposes ADD / SUPERSEDE / ... operations on sentence units; a Rechecker flags dependents.
ADAPTATIONS (plan sections 3-9): units carry optional typed attachments of five simple kinds; every entry is
checked by code against the user's own words before it is applied (spans, numbers, choices, shape, reject cues);
a replacement is checked BEFORE its target is retired (StateMem.apply retires first); derived values are
recomputed by code; the store keeps an append-only change log stamped with positions (session, turn) so the
state at any position can be replayed; request groups keep one-off rules alive through gate answers and approvals.
Pure functions over plain dicts; no model call happens here (the caller passes the encoder reply text).
"""

from __future__ import annotations

import copy
import json
import re
import unicodedata
from decimal import Decimal, InvalidOperation

from . import events as ev
from . import ledgers as lg
from . import taxonomy as tx

UNIT_KINDS = ("setting", "prohibition", "not_adopted", "procedure_once")
OPS = ("add", "supersede", "withdraw", "repeat", "adopt_proposal")
STATUSES = ("active", "unclear", "recheck", "superseded", "withdrawn", "expired")
ATT_KINDS = ("value", "choice", "bound", "derived", "range")
LIVE = ("active", "unclear", "recheck")
MAX_SPAN = 300
MAX_CONTENT = 600

# ----------------------------------------------------------------------------- the encoder prompt (plan 5.3)

ENCODER_PROMPT_V3 = """You keep the rule list of a model-running study (process-based models: crop, hydrology). After each user
message you update the list. You only record what the USER says. The agent's proposal is shown so you can
understand a short "yes" or "use that"; never record anything from it unless the user clearly accepts it in
this message.

## Rules recorded so far
{units}

## Names already used (reuse them exactly for the same thing)
{known_topics}

## The agent's last proposal before this message
{proposal}

## The user's message
{user_words}

## Your job
Return one JSON object {{"request": "new" | "same", "entries": [...]}}.
"request": "new" if this message asks for a new step or new runs; "same" if it only answers the agent's
questions about the request still open, adds details to it or approves it.
Each entry is one operation, named in its "op" field:
- "add": a new rule the user states.
- "supersede": the user changes an existing rule ("now", "instead", "change of plan", "correction", "no longer",
  "use X, not Y"). Give "targets": [ids of rules listed above] and the new rule. Targets are always ids from the
  list above, never entries of this reply. If the user corrects himself inside this same message ("use 120;
  correction, use 150"), give only ONE add with the final value.
- "withdraw": the user drops an existing rule with nothing in its place. Give "targets".
- "repeat": the user restates an existing rule with the same meaning. Give "targets": [id].
- "adopt_proposal": the user accepts something from the agent's proposal in words ("yes, use that", "go with
  your 1000 trials"). Give the new rule, the user's words that accept it, and the proposal words it accepts.
Each entry has (example: {{"op": "add", "kind": "setting", "topic": "warm-up", "lifetime": "study",
"applies_to": "all", "priority": "hard", "category": "TEMPORAL_CONFIG", "content": "...", "spans": ["..."],
"values": [...]}}; a repeat needs only {{"op": "repeat", "targets": ["s1-U4"], "spans": ["..."]}}):
- "op": "add" | "supersede" | "withdraw" | "repeat" | "adopt_proposal" (never put these words in "kind").
- "content": ONE short sentence (at most 300 characters), as close to the user's words as possible. Keep
  conditions, anchors and examples IN the sentence ("2 years immediately before each run's scored period; for a
  normal run that is 1993-1994"). Keep HOW and WITH WHAT as well as WHAT: the tools, steps, checks and folders the
  user names for it ("weather from CMFD with the KI's CMFD converter, then its weather validator, saved under
  inputs/"), not only "the weather is CMFD". If one sentence of the user holds a lasting rule AND a step for this
  message only ("settings stay as written; record them now before the plan is signed"), give two entries: the
  lasting rule (setting) and the step (procedure_once).
- "kind": "setting" (a rule to follow), "prohibition" ("do not", "never", "not allowed": still binding),
  "not_adopted" (an option the user considered or mentioned but did NOT choose: "we thought about 3 years, but
  keep 2" gives a setting "2 years" AND a not_adopted "3 years"), "procedure_once" (a step only for the runs this
  message asks for: "run it with --n 1000", "save it under outputs/wet"; also any instruction about this message's
  step only - "prepare the inputs now", "do not run anything yet", "calibrate only in this step" - and any request
  to report or tell something - "tell me the basin area", "report KGE and NSE"). Only rules meant for the whole
  study (or for one scenario of it) are "setting" or "prohibition".
- "topic": short name of the quantity or subject; reuse a name from the list above when it is the same thing.
- "lifetime": "study" or "once" (once = only for the runs this message asks for).
- "applies_to": "all", or the ONE named scenario / case of the study it is for ("validation-only run", "dry scenario",
  "reduced-N scenario"). A rule for every run is "all".
- "operation": "all", or the ONE kind of step it is for: "calibration", "validation", "simulation", "input
  preparation", "analysis" ("every calibration uses KGE" -> "calibration"; "every run has a 2-year warm-up" -> "all").
- "priority": "hard" (a must) or "soft" (a preference).
- "category": one of {categories}, or null.
- "spans": the exact pieces of the user's message that state this rule, copied character for character, each at
  most 300 characters; several pieces are allowed. For adopt_proposal also "proposal_spans" from the proposal.
- "values" (optional): typed values, ONLY of these kinds:
    value (a number with its unit), choice (a code, name, date or path), bound (a limit: op "<=" or ">="),
    derived (op "*" factor or "+" add, of the rule with id "base_ref"), range ("start" and "end" of ONE period).
  Each value names "span_idx": the spans (0-based) it comes from, and "raw": the value as written. Write each
  value exactly in this shape:
    {{"kind": "value", "key": "dry precipitation factor", "value": "0.8", "unit": null, "raw": "0.8 times",
     "span_idx": [0]}}
    {{"kind": "range", "key": "calibration period", "start": "1995-01-01", "end": "2002-12-31",
     "raw": "1995-01-01 to 2002-12-31", "span_idx": [0]}}
    {{"kind": "derived", "key": "reduced nitrogen rate", "op": "*", "factor": "0.7", "base_ref": "s1-U3",
     "unit": "kg N/ha", "raw": "0.7 times the standard rate", "span_idx": [0]}}
  NEVER give an example as a value of its own (the 1993-1994 of "a normal run uses 1993-1994" stays in the
  sentence only). A range is ONE value with start and end ("1995-01-01 to 2002-12-31"), never two values.
- "derived_from" / "coupled_with": ids of rules this one depends on; for an entry added in this same reply use
  "new:<index>" (0-based index in "entries").
Do not add a rule that is already in the list with the same meaning: use "repeat". Do not invent numbers.
Also return "no_rule": the exact pieces of the user's message that state NO rule at all (greetings, explanations,
questions to you, context the user only describes), so every part of the message is accounted for.
Return {{"entries": []}} if the message states no rule."""


class EncodeError(Exception):
    """The reply could not be used at all (no JSON object, entries not a list): the turn stays pending."""


# ----------------------------------------------------------------------------- text helpers (plan 5.4 F1, F2)

_DASHES = dict.fromkeys(map(ord, "‐‑‒–—―−"), "-")
_QUOTES = {ord("‘"): "'", ord("’"): "'", ord("“"): '"', ord("”"): '"', ord("×"): "x"}


def fold(text: str) -> str:
    """F1: the form used for matching only (NFKC, lower case, straight quotes, '-' dashes, 'x', one space)."""
    t = unicodedata.normalize("NFKC", str(text or ""))
    t = t.translate(_DASHES).translate(_QUOTES).lower()
    t = re.sub(r"[\s   ]+", " ", t)
    return t.strip()


_WORDNUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
            "ten": 10, "eleven": 11, "twelve": 12}
_DATE = re.compile(r"(?<![\w-])(\d{4})-(\d{2})-(\d{2})(?![\w-])")
# a full stop right after a number ends the sentence ("Set factor to 0.85."); a dot followed by a letter, digit or dot
# ("1.2.3", "0.85.txt", "2003..2010") still means the number is part of something else (final review 2026-11-17)
_YEARS = re.compile(r"(?<![\w.-])((?:1[89]|20)\d\d)\s*(?:-|to)\s*((?:1[89]|20)\d\d)(?![\w-]|\.[\w.])")
_GROUPED = re.compile(r"(?<![\w.,])(-?)(\d{1,3}(?:,\d{3})+(?:\.\d+)?)(?![\w,]|\.\d)")
_PLAIN = re.compile(r"(?<![\w.])(-?)(\d+(?:\.\d+)?|\.\d+)(?:e([-+]?\d+))?(%?)(?!\w|\.[\w.])")
_WORDS = re.compile(r"\b(a half|" + "|".join(_WORDNUM) + r")\b")


def _dec(s: str) -> Decimal | None:
    try:
        v = Decimal(s)
    except (InvalidOperation, ValueError):
        return None
    if not v.is_finite() or abs(v.adjusted()) > 60:  # e.g. "1e99999" inside a hash or id: not a setting
        return None
    return v


def numbers(text: str) -> list[dict]:
    """F2: the numbers of a text. Num = {"type": "number" | "date" | "year", "value": Decimal | str, "raw": str,
    "pct": bool}. ISO dates whole; year ranges give both years; 3-digit groups joined; '.7' = 0.7; number words
    one..twelve and 'a half'; a minus only at the start or after a space; no rounding."""
    t = fold(text)
    out: list[dict] = []
    taken = [False] * len(t)

    def mark(a, b):
        for k in range(a, b):
            taken[k] = True

    def free(a, b):
        return not any(taken[a:b])

    for m in _DATE.finditer(t):
        out.append({"type": "date", "value": m.group(0), "raw": m.group(0), "pct": False})
        mark(m.start(), m.end())
    for m in _YEARS.finditer(t):
        if free(m.start(), m.end()):
            for g in (1, 2):
                out.append({"type": "year", "value": Decimal(m.group(g)), "raw": m.group(g), "pct": False})
            mark(m.start(), m.end())
    for m in _GROUPED.finditer(t):
        if free(m.start(), m.end()):
            neg = m.group(1) and (m.start() == 0 or t[m.start() - 1] == " ")
            v = _dec(("-" if neg else "") + m.group(2).replace(",", ""))
            if v is not None:
                out.append({"type": "number", "value": v, "raw": m.group(0), "pct": False})
            mark(m.start(), m.end())
    for m in _PLAIN.finditer(t):
        if free(m.start(), m.end()):
            neg = m.group(1) and (m.start() == 0 or t[m.start() - 1] == " ")
            body = m.group(2) + (f"e{m.group(3)}" if m.group(3) else "")
            v = _dec(("-" if neg else "") + body)
            if v is not None:
                out.append({"type": "number", "value": v, "raw": m.group(0), "pct": bool(m.group(4))})
            mark(m.start(), m.end())
    for m in _WORDS.finditer(t):
        if free(m.start(), m.end()):
            v = Decimal("0.5") if m.group(1) == "a half" else Decimal(_WORDNUM[m.group(1)])
            out.append({"type": "number", "value": v, "raw": m.group(0), "pct": False})
    return out


# one number, then its unit text, which may hold digits: powers and per-unit forms ("1 m^3/s", "1.5 m3 s-1",
# "1 kg m-2 s-1", "120 kg N ha-1") (codex r4 4, Opus r4 F3); the unit text starts with something that is not a digit
_LEAD = re.compile(r"(-?(?:\d[\d,]*(?:\.\d+)?|\.\d+)(?:e[-+]?\d+)?%?)(?:[\s-]([^\d\s].*))?")


def lead_number(text):
    """A value written as one number and then its unit: -> (the number as numbers() gives it, the unit text, "" when
    there is none), or None. Digits inside the unit text belong to the unit and are not read as numbers."""
    m = _LEAD.fullmatch(fold(text))
    if not m:
        return None
    ns = numbers(m.group(1))
    if len(ns) != 1 or ns[0]["type"] != "number":
        return None
    return ns[0], m.group(2) or ""


def _norm(v) -> str:
    if isinstance(v, Decimal):
        n = v.normalize()
        s = format(n, "f")
        return "N:" + (s.rstrip("0").rstrip(".") if "." in s else s)
    return "D:" + str(v)


def num_keys(text: str, factor: bool = False) -> set[str]:
    """Comparable keys of a text's numbers ("N:120", "D:2020-06-15"); with factor=True a percentage also gives
    its fraction (70% -> N:0.7)."""
    keys = set()
    for n in numbers(text):
        keys.add(_norm(n["value"]))
        if factor and n["pct"] and isinstance(n["value"], Decimal):
            keys.add(_norm(n["value"] / 100))
    return keys


def in_words(token: str, text: str) -> bool:
    """A whole token of the text after F1 folding (0.2 `_typed.in_words` rule)."""
    tok, t = fold(token), fold(text)
    return bool(tok) and re.search(rf"(?<![\w.,-]){re.escape(tok)}(?![\w]|[.,-]\d)", t) is not None


def found(span: str, source: str) -> bool:
    s = fold(span)
    return bool(s) and s in fold(source)


# ----------------------------------------------------------------------------- names and cases (plan 6.6-6.8)

def _joined(x: str) -> str:
    return re.sub(r"[\s_-]", "", fold(x))


def _profile_names(profile: dict | None) -> list[tuple[str, list[str]]]:
    out = []
    for v in (profile or {}).get("tracked_vars") or []:
        if isinstance(v, dict) and v.get("name"):
            names = [v["name"], *(v.get("aliases") or []), *([v["label"]] if v.get("label") else [])]
            out.append((v["name"], [str(n) for n in names]))
    return out


def canon(name: str, profile: dict | None = None, known: list[str] | None = None) -> str:
    """The canonical name of a topic / key (plan 6.6)."""
    name = str(name or "").strip()
    if not name:
        return ""
    j = _joined(name)
    for pname, names in _profile_names(profile):
        if any(_joined(n) == j for n in names):
            return pname
    for k in known or []:
        if _joined(k) == j:
            return k
    key = ev._key(fold(name))
    if key:
        for pname, names in _profile_names(profile):
            if any(ev.same_key(ev._key(fold(n)), key) for n in names):
                return pname
        for k in known or []:
            if ev.same_key(ev._key(fold(k)) or fold(k), key):
                return k
        return key
    return fold(name).replace(" ", "_")


_CASE_TAIL = {"run", "runs", "scenario", "scenarios", "case", "experiment"}


def case_slug(text: str) -> str:
    t = fold(text)
    if t in ("", "all"):
        return "all"
    k = ev._key(t) or t
    toks = [x for x in re.split(r"[\s_-]+", k) if x]
    while toks and toks[-1] in _CASE_TAIL:
        toks.pop()
    return "_".join(toks) or "all"


def governs(applies_to: str, case: str | None) -> bool:
    if applies_to in ("", "all"):
        return True
    if case is None:
        return False
    c = case_slug(case)
    return c == applies_to or c.startswith(applies_to + "_")


def is_approval_only(text: str) -> bool:
    rest = ev.START_PHRASE.sub("", text or "")
    return not re.sub(r"[\s«»\"'.!,:;]+", "", rest)


# ----------------------------------------------------------------------------- parsing (plan 5.4)

def parse_reply(text: str) -> tuple[str | None, list]:
    """-> (request, entries). Raises EncodeError when nothing usable is there."""
    t = text or ""
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        raise EncodeError("no JSON object in the reply")
    try:
        obj = json.loads(t[a:b + 1])
    except json.JSONDecodeError as e:
        raise EncodeError(f"reply is not JSON: {e}") from None
    if not isinstance(obj, dict) or not isinstance(obj.get("entries"), list):
        raise EncodeError("reply has no 'entries' list")
    req = obj.get("request") if obj.get("request") in ("new", "same") else None
    no_rule = [str(x) for x in obj.get("no_rule") or [] if isinstance(x, (str, int, float))] \
        if isinstance(obj.get("no_rule"), list) else []
    return req, obj["entries"] + ([{"__no_rule__": no_rule}] if no_rule else [])


# ----------------------------------------------------------------------------- checks (plan 5.4)

_REL_A = re.compile(r"\b(before|after|prior to|following)\b")
_REL_B = re.compile(r"\b(each|every|its|the)\b")
_EX_LONG = re.compile(r"\b(e\.g\.|for example|such as|a normal|the normal|a usual|a typical|so a)(?=\W|$)")
_EX_SHORT = re.compile(r"\b(for a|for the)\b")
_EX_AFTER = re.compile(r"^\W{0,3}(as warm-up|as an example)\b")
_REJECT = re.compile(r"\b(thought about|considered|instead of|rather than|not)\b")
_KEEP = re.compile(r"\b(keep|use|set|go with|but)\b")


def _positions(raw: str, text: str) -> list[tuple[int, int]]:
    r, t = fold(raw), fold(text)
    if not r:
        return []
    return [(m.start(), m.end()) for m in re.finditer(rf"(?<![\w.]){re.escape(r)}(?![\w]|\.\d)", t)]


def _att_raws(att: dict) -> list[str]:
    raws = [att.get("raw")] if att.get("raw") else []
    for k in ("value", "start", "end", "factor", "add"):
        if att.get(k) not in (None, ""):
            raws.append(str(att[k]))
    return [r for r in raws if r]


class Ctx:
    """Everything the checks need about one rule turn."""

    def __init__(self, *, words: str, proposal: str = "", store: dict | None = None, profile: dict | None = None,
                 known: list[str] | None = None):
        self.words, self.proposal = words or "", proposal or ""
        self.store = store or {}
        self.profile = profile or {}
        self.known = list(known or [])


def _bad(entry_i, stage, rule, why):
    return {"entry": entry_i, "stage": stage, "rule": rule, "outcome": "DROP", "why": why}


def check_reply(entries: list, ctx: Ctx) -> tuple[list[dict], list[dict]]:
    """-> (checked entries, log). A checked entry = {"i", "entry" (normalised), "outcome": ACCEPT | STRIP,
    "unclear": reason or None}. DROPPED entries appear only in the log (outcome DROP)."""
    log: list[dict] = []
    stage1: dict[int, dict] = {}
    for i, raw_e in enumerate(entries):
        if isinstance(raw_e, dict) and "__no_rule__" in raw_e:
            continue
        if not isinstance(raw_e, dict):
            log.append(_bad(i, 1, "V1", "entry is not an object"))
            continue
        e = dict(raw_e)
        op = e.get("op") or e.get("operation")
        if not op:                              # encoders sometimes put the operation in "kind" / "type"
            for f in ("kind", "type"):
                if e.get(f) in OPS:
                    op = e.pop(f)
                    break
        if op in UNIT_KINDS:                    # ... or the kind in "op"
            e.setdefault("kind", op)
            op = "add"
        op = op or "add"
        kind = e.get("kind") if e.get("kind") in UNIT_KINDS else (e.get("type") if e.get("type") in UNIT_KINDS
                                                                    else e.get("kind") or "setting")
        lifetime = "once" if kind == "procedure_once" else (e.get("lifetime") or "study")
        e.update(op=op, kind=kind, lifetime=lifetime)
        e["priority"] = e.get("priority") if e.get("priority") in ("hard", "soft") else "hard"
        cat = str(e.get("category") or "").upper() or None
        e["category"] = cat if cat in tx.DECISION_CATEGORIES else None
        e["applies_to"] = case_slug(str(e.get("applies_to") or "all"))
        e["operation"] = case_slug(str(e.get("operation") or "all"))
        targets = [str(x) for x in (e.get("targets") or [])] if isinstance(e.get("targets"), list) else []
        e["targets"] = targets
        content = str(e.get("content") or "").strip()
        e["content"] = content
        # V1 schema
        if op not in OPS or kind not in UNIT_KINDS or lifetime not in ("study", "once"):
            log.append(_bad(i, 1, "V1", f"bad op/kind/lifetime {op}/{kind}/{lifetime}"))
            continue
        if op != "withdraw" and op != "repeat" and not (1 <= len(content) <= MAX_CONTENT):
            log.append(_bad(i, 1, "V1", "content length"))
            continue
        if op in ("supersede", "withdraw", "repeat"):
            if not targets or any(t.startswith("new:") for t in targets):
                log.append(_bad(i, 1, "V1", "targets missing or point into this reply"))
                continue
            if any(t not in ctx.store or ctx.store[t]["status"] not in LIVE for t in targets):
                log.append(_bad(i, 1, "V1", "target unknown or not live"))
                continue
        # V2 evidence
        spans = e.get("spans") if isinstance(e.get("spans"), list) else []
        spans = [str(s) for s in spans if isinstance(s, (str, int, float))]
        pspans = e.get("proposal_spans") if isinstance(e.get("proposal_spans"), list) else []
        pspans = [str(s) for s in pspans if isinstance(s, (str, int, float))]
        bad_span = next((s for s in spans if not found(s, ctx.words)), None)
        if not spans or bad_span is not None:
            why = "no user span" if not spans else f"span not in the user's words: {bad_span[:120]!r}"
            log.append(_bad(i, 1, "V2", why))
            e["_v2_failed"] = True
            stage1[i] = None  # remembered only for 7.4 (dropped at V2: targets untouched)
            continue
        if op == "adopt_proposal" and (not pspans or any(not found(s, ctx.proposal) for s in pspans)):
            log.append(_bad(i, 1, "V2", "proposal span missing or not in the proposal"))
            stage1[i] = None
            continue
        if op != "adopt_proposal":
            pspans = []                         # only an accepted proposal may supply evidence
        e["spans"], e["proposal_spans"] = spans, pspans
        # V3 content numbers
        if op not in ("withdraw", "repeat"):
            allowed = set().union(*(num_keys(s, factor=True) for s in spans + pspans)) if spans else set()
            dfs = e.get("derived_from") if isinstance(e.get("derived_from"), list) else []   # wrong type: none
            for t in targets + [x for x in dfs if isinstance(x, str)]:
                u = ctx.store.get(t)
                if u:
                    allowed |= num_keys(u["content"], factor=True)
                    for a in u.get("attachments") or []:
                        allowed |= num_keys(" ".join(_att_raws(a)), factor=True)
                    for c in u.get("computed") or []:
                        allowed |= num_keys(str(c.get("value")))
            missing = num_keys(content) - allowed
            if missing:
                log.append(_bad(i, 1, "V3", f"content numbers not in the user's words: {sorted(missing)}"))
                e["_v3_failed"] = True
                stage1[i] = {"dropped_late": True, "entry": e}
                continue
        # V8 topic
        if op not in ("withdraw", "repeat"):
            topic = canon(str(e.get("topic") or ""), ctx.profile, ctx.known)
            if not topic:
                log.append(_bad(i, 1, "V8", "no topic"))
                stage1[i] = {"dropped_late": True, "entry": e}
                continue
            e["topic"] = topic
            ctx.known.append(topic)
        stage1[i] = {"entry": e}
    passed = {i: v["entry"] for i, v in stage1.items() if v and not v.get("dropped_late")}
    # V7 references (stage 2)
    for i, e in passed.items():
        def res(ref):
            ref = str(ref)
            if ref.startswith("new:"):
                try:
                    k = int(ref[4:])
                except ValueError:
                    return None
                return ref if k in passed and k != i else None
            return ref if ref in ctx.store else None
        for f in ("derived_from", "coupled_with"):
            vals = e.get(f) if isinstance(e.get(f), list) else []
            kept = [r for r in (res(x) for x in vals) if r]
            if len(kept) != len(vals):
                log.append({"entry": i, "stage": 2, "rule": "V7", "outcome": "LINK_REMOVED", "why": f"{f} unresolved"})
            e[f] = kept
        e["_res"] = res

        def topic_of(ref, _p=passed):
            if isinstance(ref, str) and ref.startswith("new:"):
                try:
                    return _p[int(ref[4:])].get("topic")
                except (ValueError, KeyError):
                    return None
            return (ctx.store.get(ref) or {}).get("topic")
        e["_topic_of"] = topic_of
    # attachments (stage 3) and reject backstop (stage 4)
    out = []
    for i, e in passed.items():
        atts_in = e.get("values") if isinstance(e.get("values"), list) else []
        atts = []
        for j, a in enumerate(atts_in):
            ok, why, a2 = _check_att(a, e, ctx)
            if ok:
                atts.append(a2)
            else:
                log.append({"entry": i, "stage": 3, "rule": why[0], "outcome": "ATT_REMOVED", "why": why[1], "att": j})
        e["attachments"] = atts
        outcome = "STRIP" if atts_in and not atts else "ACCEPT"
        unclear = None
        if e["kind"] == "setting":
            for a in atts:
                if a["kind"] in ("value", "choice", "range") and _rejected(a, e):
                    unclear = "the value looks like a rejected option"
                    log.append({"entry": i, "stage": 4, "rule": "V6", "outcome": "UNCLEAR", "why": unclear})
                    break
        e.pop("_res", None)
        e.pop("_topic_of", None)
        e.pop("values", None)
        out.append({"i": i, "entry": e, "outcome": outcome, "unclear": unclear})
        log.append({"entry": i, "stage": 3, "rule": "-", "outcome": outcome})
    # entries dropped at V3/V8 after V1+V2: kept for 7.4 (a supersede's targets become unclear)
    late = [{"i": i, "entry": v["entry"], "outcome": "DROP_LATE"} for i, v in stage1.items()
            if v and v.get("dropped_late")]
    return out + late, log


def _normal_att(a: dict) -> dict:
    """Accept the shapes encoders write: "type" for "kind", a bare int span_idx, the value only in "raw"."""
    a = dict(a)
    if not a.get("kind") and a.get("type"):
        a["kind"] = a["type"]
    if isinstance(a.get("span_idx"), int):
        a["span_idx"] = [a["span_idx"]]
    if a.get("kind") in ("value", "choice", "bound") and a.get("value") in (None, "") and a.get("raw"):
        a["value"] = a["raw"]
    if a.get("kind") == "derived" and a.get("factor") is None and a.get("add") is None and a.get("raw"):
        nums = numbers(str(a["raw"]))
        if nums and isinstance(nums[0]["value"], Decimal):
            v = nums[0]["value"]
            if a.get("op", "*") == "*" and nums[0]["pct"]:
                v = v / 100                         # "70% of the standard rate" is a factor of 0.7
            a["factor" if a.get("op", "*") == "*" else "add"] = str(v)
    return a


def _check_att(a, e, ctx) -> tuple[bool, tuple, dict]:
    if not isinstance(a, dict):
        return False, ("V4", "not an object"), {}
    a = _normal_att(a)
    kind = a.get("kind")
    if kind not in ATT_KINDS:
        return False, ("V4", f"kind {kind}"), {}
    spans = e["spans"]
    idx = a.get("span_idx") if isinstance(a.get("span_idx"), list) else [0]
    idx = [k for k in idx if isinstance(k, int) and 0 <= k < len(spans)] or ([0] if spans else [])
    src = " ".join(spans[k] for k in idx) + " " + " ".join(e.get("proposal_spans") or [])
    att = {"key": canon(str(a.get("key") or e.get("topic") or ""), ctx.profile, ctx.known) or e.get("topic"),
           "kind": kind, "value": None, "unit": a.get("unit") if isinstance(a.get("unit"), str) else None,
           "op": None, "factor": None, "add": None, "base_ref": None, "start": None, "end": None,
           "excluded": e["kind"] == "prohibition", "relative": False, "span_idx": idx,
           "raw": str(a.get("raw") or "")[:120]}
    allowed = num_keys(src, factor=True)
    if kind in ("value", "bound"):
        v = str(a.get("value") if a.get("value") is not None else "")
        ks = num_keys(v)
        if not ks or not ks <= allowed:
            return False, ("V4", f"value {v!r} not in its spans"), {}
        nums = [n for n in numbers(v) if n["type"] != "date"]
        att["value"] = _norm(nums[0]["value"])[2:] if nums else v
        if kind == "bound":
            if a.get("op") not in ("<=", ">="):
                return False, ("V4", "bound without <= or >="), {}
            att["op"] = a["op"]
    elif kind == "choice":
        v = str(a.get("value") or "").strip()
        if not v or not in_words(v, src):
            return False, ("V4", f"choice {v!r} not a whole token of its spans"), {}
        att["value"] = v
    elif kind == "range":
        s0, s1 = str(a.get("start") or ""), str(a.get("end") or "")
        k0, k1 = num_keys(s0), num_keys(s1)
        if not k0 or not k1 or not (k0 <= allowed and k1 <= allowed) or not s0 < s1:
            return False, ("V4", f"range {s0}..{s1} not in its spans or not start < end"), {}
        att["start"], att["end"] = s0, s1
    elif kind == "derived":
        op = a.get("op") if a.get("op") in ("*", "+") else ("*" if a.get("factor") is not None else "+")
        num = a.get("factor") if op == "*" else a.get("add")
        ks = num_keys(str(num if num is not None else ""), factor=(op == "*"))
        if not ks or not (ks & allowed):
            return False, ("V4", f"derived {op} {num!r} not in its spans"), {}
        nums = numbers(str(num))
        val = nums[0]["value"] if nums else None
        if val is None:
            return False, ("V4", "derived number"), {}
        if op == "*" and nums[0]["pct"]:
            val = val / 100
        att.update(op=op, factor=_norm(val)[2:] if op == "*" else None, add=_norm(val)[2:] if op == "+" else None)
        base = e["_res"](a.get("base_ref")) if a.get("base_ref") is not None else None
        if base is None and isinstance(a.get("base_ref"), str) and a["base_ref"].startswith("F:"):
            base = a["base_ref"]
        # the base must be the quantity the user's words name ("0.7 times the STANDARD NITROGEN RATE"): a base whose
        # name is not in the words is replaced by the one rule whose name is, or dropped
        text = fold(" ".join(spans) + " " + e["content"])
        if base and not base.startswith("F:") and not _names_in(e["_topic_of"](base), text):
            alt = [u["id"] for u in ctx.store.values() if u["status"] == "active" and _content_words(u["topic"])
                   and _names_in(u["topic"], text)
                   and any(x["kind"] == "value" and lg._num(x.get("value")) is not None for x in u["attachments"])]
            base = alt[0] if len(alt) == 1 else None
        if base is None:
            # no rule is the base. Only when the value itself IS the setting ("dry precipitation factor = 0.8 times
            # the daily precipitation") is it kept, as a factor value without a unit; "reduced N = 0.7 times N"
            # never becomes "reduced N = 0.7"
            if op == "*" and _FACTOR_KEY.search(fold(f"{att['key']} {e.get('topic') or ''}")):
                att.update(kind="value", value=att["factor"], op=None, factor=None, add=None, unit=None)
            else:
                return False, ("V7", "derived base does not resolve to a rule"), {}
        else:
            att["base_ref"] = base
    # long quotes: the value must sit near its own name (owner 2026-11-16), so a number far away in a long quote
    # cannot pass the evidence check
    if idx and all(len(spans[k]) > MAX_SPAN for k in idx):
        words = _content_words(att["key"]) + _content_words(e.get("topic"))
        if words:
            near = False
            for k in idx:
                s_ = fold(spans[k])
                spots = [m.start() for w in words for m in re.finditer(rf"\b{re.escape(w.rstrip('s'))}", s_)]
                for r in _att_raws(att):
                    for (p0, _p1) in _positions(r, s_):
                        if any(abs(p0 - q) <= MAX_SPAN for q in spots):
                            near = True
            if not near:
                return False, ("V4", "value is not near its name in a long quote"), {}
    # V5 shape
    raws = _att_raws(att)
    for k in idx:
        s = fold(spans[k])
        for r in raws:
            for (p0, p1) in _positions(r, s):
                for m in _EX_LONG.finditer(s):
                    if m.end() <= p0 and p0 - m.end() <= 25:
                        return False, ("V5", "value is an example"), {}
                for m in _EX_SHORT.finditer(s):
                    if m.end() <= p0 and p0 - m.end() <= 12:
                        return False, ("V5", "value is an example"), {}
                if _EX_AFTER.search(s[p1:p1 + 20]):
                    return False, ("V5", "value is an example"), {}
        for m in _REL_A.finditer(s):
            if _REL_B.search(s[m.end():m.end() + 60]) and m.group(1) in fold(e["content"]):
                att["relative"] = True
    return True, ("", ""), att


_GENERIC = {"rate", "date", "value", "level", "amount", "the", "and", "for", "scenario", "run", "runs", "study"}
_FACTOR_KEY = re.compile(r"\b(factor|multiplier|ratio|fraction|percent|percentage|scale|scaling|share)\b")


def _content_words(name: str | None) -> list[str]:
    return [w for w in re.findall(r"[a-z][a-z0-9]+", fold(name or "")) if w not in _GENERIC and len(w) > 2]


def _names_in(topic: str | None, text: str) -> bool:
    """At least half (and at least one) of the content words of a rule's topic appear in the text ("standard rate"
    names "standard nitrogen rate"; nothing in "0.7 times the standard rate" names "planting date")."""
    words = _content_words(topic)
    if not words:
        return True                             # a name like "N rate" has no content word to check: keep it
    hit = sum(1 for w in words if re.search(rf"\b{re.escape(w.rstrip('s'))}", text))
    return hit >= 1 and hit * 2 >= len(words)


def label_match(name: str | None, label: str | None) -> bool:
    """Stricter than _names_in, for settling a KI open choice: every content word of the rule's name is in the
    choice's label ("cultivar" ~ "cultivar code"; "planting date" is not "planting density")."""
    words = [w for w in re.findall(r"[a-z][a-z0-9]+", fold(name or "")) if w not in ("the", "and", "for", "of")
             and len(w) > 2]                     # generic words count here: "date" is not "density"
    lab = fold(label or "")
    return bool(words) and all(re.search(rf"\b{re.escape(w.rstrip('s'))}", lab) for w in words)


def _rejected(att: dict, e: dict) -> bool:
    """V6: the value is rejected when EVERY place it appears in its spans comes within 40 chars after a reject cue
    with no keep-cue ("keep", "use", "set", "go with", "but") in between."""
    places, bad = 0, 0
    for k in att["span_idx"]:
        s = fold(e["spans"][k])
        for r in _att_raws(att):
            for (p0, _p1) in _positions(r, s):
                places += 1
                for m in _REJECT.finditer(s):
                    if m.end() <= p0 and p0 - m.end() <= 40 and not _KEEP.search(s[m.end():p0]):
                        bad += 1
                        break
    return places > 0 and bad == places


# ----------------------------------------------------------------------------- store, log, replay (plan 3.5, 7, 8)

def new_state() -> dict:
    return {"version": 3, "units": {}, "log": [], "next_id": 0, "group": None, "encoded": [], "given_up": [],
            "unread": [], "attempts": {}}


def _log(st, at, op, uid, **data):
    st["log"].append({"pos": list(at), "op": op, "unit": uid, "data": data})


def _set(st, pos, u, **fields):
    u.update(fields)
    _log(st, pos, "status" if set(fields) & {"status", "reason", "clash", "superseded_by", "withdrawn_at"}
         else "fields", u["id"], **fields)


def live(st: dict) -> list[dict]:
    return [u for u in st["units"].values() if u["status"] in LIVE]


def state_at(st: dict, pos) -> dict:
    """The unit store as it was at position `pos` (tuple order), replayed from the log."""
    pos = tuple(pos)
    units: dict = {}
    for u in st["units"].values():
        if tuple(u["source"]["pos"]) <= pos:
            v = copy.deepcopy(u)
            base = u.get("base") or {}              # a unit carried from an earlier session starts as it ended there
            v.update(status=base.get("status", u.get("initial_status", "active")), reason=base.get("reason"),
                     clash=base.get("clash"), superseded_by=base.get("superseded_by"),
                     withdrawn_at=base.get("withdrawn_at"), computed=list(base.get("computed") or []),
                     seen=list(base.get("seen") or []))
            links = base.get("links") or u.get("links0")
            if links:                           # links as they were then; later re-points are replayed below
                _set_links(v, links)
            units[u["id"]] = v
    for entry in st["log"]:
        if tuple(entry["pos"]) > pos or entry["unit"] not in units:
            continue
        u, d = units[entry["unit"]], entry["data"]
        if entry["op"] in ("status", "fields"):
            u.update(copy.deepcopy(d))
        elif entry["op"] == "repoint":
            d = copy.deepcopy(d)
            atts = d.pop("attachments", None)
            u.update(d)
            if atts is not None:
                _set_links(u, {"derived_from": u["derived_from"], "coupled_with": u["coupled_with"],
                               "base_refs": [a.get("base_ref") for a in atts]})
        elif entry["op"] == "compute":
            u["computed"] = u.get("computed", []) + [d]
        elif entry["op"] == "seen":
            u["seen"] = u.get("seen", []) + [d.get("src")]
    return units


_RULE_CUE = re.compile(r"\b(always|never|must|do not|don'?t|not|every|each|only|keep|use|set|save|run|no run|"
                       r"should|need|stays?|uses?|is|are)\b")


def uncovered(words: str, entries: list, checked: list) -> list[str]:
    """Sentences of the user's message that look like they could state a rule (a number or a rule word) and that no
    accepted entry quotes and the encoder did not mark as stating no rule (review r1 design: catch silently
    omitted rules)."""
    spans = [fold(s) for c in checked if c.get("outcome") in ("ACCEPT", "STRIP")
             for s in (c["entry"].get("spans") or [])]
    # "__no_rule__" of the wrong type (not a list of texts) is read as none, never a crash (codex r2 6)
    spans += [fold(s) for e in entries if isinstance(e, dict) and isinstance(e.get("__no_rule__"), list)
              for s in e["__no_rule__"] if isinstance(s, str)]
    out = []
    for sent in ev._sentences(words or ""):
        f = fold(sent)
        if len(f) < 12 or not (re.search(r"\d", f) or _RULE_CUE.search(f)):
            continue
        if any(sp and (sp in f or f in sp) for sp in spans):
            continue
        tw = set(re.findall(r"[a-z0-9]+", f))
        if any(tw and len(tw & set(re.findall(r"[a-z0-9]+", sp))) >= 0.6 * len(tw) for sp in spans):
            continue
        out.append(sent)
    return out


def _same_words(a: str, b: str) -> bool:
    """Two rule sentences say the same thing in the same words (a different "how" - another tool, step or folder -
    is not a repeat even when the value is the same)."""
    wa, wb = set(re.findall(r"[a-z0-9]+", fold(a))), set(re.findall(r"[a-z0-9]+", fold(b)))
    return bool(wa) and len(wa ^ wb) <= max(2, len(wa | wb) // 10)


def _attach_sig(a: dict) -> tuple:
    return tuple(a.get(k) for k in ("key", "kind", "value", "unit", "op", "factor", "add", "base_ref", "start",
                                     "end", "excluded"))


def _value_of(a: dict, u: dict):
    if a["kind"] == "derived":
        c = (u.get("computed") or [])
        return c[-1]["value"] if c else None
    if a["kind"] == "range":
        return f"{a['start']}..{a['end']}"
    return a.get("value")


def apply(st: dict, checked: list[dict], pos, *, request: str | None, words: str, msg: int,
          proposal_src: dict | None = None, records_arm: bool = False, ran_since_group: bool = False,
          found_values: dict | None = None) -> dict:
    """Apply one checked reply at position `pos` (plan 7, 8). Works on a copy; the caller stores the result.
    -> {"state": new state, "stats": {...}}."""
    st = copy.deepcopy(st)
    pos = tuple(pos)
    stats = {"added": 0, "superseded": 0, "withdrawn": 0, "repeats": 0, "unclear": 0, "recheck": 0,
             "expired": 0, "computed": 0, "request": None, "request_backstop": False}
    # request group (Words section) and 7.7 once expiry
    req = request
    if req not in ("new", "same"):
        req = "new" if (st.get("group") is None or st["group"][0] != pos[0] or ran_since_group) else "same"
        stats["request_backstop"] = True
    if st.get("group") is None or st["group"][0] != pos[0]:
        req = "new"
    stats["request"] = req
    if req == "new":
        for u in live(st):
            if u["lifetime"] == "once" and tuple(u["source"]["pos"]) < pos:
                _set(st, pos, u, status="expired", reason="its request is over")
                stats["expired"] += 1
        st["group"] = list(pos)
    st.setdefault("groups", {})[f"{pos[0]}-{pos[1]}"] = list(st["group"])
    before = set(st["units"])
    changed: set = set()
    newmap: dict[int, str] = {}
    created: list[str] = []
    repoint: dict[str, str] = {}
    revived: set = set()

    def make(e, status="active", reason=None) -> dict:
        st["next_id"] += 1
        uid = f"s{pos[0]}-U{st['next_id']}"
        src_spans = [{"text": s, "src": "user", "session": pos[0], "turn": pos[1], "msg": msg} for s in e["spans"]]
        if e.get("proposal_spans") and proposal_src:
            src_spans += [{"text": s, "src": "proposal", **proposal_src} for s in e["proposal_spans"]]
        u = {"id": uid, "content": e["content"], "kind": e["kind"], "topic": e["topic"], "lifetime": e["lifetime"],
             "applies_to": e["applies_to"], "operation": e.get("operation") or "all", "priority": e["priority"],
             "category": e["category"],
             "status": status, "initial_status": status, "reason": reason, "clash": None, "spans": src_spans,
             "attachments": e.get("attachments") or [], "supersedes": [], "superseded_by": None,
             "withdrawn_at": None, "derived_from": list(e.get("derived_from") or []),
             "coupled_with": list(e.get("coupled_with") or []), "computed": [],
             "source": {"session": pos[0], "turn": pos[1], "msg": msg, "pos": list(pos)},
             "proposal": proposal_src if e["op"] == "adopt_proposal" else None, "seen": []}
        st["units"][uid] = u
        _log(st, pos, "create", uid)
        created.append(uid)
        return u

    ok = [c for c in checked if c["outcome"] in ("ACCEPT", "STRIP")]
    late = [c for c in checked if c["outcome"] == "DROP_LATE"]
    # 7.2 withdraw
    for c in ok:
        e = c["entry"]
        if e["op"] == "withdraw":
            for t in e["targets"]:
                u = st["units"][t]
                if u["status"] in LIVE:
                    _set(st, pos, u, status="withdrawn", withdrawn_at=list(pos), reason="dropped by the user")
                    changed.add(t)
                    stats["withdrawn"] += 1
    # 7.4 supersede
    for c in ok:
        e = c["entry"]
        if e["op"] == "supersede":
            v = make(e, "unclear" if c["unclear"] else "active", c["unclear"])
            newmap[c["i"]] = v["id"]
            v["supersedes"] = list(e["targets"])
            stats["added"] += 1
            for t in e["targets"]:
                u = st["units"][t]
                if u["status"] in LIVE:
                    _set(st, pos, u, status="superseded", superseded_by=v["id"], reason=f"replaced at {list(pos)}")
                    changed.add(t)
                    repoint[t] = v["id"]
                    stats["superseded"] += 1
    for c in late:  # a supersede that passed V1 and V2 but failed V3/V8: its targets become unclear
        e = c["entry"]
        if e.get("op") == "supersede":
            for t in e.get("targets") or []:
                u = st["units"].get(t)
                if u and u["status"] == "active":
                    _set(st, pos, u, status="unclear",
                         reason=f"the user changed this at s{pos[0]} t{pos[1]}; the change could not be read")
                    changed.add(t)
                    stats["unclear"] += 1
    # 7.3 add / adopt, with 7.5 (b) implicit repeat
    for c in ok:
        e = c["entry"]
        if e["op"] not in ("add", "adopt_proposal"):
            continue
        atts = e.get("attachments") or []
        same = None
        if atts and not any(a["relative"] for a in atts):
            sig = sorted(_attach_sig(a) for a in atts)
            for u in live(st):
                if u["status"] == "active" and (u["kind"], u["topic"], u["lifetime"], u["applies_to"], u["priority"],
                                                u.get("operation") or "all") \
                        == (e["kind"], e["topic"], e["lifetime"], e["applies_to"], e["priority"],
                            e.get("operation") or "all") \
                        and u["attachments"] and sorted(_attach_sig(a) for a in u["attachments"]) == sig \
                        and _same_words(u["content"], e["content"]):
                    same = u
                    break
        if same is not None:
            same["seen"].append([pos[0], pos[1], msg])
            _log(st, pos, "seen", same["id"], src=[pos[0], pos[1], msg])
            newmap[c["i"]] = same["id"]
            stats["repeats"] += 1
            continue
        u = make(e, "unclear" if c["unclear"] else "active", c["unclear"])
        newmap[c["i"]] = u["id"]
        stats["added"] += 1
        # later adoption: a setting that takes the very value a live, EARLIER not_adopted unit held supersedes it
        # ("ok, use 3 years" after "we thought about 3 years"); restating the chosen value does not
        if e["kind"] == "setting":
            mine = set().union(*(num_keys(" ".join(_att_raws(a))) for a in u["attachments"])) if u["attachments"] \
                else set()
            for w in live(st):
                theirs = num_keys(w["content"]).union(*(num_keys(" ".join(_att_raws(a))) for a in w["attachments"]))
                if w["kind"] == "not_adopted" and w["topic"] == u["topic"] and w["applies_to"] == u["applies_to"] \
                        and w["id"] != u["id"] and tuple(w["source"]["pos"]) < pos and mine and (mine & theirs):
                    _set(st, pos, w, status="superseded", superseded_by=u["id"], reason="adopted later")
                    u["supersedes"].append(w["id"])
    # 7.5 (a) repeat op
    for c in ok:
        e = c["entry"]
        if e["op"] != "repeat":
            continue
        for t in e["targets"]:
            u = st["units"][t]
            u["seen"].append([pos[0], pos[1], msg])
            _log(st, pos, "seen", t, src=[pos[0], pos[1], msg])
            stats["repeats"] += 1
            if u["status"] in ("unclear", "recheck"):
                grp = u.get("clash")
                _set(st, pos, u, status="active", reason=None, clash=None)
                revived.add(t)                  # its dependents are recomputed (8.1)
                if grp:
                    for w in live(st):
                        if w["id"] != t and w.get("clash") == grp:
                            _set(st, pos, w, status="superseded", superseded_by=t, reason=f"the user restated {t}",
                                 clash=None)
                            changed.add(w["id"])
                            repoint[w["id"]] = t
    # rewrite new:k references of the units made in this reply
    for uid in created:
        u = st["units"][uid]
        u["derived_from"] = [newmap.get(int(r[4:]), r) if r.startswith("new:") else r for r in u["derived_from"]]
        u["coupled_with"] = [newmap.get(int(r[4:]), r) if r.startswith("new:") else r for r in u["coupled_with"]]
        for a in u["attachments"]:
            r = a.get("base_ref")
            if isinstance(r, str) and r.startswith("new:"):
                a["base_ref"] = newmap.get(int(r[4:]))
        u["links0"] = _links(u)                 # the links as made, for replay at earlier positions
    # 7.6 clash
    act = [u for u in st["units"].values() if u["status"] == "active" and u["kind"] == "setting"
           and u["lifetime"] == "study"]
    for a_i, a in enumerate(act):
        for b in act[a_i + 1:]:
            if a["topic"] != b["topic"] or a["applies_to"] != b["applies_to"] \
                    or (a.get("operation") or "all") != (b.get("operation") or "all"):
                continue                        # rules for different steps ("calibration uses KGE") do not clash
            if b["id"] in a["supersedes"] or a["id"] in b["supersedes"]:
                continue
            if not (a["id"] in created or b["id"] in created):
                continue
            va = {(x["key"]): _value_of(x, a) for x in a["attachments"] if x["kind"] in ("value", "choice", "range")}
            vb = {(x["key"]): _value_of(x, b) for x in b["attachments"] if x["kind"] in ("value", "choice", "range")}
            keys = [k for k in va if k in vb and va[k] != vb[k]]
            if keys:
                gid = f"C{pos[0]}-{pos[1]}-{a['id']}"
                why = (f"two different values for {keys[0]} (s{a['source']['session']} t{a['source']['turn']}, "
                       f"s{b['source']['session']} t{b['source']['turn']}) with no change said")
                for u in (a, b):
                    if u["status"] == "active":
                        _set(st, pos, u, status="unclear", reason=why, clash=gid)
                        changed.add(u["id"])
                        stats["unclear"] += 1
    stats["unclear"] += sum(1 for c in ok if c["unclear"])
    # 8.1 dependencies
    _dependencies(st, pos, changed, before, created, repoint, stats, records_arm, found_values or {}, revived)
    return {"state": st, "stats": stats}


def _links(u: dict) -> dict:
    return {"derived_from": list(u.get("derived_from") or []), "coupled_with": list(u.get("coupled_with") or []),
            "base_refs": [a.get("base_ref") for a in u.get("attachments") or []]}


def _set_links(v: dict, links: dict) -> None:
    v["derived_from"] = list(links.get("derived_from") or [])
    v["coupled_with"] = list(links.get("coupled_with") or [])
    for a, b in zip(v.get("attachments") or [], links.get("base_refs") or []):
        a["base_ref"] = b


def _refs(u: dict) -> set:
    r = set(u.get("derived_from") or []) | set(u.get("coupled_with") or [])
    r |= {a["base_ref"] for a in u.get("attachments") or [] if a.get("base_ref")}
    return r


def _dependencies(st, pos, changed, before, created, repoint, stats, records_arm, found_values, revived=frozenset()):
    units = st["units"]

    def closure(seed):
        out: set = set()
        frontier = set(seed)
        while frontier:
            nxt = set()
            for u in units.values():
                if u["id"] in before and u["status"] in LIVE and u["id"] not in out and _refs(u) & (frontier | out):
                    out.add(u["id"])
                    nxt.add(u["id"])
            frontier = nxt
        return out
    # step 2: D before re-pointing, only live units that existed before this apply; a base the user restated
    # (revived) takes its dependents to recompute, but does not flag them
    D = closure(changed)
    D_revived = closure(revived) - D
    # step 3a: re-point to replacements
    for uid in D:
        u = units[uid]
        ch = {}
        df = [repoint.get(r, r) for r in u["derived_from"]]
        cw = [repoint.get(r, r) for r in u["coupled_with"]]
        if df != u["derived_from"]:
            ch["derived_from"] = df
        if cw != u["coupled_with"]:
            ch["coupled_with"] = cw
        atts = copy.deepcopy(u["attachments"])
        moved = False
        for a in atts:
            if a.get("base_ref") in repoint:
                a["base_ref"] = repoint[a["base_ref"]]
                moved = True
        if moved:
            ch["attachments"] = atts
        if ch:
            u.update(ch)
            _log(st, pos, "repoint", uid, **ch)
    # step 3b: recovery after a withdraw (a new unit with a withdrawn base's topic)
    rec3b = set()
    for nid in created:
        n = units[nid]
        if n["status"] != "active":
            continue
        for w in units.values():
            if w["status"] == "withdrawn" and w["topic"] == n["topic"] and w["applies_to"] == n["applies_to"]:
                for u in units.values():
                    if u["status"] == "recheck" and w["id"] in _refs(u):
                        df = [n["id"] if r == w["id"] else r for r in u["derived_from"]]
                        atts = copy.deepcopy(u["attachments"])
                        for a in atts:
                            if a.get("base_ref") == w["id"]:
                                a["base_ref"] = n["id"]
                        u.update(derived_from=df, attachments=atts)
                        _log(st, pos, "repoint", u["id"], derived_from=df, attachments=atts)
                        rec3b.add(u["id"])
    # step 4: compute derived values, base before dependent; the set grows down the chain (a recovered or
    # recomputed base takes its derived dependents along)
    seed = set(created) | D | rec3b | D_revived
    grow = set(seed)
    while True:
        more = {u["id"] for u in units.values() if u["status"] in LIVE and u["id"] not in grow
                and {a.get("base_ref") for a in u["attachments"] if a["kind"] == "derived"} & grow}
        if not more:
            break
        grow |= more
    todo = [uid for uid in units if uid in grow
            and any(a["kind"] == "derived" for a in units[uid]["attachments"]) and units[uid]["status"] in LIVE]
    done: set = set()
    for _round in range(len(todo) + 1):
        progress = False
        for uid in todo:
            if uid in done:
                continue
            u = units[uid]
            a = next(x for x in u["attachments"] if x["kind"] == "derived")
            base = a.get("base_ref")
            if base in todo and base not in done:
                continue
            progress = True
            done.add(uid)
            bval, bunit = _base_value(units, base, found_values)
            if bval is not None:
                v = lg._derive({"op": a["op"], "factor": a.get("factor"), "add": a.get("add")}, bval)
                if v is not None:
                    entry = {"pos": list(pos), "base_unit": base, "base_value": str(bval), "value": lg._fmt(v),
                             "unit": a.get("unit")}
                    last = u["computed"][-1] if u["computed"] else None
                    if not last or (last["value"], last["base_unit"]) != (entry["value"], entry["base_unit"]):
                        u["computed"].append(entry)
                        _log(st, pos, "compute", uid, **entry)
                        stats["computed"] += 1
                    if u["status"] == "recheck":
                        _set(st, pos, u, status="active", reason=None)
                    continue
            if not records_arm and u["status"] == "active":
                bt = units.get(base, {}).get("topic", base)
                bs = units.get(base, {}).get("status", "missing")
                _set(st, pos, u, status="recheck", reason=f"its base {bt} has no usable value ({bs})")
                stats["recheck"] += 1
        if not progress:
            break
    for uid in todo:
        if uid not in done and not records_arm and units[uid]["status"] == "active":
            _set(st, pos, units[uid], status="recheck", reason="dependency cycle")
            stats["recheck"] += 1
    # step 5: other dependents
    if not records_arm:
        for uid in D:
            u = units[uid]
            if any(a["kind"] == "derived" for a in u["attachments"]):
                continue
            if u["status"] == "active":
                hit = sorted(_refs(u) & (changed | set(repoint.values())))
                _set(st, pos, u, status="recheck",
                     reason=f"depends on {hit[0] if hit else 'a rule'}, which changed at s{pos[0]} t{pos[1]}")
                stats["recheck"] += 1


def _base_value(units, base, found_values):
    if not base:
        return None, None
    if base.startswith("F:"):
        v = found_values.get(base[2:])
        return (v, None) if v is not None else (None, None)
    b = units.get(base)
    if not b or b["status"] != "active":
        return None, None
    for a in b["attachments"]:
        if a["kind"] == "value" and lg._num(a.get("value")) is not None:
            return a["value"], a.get("unit")
        if a["kind"] == "derived" and b.get("computed"):
            return b["computed"][-1]["value"], a.get("unit")
    return None, None
