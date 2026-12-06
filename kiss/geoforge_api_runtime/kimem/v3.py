"""kimem 0.3 arms (docs/PLAN_v0.3.md): Layer W (user's words as units, kimem/units.py) on top of 0.2's typed tool
records (Layer T), plus the 0.3 read handling. The 0.2 arms in policy.py stay unchanged (tests/test_v02_stability.py).

Arms: ki_typed_v3 (full), ki_typed_records_v3 (records ablation: no recheck / stale / changed-rule / conflicts),
ki_words_only_v3 (Layer W only: no run records in note or state), ki_typed_v2_reads (0.2 + the read changes only).
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import sys

from . import events as ev
from . import ledgers as lg
from . import render as rd
from . import taxonomy as tx
from . import units as U
from . import recall as rc
from . import verify as vf
from .policy import (CARRY_HEAD, CHARS_PER_TOKEN, CLIP_MARK, STATE_TAG, SUMMARY_SYSTEM, KITyped, est_tokens,
                     pick_state, strip_carried, wire)

FILE_READS = ("read_ki_file", "read_project_file", "read_skill", "read_work_file")
# ============================================================================ receipts (what a run really used)
# kimem reads a run's input values, scenario and kind ONLY from its receipt (owner 2026-11-16: no guessing from
# arguments, scripts or folder names), and only from runs of KI tools (an ALLOW-list; final review 2026-11-17:
# never the agent's own scripts, setup commands or unknown tools). Two places count:
#   - the FIRST line that starts with [RECEIPT], when it sits where the server writes it (the line right after the
#     "exit_code=" line at the top). If that line does not parse, there is no receipt: a later line never takes its
#     place. Its "inputs" object holds the values.
#   - [INPUTS] {"N_rate": 120, "scored_period": {"start": "1995-01-01", "end": "2010-12-31"}} lines of the tool.
# The server's receipt wins: a different value for the same name in an [INPUTS] line makes that name uncheckable
# (no claim), and so does a scenario or kind that the lines disagree on. A run without them is "not checked".
TRUSTED_TOOLS = ("run_ki_tool",)   # run_calibration(_trial) run the project copy of the adapter, which the agent can edit
_SCENARIO_KEYS = ("scenario", "case")
_KIND_KEYS = ("run_kind", "operation")


def trusted(tool: str | None) -> bool:
    """Only runs of these KI tools give receipt facts."""
    return tool in TRUSTED_TOOLS


def _json_obj(text: str) -> dict | None:
    try:
        obj = json.loads(text)
    except (ValueError, RecursionError):
        return None
    return obj if isinstance(obj, dict) else None


def _server_receipt(lines: list[str]) -> dict | None:
    for k, line in enumerate(lines):
        s = line.strip()
        if s.startswith("[RECEIPT]"):
            if k != 1 or not lines[0].strip().startswith("exit_code="):
                return None                     # not where the server writes its receipt
            return _json_obj(s[len("[RECEIPT]"):].strip())
    return None


def _input_value(v) -> tuple[str, str | None] | None:
    """(value text, unit) of one receipt input: a plain value, a period {start, end} -> 'a..b', or
    {"value": 120, "unit": "kg N/ha"}. None for anything else."""
    def plain(x):
        return isinstance(x, (str, int, float)) and not isinstance(x, bool)
    if isinstance(v, dict) and "start" in v and "end" in v:
        return (f"{v['start']}..{v['end']}", None) if plain(v["start"]) and plain(v["end"]) else None
    unit = None
    if isinstance(v, dict) and "value" in v:
        unit = v["unit"].strip() if isinstance(v.get("unit"), str) and v["unit"].strip() else None
        v = v["value"]
    return (str(v), unit) if plain(v) else None


def read_receipt(text: str, trusted_run: bool = True) -> dict:
    """-> {"inputs": {name: value text}, "units": {name: unit}, "scenario": str | None, "kind": str | None}."""
    out = {"inputs": {}, "units": {}, "scenario": None, "kind": None}
    if not trusted_run or not text:
        return out
    lines = text.split("\n")
    rec = _server_receipt(lines)
    tops, inputs = [], []                       # objects that may name the scenario / kind; input objects
    if rec is not None:
        tops.append(rec)
        if isinstance(rec.get("inputs"), dict):
            inputs.append(rec["inputs"])
    for line in lines:
        s = line.strip()
        if s.startswith("[INPUTS]"):
            obj = _json_obj(s[len("[INPUTS]"):].strip())
            if obj is not None:
                inputs.append(obj)
    vals: dict = {}
    bad: set = set()
    for obj in inputs:                          # the receipt's own inputs first
        for k, v in obj.items():
            k = str(k)
            if k in _SCENARIO_KEYS or k in _KIND_KEYS:
                continue
            iv = _input_value(v)
            if iv is None:
                continue
            if k not in vals:
                vals[k] = iv
            elif compare(vals[k][0], iv[0]) is not True or (vals[k][1] or iv[1]) and vals[k][1] != iv[1]:
                bad.add(k)                      # two sources disagree: no claim from this name
    out["inputs"] = {k: v[0] for k, v in vals.items() if k not in bad}
    out["units"] = {k: v[1] for k, v in vals.items() if k not in bad and v[1]}
    for field, keys in (("scenario", _SCENARIO_KEYS), ("kind", _KIND_KEYS)):
        seen = {d[k].strip() for d in [*tops, *inputs] for k in keys if isinstance(d.get(k), str) and d[k].strip()}
        if len({U.case_slug(x) for x in seen}) == 1:
            x = sorted(seen)[0]
            out[field] = U.case_slug(x) if field == "kind" else x
    return out


def receipt_inputs(text: str, trusted_run: bool = True) -> dict[str, str]:
    """name -> value text of the inputs a run reports it used (a period {start, end} becomes 'a..b')."""
    return read_receipt(text, trusted_run)["inputs"]


def receipt_scenario(text: str, trusted_run: bool = True) -> str | None:
    """The scenario a run reports it belongs to (a "scenario" or "case" field). None when the receipt does not say."""
    return read_receipt(text, trusted_run)["scenario"]


def receipt_kind(text: str, trusted_run: bool = True) -> str | None:
    """The kind of step a run reports ("calibration", "simulation", ...): a "run_kind" or "operation" field."""
    return read_receipt(text, trusted_run)["kind"]


def input_for(key: str, topic: str | None, inputs: dict, profile: dict) -> str | None:
    """The receipt input that IS this rule value, by code: the same name (spelling folded), or the KI variable
    that the rule's key names (its name or an alias). None when no input matches."""
    if not inputs or not key:
        return None
    mine = {U._joined(key), U._joined(topic or "")} - {""}
    var = lg._variable(key, profile)
    if var:
        tv = next((x for x in profile.get("tracked_vars") or [] if x.get("name") == var), {})
        mine |= {U._joined(n) for n in [var, *(tv.get("aliases") or [])]}
    for name in inputs:
        if U._joined(name) in mine:
            return name
    k = ev._key(U.fold(key))
    for name in inputs:
        if ev.same_key(ev._key(U.fold(name.replace("_", " "))), k):
            return name
    return None


# ---------------------------------------------------------------------------- comparing values (Opus M5)

_NUM = r"-?(?:\d[\d,]*(?:\.\d+)?|\.\d+)(?:e[-+]?\d+)?"
# a number range written "120-150", "120 - 150", "120 to 150" or "120..150", with or without unit words (Opus N5)
_NUM_RANGE = re.compile(rf"({_NUM})\s*(?:\.\.|-|to)\s*({_NUM})(?:\s+([^\d\s].*))?")


def _unit_words(tail) -> str:
    """The unit words after a number, folded: "years" -> "year", "kg N/ha" -> "kgnha", "m3/s" stays "m3/s"; ""
    when there are none."""
    j = U._joined(tail or "")
    return j[:-1] if len(j) > 3 and j.endswith("s") and j[-2].isalpha() else j


def _dnum(s: str):
    v = U._dec(s.replace(",", ""))
    return U._norm(v) if v is not None else None


def _point(s: str):
    """One end of a period: ("date", "YYYY-MM-DD") or ("year", 2003); None for anything else."""
    s = s.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return ("date", s)
    if re.fullmatch(r"(?:1[89]|20)\d\d", s):
        return ("year", int(s))
    return None


def _shape(x) -> tuple:
    """What kind of value a text is: ("range", (start, end)), ("date", d), ("num", (n, unit words)),
    ("pct", (n, unit words)), ("nrange", (lo, hi, unit words)) or ("text", t)."""
    s = str(x).strip()
    if ".." in s:
        p = s.split("..")
        if len(p) == 2 and _point(p[0]) and _point(p[1]):
            return ("range", (_point(p[0]), _point(p[1])))
    f = U.fold(s)
    m = _NUM_RANGE.fullmatch(f)
    ns = U.numbers(s)
    if len(ns) == 2 and all(n["type"] == "year" for n in ns) and len(f) <= 12:
        return ("range", (("year", int(ns[0]["value"])), ("year", int(ns[1]["value"]))))
    if m and _dnum(m.group(1)) and _dnum(m.group(2)):
        return ("nrange", (_dnum(m.group(1)), _dnum(m.group(2)), _unit_words(m.group(3))))
    if ".." in s:
        return ("text", f)
    if len(ns) == 1 and ns[0]["type"] == "date" and f == ns[0]["value"]:
        return ("date", ns[0]["value"])
    # the number first, then the unit text, which may hold digits ("1 m3/s", "5 km2", "1 m^3/s", "1 kg m-2 s-1",
    # "120 kg N ha-1"; codex r3 5, codex r4 4, Opus r4 F3)
    ln = U.lead_number(s)
    if ln:
        n, tail = ln
        # "70%" is not compared with 0.7 or 70: a percent only with a percent
        return ("pct" if n["pct"] else "num", (U._norm(n["value"]), _unit_words(tail)))
    return ("text", f)


def _same_end(a, b, end: bool) -> bool:
    if a[0] == b[0]:
        return a[1] == b[1]
    y, d = (a, b) if a[0] == "year" else (b, a)  # a year range end vs a dated period end: the whole year
    return d[1] == f"{y[1]}-12-31" if end else d[1] == f"{y[1]}-01-01"


def compare(a, b) -> bool | None:
    """Equal as values? True / False, or None when the two are not the same kind of value (a duration "2" and a
    period, a number and a word): then no claim is made. Numbers by value (120 = 120.0), dates exactly, periods
    end by end (a year range 2003-2010 = 2003-01-01..2010-12-31), text without case."""
    sa, sb = _shape(a), _shape(b)
    if sa[0] != sb[0]:
        return None
    if sa[0] == "range":
        return _same_end(sa[1][0], sb[1][0], False) and _same_end(sa[1][1], sb[1][1], True)
    if sa[0] in ("num", "pct", "nrange"):
        ua, ub = sa[1][-1], sb[1][-1]
        if ua and ub and ua != ub:
            return None                         # "3 years" / "3 months", "kg N/ha" / "lb/ac": no claim (Opus N5)
        return sa[1][:-1] == sb[1][:-1]
    return sa[1] == sb[1]


def ruled(val, uom):
    """A rule's value with its unit of measure written after it ("120" + "kg N/ha" -> "120 kg N/ha"), so that a
    receipt value with other unit words is not compared with it (Opus N5). Only numbers without unit words."""
    if val is None or not isinstance(uom, str) or not uom.strip():
        return val
    sh = _shape(val)
    return f"{val} {uom.strip()}" if sh[0] in ("num", "pct", "nrange") and not sh[1][-1] else val


def same_value(a, b) -> bool:
    """Proven equal (compare is True)."""
    return compare(a, b) is True


def _unit_ok(rule_unit, receipt_unit) -> bool:
    """A receipt value given with a unit is compared only with a rule in the same unit (or a rule without one)."""
    return not rule_unit or not receipt_unit or U._joined(rule_unit) == U._joined(receipt_unit)


def _rank(u: dict) -> int:
    """Which value wins for one name (lower wins): a one-off rule, then a scenario rule, then a rule for all runs;
    at each level a rule for one kind of step before a rule for every step."""
    base = 0 if u.get("lifetime") == "once" else (1 if (u.get("applies_to") or "all") != "all" else 2)
    return base * 2 + (0 if (u.get("operation") or "all") != "all" else 1)


def _op_fits(op: str | None, kind: str | None) -> bool:
    op = op or "all"
    return op == "all" or (kind is not None and (kind == op or kind.startswith(op + "_")))


def select_values(values: list[dict], kind: str | None) -> list[dict]:
    """The snapshot values that apply to a run of this kind: those for its kind of step (or for every step), and per
    name only the best-ranked ones."""
    fit = [v for v in values if _op_fits(v.get("operation"), kind)]
    best: dict = {}
    for v in fit:
        best[v["key"]] = min(best.get(v["key"], 99), v.get("rank", 99))
    return [v for v in fit if v.get("rank", 99) == best[v["key"]]]


def _ops_overlap(a: str | None, b: str | None) -> bool:
    """Two rules can apply to the same run: one is for every step, or they are for the same kind of step."""
    return _op_fits(a, b or "all") or _op_fits(b, a or "all")


def _then(snap: dict, uid: str, key: str):
    """The value a snapshot held for unit#key (a range as 'a..b'); None when it holds none."""
    for v in snap.get("values") or []:
        if v.get("unit") == uid and v.get("key") == key:
            return f"{v['start']}..{v['end']}" if v.get("kind") == "range" else v.get("value")
    return None


def _rule_unit(u: dict | None, key: str):
    """The unit of measure of the rule's value for `key`."""
    return next((a.get("unit") for a in (u or {}).get("attachments") or [] if a.get("key") == key), None)


# turns kimem never read (an encode given up, words not known): w["not_read"] = [first, last] position (Opus N1)
def _mark_not_read(w: dict, pos) -> None:
    p = [int(pos[0]), int(pos[1])]
    nr = w.get("not_read")
    w["not_read"] = [min(nr[0], p), max(nr[1], p)] if nr else [p, p]


def _blind(w: dict, pos) -> bool:
    """A run at or after a turn kimem never read: no claim that depends on rules (Opus N1)."""
    nr = w.get("not_read")
    return bool(nr) and (pos is None or tuple(pos) >= tuple(nr[0]))


def _after_not_read(w: dict, units: dict, u: dict | None) -> bool:
    """The rule (and the rules its value is computed from) was set after every turn kimem never read, so no such
    turn can have changed it since."""
    nr = w.get("not_read")
    if not nr:
        return True
    if not u:
        return False
    ids = [*(u.get("derived_from") or []), *(a.get("base_ref") for a in u.get("attachments") or [])]
    deps = [units.get(i) for i in ids if i and not str(i).startswith("F:")]
    return all(x is not None and _pos_of(x) > tuple(nr[1]) for x in [u, *deps])


# turns read only in part (codex r3 1, Opus M1): some entries were dropped, or some sentences no rule holds
PARTIAL_REASONS = ("entries_dropped", "not_covered")
NOT_READ_REASONS = ("given_up", "words_unknown")
LATE_REASONS = ("given_up", "entries_dropped", "not_covered")    # retried once more, later (r3 design)
ONCE_REASONS = ("entries_dropped", "not_covered", "given_up")   # 0.3.1: stored once (in the unread part)
# words that may change rules without naming them ("halve all rates", "ignore the previous settings"), and words
# of a change by an amount ("Increase it by 10", "Use 25% more N"; codex r4 3, Opus r4 F2)
_TOUCH_ALL = re.compile(r"\b(all|every|everything|previous|previously|earlier|before|settings?|rules?|defaults?|"
                        r"instead|same|other|ignore|revert|undo|halve[ds]?|halving|double[ds]?|doubling|half|twice|"
                        r"increase[ds]?|increasing|decrease[ds]?|decreasing|raise[ds]?|raising|lower(?:ed|ing|s)?|"
                        r"reduce[ds]?|reducing|reduction|more|less|higher|times|scale[ds]?|scaling|multipl(?:y|ied|ies)|"
                        r"percent|by)\b|%")


def _words_touch(text, names, values, exact=()) -> bool:
    """Words kimem read only in part may change this rule: they name its key or topic (`names`; `exact`: KI
    variable names, matched whole), hold one of `values`, or speak of rules in general. When unsure: True."""
    f = U.fold(text or "")
    if not f or _TOUCH_ALL.search(f):
        return True
    toks = {t.rstrip("s") for t in re.findall(r"[a-z0-9]+", f)}
    jt = U._joined(f)
    for n in [*names, *exact]:
        if not isinstance(n, str) or not n.strip():
            continue
        j = U._joined(n)
        if (len(j) >= 4 and j in jt) or j.rstrip("s") in toks:
            return True
        if n in names:
            cw = U._content_words(n)
            if not cw or any(c.rstrip("s") in toks for c in cw):
                return True                     # a name with no word to check ("N rate"): unsure
    nk = U.num_keys(f, factor=True)
    for v in values:
        s = "" if v is None else str(v)
        if not s.strip():
            continue
        if U.num_keys(s) & nk or (not U.numbers(s) and U.in_words(s, f)):
            return True
    return False


def _partly_read(w: dict, units: dict, uid, key, hi, values, profile=None) -> bool:
    """A turn read only in part sits at or before `hi` (None: now), and its words may touch the rule: no claim about
    this value (codex r3 1, Opus M1). Also a turn BEFORE the rule's own turn: it may hold a rule of higher rank (a
    scenario, one kind of step, a one-off) for the same value (Opus r4 F1)."""
    items = [x for x in w.get("unread") or [] if x.get("reason") in PARTIAL_REASONS]
    if not items:
        return False
    u = units.get(uid) if isinstance(uid, str) else None
    chain = []
    if u:
        ids = [*(u.get("derived_from") or []), *(a.get("base_ref") for a in u.get("attachments") or [])]
        chain = [u, *(units[i] for i in ids if isinstance(i, str) and i in units)]
    names = [key, *(n for x in chain for n in [x.get("topic"), *(a.get("key") for a in x.get("attachments") or [])])]
    exact = []
    var = lg._variable(key, profile or {}) if isinstance(key, str) and key else None
    if var:
        tv = next((x for x in (profile or {}).get("tracked_vars") or [] if x.get("name") == var), {})
        exact = [var, *(tv.get("aliases") or [])]
    for x in items:
        p = (x["session"], x["turn"])
        if hi is not None and p > tuple(hi):
            continue
        if _words_touch(x.get("text"), names, values, exact):
            return True
    return False


def _open_item(x: dict) -> bool:
    """An unread item that may still change the rules: waiting for its encode, or to be retried once more later."""
    if x.get("reason") in ("pending", "encode_failed"):
        return True
    return x.get("reason") in LATE_REASONS and not x.get("late_tried") and bool((x.get("text") or "").strip())


def _refresh_not_read(w: dict) -> None:
    """w["not_read"] from the turns still not read (given up, words not known) and the ones whose words are no longer
    kept (w["not_read_lost"]); a turn read later no longer counts (r3 design)."""
    nr: dict = {}
    lost = w.get("not_read_lost")
    if lost:
        nr["not_read"] = [list(lost[0]), list(lost[1])]
    for x in w.get("unread") or []:
        if x.get("reason") in NOT_READ_REASONS:
            _mark_not_read(nr, (x["session"], x["turn"]))
    if nr:
        w["not_read"] = nr["not_read"]
    else:
        w.pop("not_read", None)


def _changed_after(w: dict, u: dict, q: tuple) -> bool:
    """Unit u was made or changed by a turn after q."""
    units = w.get("units") or {}
    if _pos_of(u) > q:
        return True
    if any(e.get("unit") == u["id"] and tuple(e["pos"]) > q for e in w.get("log") or []):
        return True
    sb = u.get("superseded_by")
    if isinstance(sb, str) and sb in units and _pos_of(units[sb]) > q:
        return True
    if _ints(u.get("withdrawn_at"), 2) and tuple(u["withdrawn_at"]) > q:
        return True
    if any(isinstance(c, dict) and _ints(c.get("pos"), 2) and tuple(c["pos"]) > q for c in u.get("computed") or []):
        return True
    return any(isinstance(s, list) and len(s) >= 2 and _ints(s[:2], 2) and tuple(s[:2]) > q for s in u.get("seen") or [])


def _names_of(u: dict) -> list[str]:
    return [n for n in [u.get("topic"), *(a.get("key") for a in u.get("attachments") or [])] if isinstance(n, str)]


def _same_topic(a: list[str], b: list[str]) -> bool:
    """Two rules may be about the same thing: a name in common, or a content word in common; a name with no
    content word ("N rate") is unsure: True."""
    for x in a:
        for y in b:
            cx, cy = {c.rstrip("s") for c in U._content_words(x)}, {c.rstrip("s") for c in U._content_words(y)}
            if U._joined(x) == U._joined(y) or not cx or not cy or cx & cy:
                return True
    return False


def _refs(u: dict) -> list:
    return [r for r in [*(u.get("derived_from") or []), *(a.get("base_ref") for a in u.get("attachments") or [])]
            if isinstance(r, str)]


def _deps_of(units: dict, u: dict) -> list[dict]:
    """Every rule u's value is computed from, also through other computed rules."""
    out, seen, todo = [], set(), _refs(u)
    while todo:
        r = todo.pop()
        if r in seen or r not in units:
            continue
        seen.add(r)
        out.append(units[r])
        todo += _refs(units[r])
    return out


def _late_in_order(old: dict, new: dict, q) -> bool:
    """A turn read late (after later turns) is used only when it cannot clash with them: it changes no rule that a
    later turn made or changed, and it adds no rule on a topic a later turn set (r3 design). Otherwise it stays
    unread (safe: no claim)."""
    q = tuple(q)
    ou, nu = old.get("units") or {}, new.get("units") or {}
    later = [u for u in ou.values() if _pos_of(u) > q]
    for uid, u in ou.items():
        if nu.get(uid) != u and _changed_after(old, u, q):
            return False
    for uid, u in nu.items():
        if ou.get(uid) == u:
            continue
        # its value would be computed from a rule made or changed after its turn (codex r4 1: the value then, not now)
        if any(_changed_after(old, d, q) for d in _deps_of(ou, {**u, "id": uid})):
            return False
        if uid in ou:
            continue
        if any(r in ou and _pos_of(ou[r]) > q for r in _refs(u)):
            return False
        if later and any(_same_topic(_names_of(u), _names_of(x)) for x in later):
            return False
    return True


NOTE_CAP_V3 = 12000          # tokens (est_tokens); plan 13.2

# kimem 0.3.1 (docs/COMPACTION_v0.3.1.md): the limits are shares of the agent model's context window.
# Only windows with a source (a file of this tree or the vendor's page; the doc lists each). A name matches exactly,
# after dropping a vendor part ("deepseek/deepseek-chat") or a date at the end ("-2024-08-06", "-20240806", "-0613");
# no name starts.
MODEL_WINDOWS = {"deepseek-chat": 128_000,       # work/api_agent/memory_methods.py:55 (deepseek-chat context length)
                 "qwen3.8-27b": 991_000,         # small_models/reviews/BRIEF.md:14 (Bailian, ~991k, checked)
                 "qwen3.8-27b-local": 262_144,   # local vLLM serve_qwen27b.sh: --max-model-len 262144
                 "deepseek-reasoner": 128_000,   # twin of deepseek-chat (memory_methods.py:55); legacy name
                 "qwen3.8-flash": 1_000_000}     # alibabacloud.com/help/en/model-studio/qwen3-8-flash
DEFAULT_WINDOW = 32_000                          # a model not in the table (one log line says so)
MAX_WINDOW = 128_000                             # kimem's numbers never go above the 128k ones (effective window)
SYSTEM_TOKENS_GUESS = 15_000                     # system prompt + tool schemas, when context.py does not measure them
COMPACT_SHARE, FALLBACK_SHARE, NOTE_SHARE = 0.5, 0.8, 0.25
FORCING_SHARE, BATCH_SHARE, MIN_COMPACT_SHARE = 0.75, 0.25, 0.2   # never above today's numbers (min)
TOOL_KEEP_MIN = 2000                             # an emergency-cut tool output keeps at least this (start + end)
OVER_LIMIT_LINE = "- the memory note is over its size limit; oldest details were cut"
_DATE_END = re.compile(r"-(?:\d{4}-\d{2}-\d{2}|\d{8}|\d{6}|\d{4})$")
_WARNED: set = set()


def _table_window(model: str | None) -> int | None:
    """The model's real context window from MODEL_WINDOWS, or None when the table does not have it."""
    name = str(model or "").strip().lower().rsplit("/", 1)[-1]     # "deepseek/deepseek-chat" -> "deepseek-chat"
    for n in (name, _DATE_END.sub("", name)):
        if n in MODEL_WINDOWS:
            return MODEL_WINDOWS[n]
    return None


def window_for(model: str | None) -> int:
    """The model's real context window (tokens); DEFAULT_WINDOW with one log line when the table does not have it."""
    real = _table_window(model)
    if real is not None:
        return real
    name = str(model or "").strip().lower().rsplit("/", 1)[-1]
    if name not in _WARNED:
        _WARNED.add(name)
        print(f"kimem: window unknown for {model}, using {DEFAULT_WINDOW}", file=sys.stderr)
    return DEFAULT_WINDOW


_LABEL = re.compile(r"^(?:session (\d+), )?turn (\d+)$")


def _label_pos(label: str, session: int) -> tuple[int, int] | None:
    """"turn 3" -> (session, 3); "session 1, turn 3" -> (1, 3); other labels -> None."""
    m = _LABEL.match(label)
    return (int(m.group(1)) if m.group(1) else session, int(m.group(2))) if m else None


def _norm_words(t) -> str:
    return rd.no_gate_phrase(str(t or "").strip())


def _least(n: int, make, fits) -> tuple[int, str]:
    """-> (k, make(k)) for the smallest k in 1..n whose text fits (more cut = shorter), else (n, make(n)). Tries n
    first, then halves (about log2(n) redraws instead of n)."""
    done = {n: make(n)}
    if not fits(done[n]):
        return n, done[n]
    lo, hi = 1, n
    while lo < hi:
        mid = (lo + hi) // 2
        done[mid] = make(mid)
        if fits(done[mid]):
            hi = mid
        else:
            lo = mid + 1
    return lo, done[lo]
MAX_ATTEMPTS = 3
PROPOSAL_HEAD, PROPOSAL_TAIL = 4000, 2000
MAX_UNIT_LINES = 120
MAX_KNOWN = 80


# ============================================================================ reads (plan section 11)

def _family(tool: str) -> str:
    return {"read_ki_file": "ki", "read_project_file": "project", "read_skill": "skill",
            "read_work_file": "work"}.get(tool, tool)


def _identity(e: dict) -> tuple:
    a = e.get("args") or {}
    return (_family(e.get("tool") or ""), str(a.get("ki") or ""), str(a.get("path") or a.get("name") or "").strip("/"))


def split_reads(R: dict, E: list[dict]) -> None:
    """File reads stay in R["reads"]; searches / inspections go to R["searches"], keyed by their arguments."""
    by_j = {e["j"]: e for e in E if e.get("j") is not None}
    files, searches = [], []
    for r in R["reads"]:
        if r["tool"] in FILE_READS:
            files.append(r)
        else:
            a = (by_j.get(r.get("msg")) or {}).get("args") or {}
            tgt = " ".join(f"{k}={a[k]}" for k in ("ki", "subdir", "pattern", "name", "path", "query") if a.get(k))
            searches.append(dict(r, target=tgt))
    R["reads"], R["searches"] = files, searches


class Reads3:
    """Mixin: plan section 11 (keep_recent 3, file reads vs searches, re-read kept whole, new short form)."""
    reads = 3

    def records(self, raw, extracted=None, found=None):
        E, R, profile = super().records(raw, extracted=extracted, found=found)
        split_reads(R, E)
        return E, R, profile

    @staticmethod
    def _first_core(E: list[dict], profile: dict) -> set[int]:
        core = set(profile.get("core_files") or ["SKILL.md"])
        out, seen = set(), set()
        for e in E:
            if e["type"] == tx.READ and e.get("tool") in FILE_READS and e.get("target") in core \
                    and e["target"] not in seen and e.get("j") is not None:
                seen.add(e["target"])
                out.add(e["j"])
        return out

    def _move_freeze(self, raw, E, R, profile) -> None:
        st = self.state
        old = max(st.get("freeze", 0), st.get("checkpoint", 0))
        super()._move_freeze(raw, E, R, profile)
        new = st.get("freeze", 0)
        if new <= old:
            return
        whole = set(st.get("whole") or [])
        rr = set(st.get("whole_reread") or [])
        cp = st.get("checkpoint", 0)
        reads = [e for e in E if e["type"] == tx.READ and e.get("tool") in FILE_READS and e.get("j") is not None
                 and e["j"] >= cp]
        for e in reads:
            k = e["j"]
            if not (old <= k < new) or k in whole:
                continue
            ident = _identity(e)
            same = [x["j"] for x in reads if _identity(x) == ident and x["j"] != k]
            earlier_short = [k2 for k2 in same if k2 < k and k2 < new and k2 not in whole and k2 not in rr]
            kept = [k2 for k2 in same if k2 in rr]
            if earlier_short and not kept:
                rr.add(k)
        st["whole_reread"] = sorted(rr)

    def _view(self, raw, E, R) -> list[dict]:
        st = self.state
        freeze = st.get("freeze", 0)
        whole = set(st.get("whole") or []) | set(st.get("whole_reread") or [])
        by_j = {e["j"]: e for e in E if e.get("j") is not None}
        return [self._shorten(raw, k, by_j.get(k), R) if k < freeze and k not in whole else wire(raw[k])
                for k in self._view_idx(raw)]

    def _shorten(self, raw, k, e, R) -> dict:
        m = raw[k]
        if m.get("role") == "tool" and e is not None and e["type"] == tx.READ and e.get("tool") in FILE_READS:
            text = ev.text_of(m)
            if len(text) >= 1200:
                path = (e.get("args") or {}).get("path") or e.get("target") or ""
                return dict(wire(m), content=(f"[{e['tool']} {path}: {len(text)} characters, shortened after use. "
                                              f"Use your notes and plan; recall or re-read the file if you need it "
                                              f"for the current step.]"))
        return super()._shorten(raw, k, e, R)


class KITypedV2Reads(Reads3, KITyped):
    """Ablation: 0.2 memory + only the 0.3 read changes."""
    name = "ki_typed_v2_reads"

    def __init__(self, **kw):
        kw.setdefault("keep_recent", 3)
        super().__init__(**kw)


# ============================================================================ helpers

def _approval_turns(E: list[dict]) -> dict[int, bool]:
    return {e["turn"]: U.is_approval_only(e["text"]) for e in E if e["type"] == tx.USER and e.get("known")}


def _rule_turn(E: list[dict], turn: int) -> int:
    appr = _approval_turns(E)
    t = turn
    while t > 1 and appr.get(t):
        t -= 1
    return t if not appr.get(t) else turn


def _proposal(raw: list[dict], i: int) -> tuple[str, int | None]:
    for k in range(i - 1, -1, -1):
        m = raw[k]
        if ev.is_real_user(m):
            break
        if m.get("role") == "assistant" and not m.get("tool_calls") and ev.text_of(m).strip():
            return ev.text_of(m), k
    # the agent's last final reply may sit before an earlier user message (gate answers): look one turn further
    for k in range(i - 1, -1, -1):
        m = raw[k]
        if m.get("role") == "assistant" and not m.get("tool_calls") and ev.text_of(m).strip():
            return ev.text_of(m), k
    return "", None


def _clip_proposal(text: str) -> str:
    if len(text) <= PROPOSAL_HEAD + PROPOSAL_TAIL:
        return text
    return text[:PROPOSAL_HEAD] + f"\n[... {len(text) - PROPOSAL_HEAD - PROPOSAL_TAIL} characters cut ...]\n" \
        + text[-PROPOSAL_TAIL:]


def _op_ok(u: dict, kind: str | None) -> bool:
    """A rule for one kind of step ("every calibration uses KGE") is compared only with runs whose receipt says that
    kind; a rule for all steps with every run."""
    op = u.get("operation") or "all"
    return op == "all" or (kind is not None and (kind == op or kind.startswith(op + "_")))


def _limits(units: dict) -> list[tuple[dict, dict]]:
    """The limits and prohibitions in force: (rule, attachment)."""
    return [(u, a) for u in units.values() if u["status"] == "active"
            for a in u["attachments"] if a["kind"] == "bound" or a.get("excluded")]


def _limit_verdict(w, units, u, a, ins, in_units, case, kind, profile):
    """One limit or prohibition in force against what a run's receipt shows: None (not for this run or no such
    input), "ok", "bad" (broken) or "unsure" (cannot tell). `case`: the run's scenario."""
    if u["applies_to"] != "all" and not U.governs(u["applies_to"], case):
        return None
    if not _op_ok(u, kind):
        return None
    name = input_for(a["key"], u["topic"], ins, profile or {})
    if name is None:
        return None
    if not _after_not_read(w, units, u) or not _unit_ok(a.get("unit"), (in_units or {}).get(name)):
        return "unsure"
    if compare(ins[name], ruled("0", a.get("unit"))) is None and _shape(ins[name])[0] == "num":
        return "unsure"                         # "250 lb/ac" against a limit in kg N/ha (Opus N5)
    bad = unsure = False
    if a["kind"] == "bound":
        x, lim = lg._num(ins[name]), lg._num(a.get("value"))
        if x is None or lim is None:
            unsure = True
        elif (a["op"] == "<=" and x > lim) or (a["op"] == ">=" and x < lim):
            bad = True
    if a.get("excluded") and a["kind"] != "derived":
        c = compare(ins[name], ruled(a.get("value"), a.get("unit")))
        if c is None:
            unsure = True
        elif c:
            bad = True
    if bad:
        # a turn read only in part may have changed the limit (codex r3 1)
        return "unsure" if _partly_read(w, units, u["id"], a["key"], None, [ins[name], a.get("value")], profile) \
            else "bad"
    return "unsure" if unsure else "ok"


def _checkable(u: dict) -> bool:
    return any(a["kind"] in U.ATT_KINDS and not a.get("relative") for a in u.get("attachments") or [])


def _pos_of(u: dict) -> tuple:
    return tuple(u["source"]["pos"])


def _sig(u: dict) -> str:
    last = (u.get("computed") or [{}])[-1].get("value")
    return f"{u['id']}:{u['status']}:{u.get('reason')}:{u.get('clash')}:{u['lifetime']}:{u['applies_to']}:{last}"


# ============================================================================ the 0.3 arm

class KITypedV3(Reads3, KITyped):
    name = "ki_typed_v3"
    layer_w = 3
    # owner 2026-11-16: no "runs whose receipt does not say their scenario" warning while receipts do not carry a
    # scenario (it lumped every run together); turn on once they do
    scenario_warning = False

    def __init__(self, *, records_arm: bool = False, words_only: bool = False, **kw):
        kw.setdefault("keep_recent", 3)
        kw["extractor"] = False                    # the encoder replaces 0.2's extractor
        super().__init__(**kw)
        self.records_arm, self.words_only = records_arm, words_only
        self.window = None                         # 0.3.1: the model's window, once set_model is called
        self.window_default = None                 # 0.3.1: the model name when its window is the 32k default guess
        self._today = (self.budget_tokens, self.fallback_tokens, self.forcing_budget_tokens, self.batch_tokens,
                       self.min_compact_tokens)
        self._cut = None                           # 0.3.1: what the carry size check cuts (see _carry)
        self._whole = None                         # 0.3.1: the carry's user words / reports, not clipped (_carry_once)
        self.note_tokens = None                    # 0.3.1: the note / carry limit (tokens), once the window is known

    # ------------------------------------------------------------------ 0.3.1: limits from the model's window
    def set_model(self, model: str | None = None, system_tokens: int | None = None) -> None:
        """The agent's model name and the measured size of its system prompt + tool schemas (agent_loop/context.py
        calls this before each prepare). No name: today's numbers. Both are kept in the state for a later carry."""
        if not isinstance(self.state, dict):
            return
        if model:
            self.state["llm_model"] = str(model)
        if system_tokens:
            self.state["system_tokens"] = int(system_tokens)
        model = self.state.get("llm_model")
        if not model:
            return
        self.window_default = None if _table_window(model) is not None else str(model)
        w = self.window = min(window_for(model), MAX_WINDOW)     # effective window: never above the 128k numbers
        budget, fallback, forcing, batch, min_compact = self._today
        self.system_tokens = int(self.state.get("system_tokens") or SYSTEM_TOKENS_GUESS)
        self.budget_tokens = int(COMPACT_SHARE * w)
        self.fallback_tokens = FALLBACK_SHARE * w
        self.forcing_budget_tokens = min(forcing, int(FORCING_SHARE * w))
        self.batch_tokens = min(batch, int(BATCH_SHARE * w))
        self.min_compact_tokens = min(min_compact, int(MIN_COMPACT_SHARE * w))
        # small window: the note may take at most half of what is left under the fallback line after the system part
        self.note_tokens = int(min(NOTE_SHARE * w, max(0.0, self.fallback_tokens - self.system_tokens) / 2))

    def carry_cap(self) -> int:
        """The hard size limit of the carry's NOTE part, in characters (0.3.2: the kimem-state line is not counted:
        the model never sees it, see _view)."""
        return int(self.note_tokens * CHARS_PER_TOKEN) if self.window else CARRY_MAX_CHARS

    def _fit_window(self, view: list[dict], info: dict) -> list[dict]:
        """0.3.1 last step of prepare: the request (system part + note + messages) must end under the fallback line.
        Sized against the space really left: the biggest tool output is cut to its start and end, then the size is
        checked again. If what is left (note, user words, small outputs) still does not fit, say so in the log."""
        def total(v):
            return est_tokens(v) + self.system_tokens
        if total(view) <= self.fallback_tokens:
            return view
        view, cut = list(view), 0
        while total(view) > self.fallback_tokens:
            tools = [k for k, m in enumerate(view) if m.get("role") == "tool" and isinstance(m.get("content"), str)]
            if not tools:
                break
            k = max(tools, key=lambda i: len(view[i]["content"]))
            c = view[k]["content"]
            keep = max(TOOL_KEEP_MIN, int(len(c) - (total(view) - self.fallback_tokens) * CHARS_PER_TOKEN - 200))
            if keep >= len(c) - 100:               # nothing left to gain from tool outputs
                break
            head = keep // 3                       # the end holds the error lines: it keeps two thirds
            view[k] = dict(view[k], content=f"{c[:head]}\n[... {len(c) - keep} {CLIP_MARK} ...]\n"
                                            f"{c[len(c) - (keep - head):]}")
            cut += 1
        if cut:
            info["window_clipped"] = cut
        if total(view) > self.fallback_tokens:
            info["still_over_window"] = round(total(view))
            print(f"kimem: the request is still over the limit ({round(total(view))} of {round(self.fallback_tokens)} "
                  "tokens) after cutting tool outputs; the note and messages left cannot be cut", file=sys.stderr)
        return view

    # ------------------------------------------------------------------ 0.3.2 S3: the model never sees the state line
    def _view(self, raw, E, R) -> list[dict]:
        """The view with the carried kimem-state line taken out of the outgoing copy of the carried user message
        (note and the user's new words stay; message count and order stay). kimem reads the state from the raw
        message (strip_carried), so nothing else changes."""
        return [self.outgoing(m) for m in super()._view(raw, E, R)]

    @staticmethod
    def outgoing(m: dict) -> dict:
        """The copy of a message that may go to the model (agent_loop/context.py's fallback path uses it too)."""
        return hide_state(m)

    def _items(self, raw, E, R, view) -> list[list]:
        rows = super()._items(raw, E, R, view)
        for row in rows:                           # the state line left out: its own label, not "clip"
            k = row[0]
            if row[-3] == "clip" and raw[k].get("role") == "user" and _state_span(raw[k].get("content")) is not None:
                row[-3] = "state_hidden"
        return rows

    # ------------------------------------------------------------------ unit state
    def _w3(self, session: int) -> dict:
        st = self.state
        w = st.get("w3")
        if w is None:
            w = U.new_state()
            w["session"] = session
            st["w3"] = w
        return w

    def _load_carried(self, E: list[dict], session: int) -> None:
        w = self.state.get("w3")
        if w is not None and w.get("session") == session:
            return
        for e in E:
            if e["type"] != tx.USER:
                continue
            _, carried = strip_carried(e.get("raw_text") or "")
            if carried is None:
                continue
            fresh = U.new_state()
            fresh["session"] = session
            if isinstance(carried, dict) and carried.get("version") == 3:
                fresh.update(load_units(carried, session))
            self.state["w3"] = fresh
            return
        if w is None:
            self._w3(session)
        elif w.get("session") != session:
            w["session"] = session

    # ------------------------------------------------------------------ records
    def records(self, raw, extracted=None, found=None):
        E, R, profile = super().records(raw, extracted=extracted, found=found)
        session = int(R.get("session_no") or 1)
        self._load_carried(E, session)
        try:
            self._check_earlier_runs(E, R)
        except Exception as ex:  # noqa: BLE001 — never a broken chat turn (Opus S4)
            R["earlier_runs"] = []
            self._run_check_failed(R, ex)
        self._layer_w(raw, E, R, profile, session)
        return E, R, profile

    def _run_check_failed(self, R, ex) -> None:
        """An unexpected error in the run checks: the run claim sections are dropped, the note stays, and the error
        is logged in the info (Opus S4). The carry then keeps no values used for this chat's runs."""
        for f in ("off_rule", "stale", "conflicts", "changed_rule", "scenario_unknown"):
            R[f] = []
        for r in R.get("receipts") or []:
            r["blind"] = True
        R["run_check_error"] = f"{type(ex).__name__}: {ex}"[:300]
        self.state["run_check_error"] = R["run_check_error"]

    @staticmethod
    def _check_earlier_runs(E, R) -> None:
        """Carried runs: fields of the wrong type are dropped (Opus S6); a carry not written by 0.3 has no receipt
        evidence behind its re-run / stale lines, so they are not shown (codex 8)."""
        v3_carry = False
        for e in E:
            if e["type"] == tx.USER:
                _, c = strip_carried(e.get("raw_text") or "")
                if c is not None:
                    v3_carry = isinstance(c, dict) and c.get("version") == 3
                    break

        def strs(d):
            return {str(k): v for k, v in d.items() if isinstance(v, str)} if isinstance(d, dict) else {}
        for r in R.get("earlier_runs") or []:
            if not v3_carry:
                r["rerun"], r["stale"] = None, None
            r["used_values"], r["inputs"], r["input_units"] = (strs(r.get("used_values")), strs(r.get("inputs")),
                                                               strs(r.get("input_units")))
            # a carry too big for what kimem writes is cut, never guessed: no inputs, so no re-run claim (Opus N6)
            r["inputs_cut"] = r.get("inputs_cut") is True
            if len(r["inputs"]) > INPUTS_KEEP or any(len(k) > INPUT_VALUE_CHARS or len(v) > INPUT_VALUE_CHARS
                                                     for k, v in r["inputs"].items()):
                r["inputs"], r["input_units"], r["inputs_cut"] = {}, {}, True
            for f in ("case", "run_kind", "snap", "rerun", "stale"):
                if not isinstance(r.get(f), str):
                    r[f] = None
            # the off-rule verdict made in an earlier chat: rows of 4 texts; anything else is "not known"
            off = r.get("off_rule")
            r["off_rule"] = [list(x) for x in off if isinstance(x, list) and len(x) == 4
                             and all(isinstance(y, str) for y in x)][:OFF_RULE_KEEP] \
                if isinstance(off, list) else None
            if not _ints(r.get("rule_pos"), 2):
                r["rule_pos"] = None
            r["case_known"] = r.get("case_known") is True

    def _layer_w(self, raw, E, R, profile, session) -> None:
        w = self._w3(session)
        units = w["units"]
        R["units"] = list(units.values())
        R["unread"] = sorted(w.get("unread") or [], key=lambda x: (x["session"], x["turn"]))
        R["not_read"] = w.get("not_read")
        R["changed_rule"] = []
        nums = []
        for u in units.values():
            nums += [s["text"] for s in u.get("spans") or []]
            nums += [" ".join(U._att_raws(a)) for a in u.get("attachments") or []]
            nums += [str(c.get("value")) for c in u.get("computed") or []]
        R["unit_numbers"] = nums
        if self.words_only:
            return
        # open choices settled by an active setting unit (plan 10.6)
        settled = [u for u in units.values() if u["status"] == "active" and u["kind"] == "setting"]
        def settles(c, u):
            """A user setting settles a KI choice when its name matches the choice's code name OR its label
            ("cultivar" settles INGENO, whose label is "cultivar ... code")."""
            names = [u["topic"], *(a["key"] for a in u["attachments"])]
            for nm in names:
                if U._joined(c["name"]) == U._joined(nm) or ev.same_key(ev._key(U.fold(c["name"])), ev._key(U.fold(nm))):
                    return True
                if c.get("label") and U.label_match(nm, c["label"]):
                    return True
            return False
        R["open_choices"] = [c for c in R.get("open_choices") or [] if not any(settles(c, u) for u in settled)]
        for f in R.get("found") or []:            # found facts never override a user setting (plan 10.6)
            if f.get("status") == "current" and any(
                    U._joined(f["key"]) in {U._joined(u["topic"]), *(U._joined(a["key"]) for a in u["attachments"])}
                    for u in settled):
                f["status"] = "covered"
        try:                                    # the run side never breaks a chat turn (Opus S4)
            self._snapshots(raw, E, R, profile, session, w)
        except Exception as ex:  # noqa: BLE001
            self._run_check_failed(R, ex)

    def _snapshots(self, raw, E, R, profile, session, w) -> None:
        """Each run: the rules in force when it ran (snapshot) and, from its receipt only, the values it used."""
        # only turns really read count: a turn whose encode was given up (or whose words are not known) was never
        # read, so a snapshot at it is not final, and runs at or after it get no claim (Opus N1)
        encoded = {tuple(p) for p in w.get("encoded") or []}
        snaps = w.setdefault("snapshots", {})
        cache: dict = {}
        run_snap = w.setdefault("run_snap", {})
        R["off_rule"] = []
        # a provider may repeat tool call ids (Opus S3): the k-th run with an id reads the k-th output with that id,
        # and its frozen snapshot is keyed by the session and the run's own record id, not by the call id alone
        outs: dict = {}
        for j, m in enumerate(raw):
            if m.get("role") == "tool":
                outs.setdefault(m.get("tool_call_id"), []).append(j)
        nth: dict = {}
        for r in R["receipts"]:
            rt = _rule_turn(E, r["turn"])
            rule_pos = (session, rt)
            cid = r.get("call_id")
            k = nth.get(cid, 0)
            nth[cid] = k + 1
            js = outs.get(cid) or []
            msg = js[k] if cid and len(js) > 1 and k < len(js) else r.get("msg")
            text = ev.text_of(raw[msg]) if msg is not None and msg < len(raw) else ""
            rc = read_receipt(text, trusted(r["tool"]))
            rkey = f"{session}:{r['id']}:{cid}" if cid else None
            frozen = run_snap.get(rkey) if rkey else None
            if frozen and frozen in snaps:     # a final run's case and snapshot never change later
                sid = frozen
                case, known = snaps[sid].get("case"), bool(snaps[sid].get("case_known"))
            else:
                case = rc["scenario"]           # from the receipt, nothing guessed
                known = case is not None
                sid = f"{session}-{rt}-{case or '?'}"
            snap = snaps.get(sid)
            if snap is None:
                snap = cache.get(sid) or self._snapshot(w, rule_pos, case, known, profile)
                cache[sid] = snap
                if rule_pos in encoded:
                    snap = dict(snap, final=True)
                    snaps[sid] = snap
            if snap.get("final") and rkey:
                run_snap[rkey] = sid
            inputs, kind = rc["inputs"], rc["kind"]
            # a value whose rule a turn read only in part may have changed gives no claim (codex r3 1, Opus M1)
            used, off = self._used(snap, w, inputs, rc["units"], kind, profile, hi=rule_pos)
            blind = _blind(w, rule_pos)
            if snap.get("final") and not blind:  # a turn not read (yet) gives no claim (Opus M3, N1)
                R["off_rule"] += [dict(x, receipt=r["id"]) for x in off]
            r.update(snap=sid, inputs=inputs, input_units=rc["units"], used_values=used, case=case, run_kind=kind,
                     rule_pos=list(rule_pos), case_known=known, snap_final=bool(snap.get("final")), blind=blind,
                     used=[f"{uk.split('#', 1)[1]}={val[:INPUT_VALUE_CHARS]}" for uk, val in used.items()])
        self._earlier_snapshots(R, w, profile)
        if not self.records_arm:
            self._later_changes(R, w, E, session, profile)
        self._conflicts(R, w, profile, session)

    @staticmethod
    def _used(snap, w, inputs, in_units, kind, profile, hi=None, names=None, blocked=None,
              unsure=None) -> tuple[dict, list]:
        """-> (unit#key -> the receipt value, values that differ from the rule in force). With `hi` (the run's rule
        position): a value whose rule a turn read only in part may have changed is not called off-rule; with
        `blocked` (a set) every such value is listed there. `names` (a set) gets the input names a rule covers;
        `unsure` (a set) the names a rule covers whose value is not proven to meet it (another unit, a value that
        cannot be compared; codex r4 2)."""
        used, off = {}, []
        for v in select_values(snap["values"], kind):
            u = w["units"].get(v["unit"]) or {}
            name = input_for(v["key"], u.get("topic") or v["key"], inputs, profile)
            if name is None:
                continue
            if not _unit_ok(v.get("unit_of_measure"), in_units.get(name)):
                if unsure is not None:
                    unsure.add(name)
                continue
            if names is not None:
                names.add(name)
            uk = f"{v['unit']}#{v['key']}"
            used[uk] = inputs[name]
            rule_val = f"{v['start']}..{v['end']}" if v["kind"] == "range" else v.get("value")
            cmp = compare(inputs[name], ruled(rule_val, v.get("unit_of_measure"))) if rule_val is not None else None
            bad = cmp is False
            if unsure is not None and rule_val is not None and cmp is None:
                unsure.add(name)
            if hi is not None and (bad or blocked is not None) \
                    and _partly_read(w, w["units"], v["unit"], v["key"], hi, [inputs[name], rule_val], profile):
                if blocked is not None:
                    blocked.add(uk)
                continue
            if bad:
                off.append({"unit": v["unit"], "key": v["key"], "used": inputs[name], "rule": str(rule_val)})
        return used, off

    def _earlier_snapshots(self, R, w, profile) -> None:
        """A run of an earlier chat whose rules were not all read at the break (codex 5): once those words are read,
        its snapshot is made and the values it used are taken from its carried receipt inputs."""
        snaps = w.setdefault("snapshots", {})
        waiting = [(x["session"], x["turn"]) for x in w.get("unread") or []
                   if x.get("reason") in ("pending", "encode_failed")]
        late = [(tuple(p), names) for p, names in w.get("late_names") or []]
        for r in R.get("earlier_runs") or []:  # rebuilt from the carry at each call: values used are set again
            sid, pos = r.get("snap"), r.get("rule_pos")
            if isinstance(r.get("off_rule"), list):
                # the verdict made in an earlier chat is carried and stays (codex r3 4, Opus S1), except on a topic
                # that a turn read late (in this chat) at or before the run changed (r3 design)
                at = tuple(pos) if _ints(pos, 2) else (0, 0)
                r["off_rule"] = [x for x in r["off_rule"] if not any(
                    at >= p and _same_topic([x[0], (w["units"].get(x[2]) or {}).get("topic") or x[0]], names)
                    for p, names in late)]
                R["off_rule"] += [{"key": k, "used": used, "unit": uid, "rule": rule, "receipt": r["id"]}
                                  for k, used, uid, rule in r["off_rule"]]
                continue
            if not sid or not r.get("inputs"):
                continue
            if r.get("used_values") and sid not in snaps:
                continue
            snap = snaps.get(sid)
            if snap is None:
                if not pos or any(p <= tuple(pos) for p in waiting) or _blind(w, pos):
                    continue                    # still not read, or never read: no claim
                snap = dict(self._snapshot(w, tuple(pos), r.get("case"), bool(r.get("case_known")), profile),
                            final=True)
                snaps[sid] = snap
            hi = pos or snap.get("rule_pos")
            if _blind(w, hi) or not _ints(hi, 2):
                continue
            used, off = self._used(snap, w, r["inputs"], r.get("input_units") or {}, r.get("run_kind"), profile,
                                   hi=tuple(hi))
            r["used_values"] = r.get("used_values") or used
            # the run did not use the rule in force at its time: say so, as for this chat's runs (codex r2 5); the
            # verdict is carried on (codex r3 4)
            r["off_rule"] = [[x["key"], x["used"], x["unit"], x["rule"]] for x in off][:OFF_RULE_KEEP]
            R["off_rule"] += [dict(x, receipt=r["id"]) for x in off]

    def _snapshot(self, w, rule_pos, case, known, profile) -> dict:
        at = U.state_at(w, rule_pos)
        group = tuple((w.get("groups") or {}).get(f"{rule_pos[0]}-{rule_pos[1]}") or rule_pos)
        inforce, unchecked = [], []
        for u in at.values():
            if u["status"] != "active" or u["kind"] not in ("setting", "procedure_once"):
                if u["status"] in ("unclear", "recheck") and u["kind"] == "setting" and _pos_of(u) <= rule_pos:
                    unchecked.append(u["id"])
                continue
            p = _pos_of(u)
            if u["lifetime"] == "study" and p <= rule_pos:
                pass
            elif u["lifetime"] == "once" and group <= p <= rule_pos and p[0] == rule_pos[0]:
                pass
            else:
                continue
            if u["applies_to"] != "all":
                if not known:
                    unchecked.append(u["id"])
                    continue
                if not U.governs(u["applies_to"], case):
                    continue
            inforce.append(u)
        # precedence per VALUE NAME (review r1): for each key, only the values of the best-ranked units count
        # (a once unit > a case unit > an "all" unit). A rule for one kind of step beats only rules for the same kind
        # of step here; which of those applies is chosen per run, by the kind its receipt shows (codex 2)
        def ops(u):
            return u.get("operation") or "all"
        cand = [(u, a) for u in inforce for a in u["attachments"]
                if a["kind"] in ("value", "choice", "range", "derived") and not a.get("relative")
                and not a.get("excluded")]
        keep = inforce
        values = []
        for u in keep:
            for a in u["attachments"]:
                if a.get("relative") or a.get("excluded") or a["kind"] == "bound":
                    continue
                if any(b["key"] == a["key"] and _rank(x) < _rank(u) and ops(x) in ("all", ops(u)) for x, b in cand):
                    continue                    # beaten for this key only
                base = {"unit": u["id"], "key": a["key"], "applies_to": u["applies_to"], "operation": ops(u),
                        "rank": _rank(u), "unit_of_measure": a.get("unit")}
                if a["kind"] == "derived":
                    c = (u.get("computed") or [None])[-1]
                    if not c:
                        continue
                    values.append(dict(base, kind="derived", value=c["value"], start=None, end=None,
                                       computed_from={"base_unit": c["base_unit"], "base_value": c["base_value"]}))
                else:
                    values.append(dict(base, kind=a["kind"], value=a.get("value"), start=a.get("start"),
                                       end=a.get("end"), computed_from=None))
            if not _checkable(u):
                unchecked.append(u["id"])
        return {"rule_pos": list(rule_pos), "case": case, "case_known": known, "units": [u["id"] for u in keep],
                "values": values, "unchecked": sorted(set(unchecked)), "final": False}

    def _current(self, units: dict, uid: str, key: str):
        u = units.get(uid)
        seen = set()
        while u and u["status"] == "superseded" and u.get("superseded_by") and u["id"] not in seen:
            seen.add(u["id"])
            u = units.get(u["superseded_by"])
        if not u or u["status"] != "active":
            return None, u
        vals = []
        for a in u["attachments"]:
            if a["key"] == key and not a.get("relative"):
                if a["kind"] == "derived":
                    c = u.get("computed") or []
                    vals.append(c[-1]["value"] if c else None)
                elif a["kind"] == "range":
                    vals.append(f"{a['start']}..{a['end']}")
                else:
                    vals.append(a.get("value"))
        vals = [v for v in vals if v is not None]
        return (vals if vals else None), u

    @staticmethod
    def _change_pos(end: dict | None, key: str, now) -> tuple:
        """Where the value became what it is now: for a derived value, the first of the latest computed entries
        that hold it (review r1: not the unit's creation); otherwise the end unit's own position."""
        if not end:
            return (0, 0)
        if any(a["kind"] == "derived" and a["key"] == key for a in end["attachments"]) and end.get("computed"):
            p = tuple(end["computed"][-1]["pos"])
            for c in reversed(end["computed"]):
                if str(c["value"]) != str(now):
                    break
                p = tuple(c["pos"])
            return p
        return _pos_of(end)

    def _later_changes(self, R, w, E, session, profile=None) -> None:
        """Runs whose receipt shows a value the rules have changed since (stale), and runs under a rule that changed
        when the receipt does not show the value (not checked by code). A re-run is a later receipt of the same
        tool and case that shows the new value."""
        profile = profile or {}
        units = w["units"]
        snaps = w.get("snapshots") or {}
        runs = [r for r in R["receipts"] if r.get("ok")]
        this_chat = {id(r) for r in runs}
        runs += [r for r in R.get("earlier_runs") or [] if r.get("ok") and r.get("snap") and not r.get("rerun")]
        unknown: dict = {}
        for r in runs:
            r.setdefault("args_key", "")
            snap = snaps.get(r.get("snap") or "")
            if not snap:
                continue
            if r.get("case") is None:            # a carried run: its case is the one its snapshot recorded
                r["case"] = snap.get("case")
            if _blind(w, r.get("rule_pos") or snap.get("rule_pos")):
                continue                        # a turn at or before this run was never read: no claim (Opus N1)
            differ, moved = {}, []
            for uk, old in (r.get("used_values") or {}).items():
                uid, _, key = uk.partition("#")
                nows, end = self._current(units, uid, key)
                # the old value keeps the unit it was used in (its receipt's, else its rule's then): a value in
                # another unit than the rule now is no claim (codex r3 3)
                old_u = self._run_unit(r, snap, uid, key, units, profile)
                if not nows or any(compare(ruled(old, old_u), ruled(x, _rule_unit(end, key))) is not False
                                   for x in nows):
                    continue                    # still one of the rule's values, or not comparable: no claim
                differ[uk] = (nows, end)
                then = _then(snap, uid, key)
                if then is not None and any(compare(then, x) is True for x in nows):
                    continue                    # the rule did not change: an off-rule run, not a stale one (codex r2 5)
                if not _after_not_read(w, units, end):
                    continue                    # a turn kimem never read may have changed this rule since (Opus N1)
                if _partly_read(w, units, uid, key, None, [old, then, *nows], profile):
                    continue                    # a turn read only in part may have changed it (codex r3 1)
                moved.append((uk, old, nows, end))
            if moved:
                uk, old, nows, end = moved[0]
                uid, _, key = uk.partition("#")
                now = nows[0]
                rerun = self._rerun(r, differ, R, units, session, profile, current=id(r) in this_chat)
                R["stale"].append({"receipt": r["id"], "decision": uid, "key": f"{key} (from its receipt)",
                                   "old": str(old), "what": r.get("target"), "case": r.get("case"),
                                   "args": r.get("args_key"),
                                   "unit": next((v["unit_of_measure"] for v in snap["values"]
                                                 if v["unit"] == uid and v["key"] == key), None),
                                   "new": str(now), "new_decision": end["id"] if end else None, "rerun": rerun,
                                   "why": "its receipt shows the old value"})
                continue
            changed = None
            for uid in [*snap["units"], *snap["unchecked"]]:
                u = units.get(uid)
                if not u or u["status"] not in ("superseded", "withdrawn"):
                    continue
                if uid in snap["unchecked"] and not snap["case_known"] and u["applies_to"] != "all":
                    unknown.setdefault(uid, []).append(r["id"])   # the receipt does not say the scenario
                    continue
                # receipt-only (owner 2026-11-16): name a run only when ITS receipt shows a value under this rule;
                # a rule with no value, or a scenario match alone, is no evidence that the run used it. A value the
                # receipt shows that is still the value in force is no change for this run (Opus S9)
                used_here = False
                for k, old in (r.get("used_values") or {}).items():
                    k_uid, _, k_key = k.partition("#")
                    if k_uid != uid:
                        continue
                    nows, _end = self._current(units, uid, k_key)
                    if not nows or not any(compare(old, x) is True for x in nows):
                        used_here = True
                if used_here:
                    changed = (u, "made")
                    break
            if changed:
                u, how = changed
                by = u.get("superseded_by")
                at = units[by]["source"] if by and by in units else None
                where = (f"s{at['session']} t{at['turn']}" if at else
                         (f"s{u['withdrawn_at'][0]} t{u['withdrawn_at'][1]}" if u.get("withdrawn_at") else "later"))
                R["changed_rule"].append({"receipt": r["id"], "unit": u["id"], "topic": u["topic"], "by": by,
                                          "what": r.get("script") or r.get("target"), "case": r.get("case"),
                                          "args": r.get("args_key"),
                                          "at": where, "how": how})
        R["scenario_unknown"] = []
        for uid, ids in unknown.items():
            u = units[uid]
            by = u.get("superseded_by")
            at = units[by]["source"] if by and by in units else None
            where = (f"s{at['session']} t{at['turn']}" if at else
                     (f"s{u['withdrawn_at'][0]} t{u['withdrawn_at'][1]}" if u.get("withdrawn_at") else "later"))
            R["scenario_unknown"].append({"unit": uid, "topic": u["topic"], "applies_to": u["applies_to"],
                                          "by": by, "at": where, "runs": ids})

    @staticmethod
    def _run_unit(r, snap, uid, key, units, profile):
        """The unit of measure a run used for unit#key: its receipt's unit for that input, else the rule's unit in
        the run's snapshot."""
        name = input_for(key, (units.get(uid) or {}).get("topic") or key, r.get("inputs") or {}, profile or {})
        got = (r.get("input_units") or {}).get(name) if name else None
        if got:
            return got
        return next((v.get("unit_of_measure") for v in snap.get("values") or []
                     if v.get("unit") == uid and v.get("key") == key), None)

    def _rerun(self, r, differ, R, units, session, profile, current: bool) -> str | None:
        """The re-run of stale run r: a LATER run (after r and after each change) of the same tool, the same KNOWN
        scenario and the same KNOWN kind, with the same input names, where every setting r used that is not its
        value now shows its value now, and every other input is as in r; units must fit as in the off-rule check
        (codex r2 2, 3; Opus N2). The re-run must also meet every rule in force at its own time for its inputs, also
        rules added or changed after r (codex r3 2); an input such a rule covers is checked against that rule, not
        against r. None when there is no such run or r's inputs were cut short in the carry."""
        w = self.state.get("w3") or {"units": units}
        snaps = w.get("snapshots") or {}
        rin, run_u = r.get("inputs") or {}, r.get("input_units") or {}
        if r.get("case") is None or r.get("run_kind") is None or r.get("inputs_cut") or not rin:
            return None
        want, after = {}, (0, 0)
        for uk, (nows, end) in differ.items():
            uid, _, key = uk.partition("#")
            name = input_for(key, (units.get(uid) or {}).get("topic") or key, rin, profile)
            if name is None:
                return None
            want[name] = (nows, _rule_unit(end, key))
            after = max(after, self._change_pos(end, key, nows[0]))
        for x in R["receipts"]:
            if not x.get("ok") or x is r or x.get("target") != r.get("target") or x.get("case") != r["case"] \
                    or x.get("run_kind") != r["run_kind"] or (session, x["turn"]) < after:
                continue
            if current and (x["turn"], x.get("msg") or -1) <= (r["turn"], r.get("msg") or -1):
                continue                        # not after the stale run
            xin, xu = x.get("inputs") or {}, x.get("input_units") or {}
            if set(xin) != set(rin):
                continue
            xs = snaps.get(x.get("snap") or "")
            if not xs or not xs.get("final") or x.get("blind") or not _ints(x.get("rule_pos"), 2):
                continue                        # the rules at its time are not all read: no claim
            covered, blocked, unsure = set(), set(), set()
            _, off = self._used(xs, w, xin, xu, x.get("run_kind"), profile, hi=tuple(x["rule_pos"]), names=covered,
                                blocked=blocked, unsure=unsure)
            if off or blocked or unsure:
                continue                        # it did not use a rule in force then, or that is not known
            if any(_limit_verdict(w, units, u, a, xin, xu, x.get("case"), x.get("run_kind"), profile)
                   in ("bad", "unsure") for u, a in _limits(units)):
                continue                        # it breaks a limit or prohibition in force, or that is not known
                #                                 (codex r4 2)
            ok = True
            for name, v in rin.items():
                if name in want:
                    nows, ru = want[name]
                    ok = any(compare(xin[name], ruled(y, ru)) is True for y in nows) and _unit_ok(ru, xu.get(name))
                elif name in covered:
                    ok = True                   # a rule in force then covers it, and it met that rule
                else:
                    ok = compare(xin[name], v) is True and _unit_ok(run_u.get(name), xu.get(name))
                if not ok:
                    break
            if ok:
                return x["id"]
        return None

    @staticmethod
    def _group_lines(R, limit: int = 12) -> dict:
        """Many runs with the same change (retries of one step) -> one line each change, listing the first runs."""
        R = dict(R)

        def last_per_step(lines):
            """Retries of one step (same script / tool, same arguments, same case, same change): the last one is
            shown, naming the earlier tries."""
            groups: dict = {}
            order = []
            for x in lines:
                k = (x.get("what"), x.get("args"), x.get("case"), x.get("key"), x.get("old"), x.get("unit"),
                     x.get("rerun"))
                if not x.get("what"):
                    k = ("#", x["receipt"])
                if k not in groups:
                    order.append(k)
                groups.setdefault(k, []).append(x)
            out = []
            for k in order:
                xs = groups[k]
                last = dict(xs[-1])
                if len(xs) > 1:
                    last["receipt"] = f"{xs[-1]['receipt']} (last of {len(xs)} tries: " + \
                        ", ".join(y["receipt"] for y in xs[:-1][:6]) + (" ..." if len(xs) > 7 else "") + ")"
                out.append(last)
            return out
        R["stale"] = last_per_step(R.get("stale") or [])
        R["changed_rule"] = last_per_step(R.get("changed_rule") or [])

        def names(ids):
            return ", ".join(ids[:4]) + (f" and {len(ids) - 4} more runs" if len(ids) > 4 else "")
        if len(R["stale"]) > limit:
            groups: dict = {}
            rest = []
            for x in R["stale"]:
                if x.get("rerun"):
                    rest.append(x)
                    continue
                groups.setdefault((x["key"], x["old"], x["new"], x["new_decision"]), []).append(x)
            R["stale"] = [dict(xs[0], receipt=names([x["receipt"] for x in xs])) for xs in groups.values()] + rest
        if len(R["changed_rule"]) > limit:
            groups = {}
            for x in R["changed_rule"]:
                groups.setdefault((x["unit"], x["by"], x["at"], x["how"]), []).append(x)
            R["changed_rule"] = [dict(xs[0], receipt=names([x["receipt"] for x in xs])) for xs in groups.values()]
        return R

    def _conflicts(self, R, w, profile=None, session=None) -> None:
        units = w["units"]
        snaps = w.get("snapshots") or {}
        bounds = _limits(units)
        if not bounds:
            return
        seen = set()
        # what a run used (its receipt) against a limit or a prohibition in force
        for r in R["receipts"]:
            ins = r.get("inputs") or {}
            if not ins or _blind(w, r.get("rule_pos")):
                continue                        # a turn at or before the run was never read: no claim (Opus N1)
            for u, a in bounds:
                # "unsure" (another unit, a turn not read, a value that cannot be compared): no claim
                if _limit_verdict(w, units, u, a, ins, r.get("input_units"), r.get("case"), r.get("run_kind"),
                                  profile) != "bad":
                    continue
                name = input_for(a["key"], u["topic"], ins, profile or {})
                if (r["id"], u["id"]) not in seen:
                    seen.add((r["id"], u["id"]))
                    # a run made before the limit was set is shown as such (Opus S8)
                    before = session is not None and (session, r["turn"]) < _pos_of(u)
                    R["conflicts"].append({"decision": f"{r['id']} (from its receipt"
                                                       + ("; made before this limit was set)" if before else ")"),
                                           "rule": u["id"], "value": ins[name], "unit": a.get("unit"),
                                           "limit": a.get("value") if a["kind"] == "bound" else "prohibited",
                                           "op": a.get("op") or "not"})
        # rule against rule: a value in a run's snapshot against a limit or prohibition in force, only while the
        # value's own rule is still in force (Opus M2: a replaced rule is no conflict)
        for r in R["receipts"]:
            snap = snaps.get(r.get("snap") or "")
            if not snap or _blind(w, snap.get("rule_pos")):
                continue
            for v in snap["values"]:
                if (units.get(v["unit"]) or {}).get("status") != "active" \
                        or not _after_not_read(w, units, units.get(v["unit"])):
                    continue
                for u, a in bounds:
                    if not U.governs(u["applies_to"], snap.get("case")) and u["applies_to"] != "all":
                        continue
                    # rules for different kinds of step never conflict ("every calibration uses KGE" and "never
                    # use KGE for validation"; codex r2 1); values in other units are not compared
                    if not _ops_overlap(u.get("operation"), v.get("operation")) \
                            or not _unit_ok(a.get("unit"), v.get("unit_of_measure")) \
                            or not _after_not_read(w, units, u):
                        continue
                    vals = [v.get("value"), a.get("value")]
                    if _partly_read(w, units, v["unit"], v["key"], None, vals, profile) \
                            or _partly_read(w, units, u["id"], a["key"], None, vals, profile):
                        continue                # a turn read only in part may have changed either rule (codex r3 1)
                    if a["kind"] == "bound" and a["key"] == v["key"]:
                        x, lim = lg._num(v.get("value")), lg._num(a.get("value"))
                        if x is None or lim is None:
                            continue
                        if (a["op"] == "<=" and x > lim) or (a["op"] == ">=" and x < lim):
                            k = (v["unit"], u["id"])
                            if k not in seen:
                                seen.add(k)
                                R["conflicts"].append({"decision": v["unit"], "rule": u["id"], "value": v["value"],
                                                       "unit": a.get("unit"), "limit": a["value"], "op": a["op"]})
                    elif a.get("excluded"):
                        src = units.get(v["unit"])
                        same_formula = a["kind"] == "derived" and src and any(
                            x["kind"] == "derived" and x.get("op") == a.get("op") and x.get("factor") == a.get("factor")
                            and x.get("add") == a.get("add")
                            and (units.get(x.get("base_ref") or "", {}).get("topic")
                                 == units.get(a.get("base_ref") or "", {}).get("topic"))
                            for x in src["attachments"])
                        same_val = a["kind"] != "derived" and a["key"] == v["key"] \
                            and str(a.get("value")) == str(v.get("value"))
                        if same_formula or same_val:
                            k = (v["unit"], u["id"])
                            if k not in seen:
                                seen.add(k)
                                R["conflicts"].append({"decision": v["unit"], "rule": u["id"], "value": v["value"],
                                                       "unit": a.get("unit"), "limit": "prohibited", "op": "not"})

    # ------------------------------------------------------------------ encoding (plan 5)
    def _encode(self, raw, E, R, profile, info, upto_turn: int | None, once_per_turn_key=None) -> bool:
        """Encode, in order, every rule turn up to `upto_turn` not yet encoded or given up. -> changed?"""
        if self.llm is None:
            return False
        session = int(R.get("session_no") or 1)
        w = self._w3(session)
        done = {tuple(p) for p in w.get("encoded") or []} | {tuple(p) for p in w.get("given_up") or []}
        changed = False
        fresh: set = set()                      # turns tried in this call: their late retry waits (r3 design)
        fine = None                             # the last turn of this chat read in full in this call
        worked = False                          # an encode worked in this call (Opus r4 F7)
        # turns of an EARLIER chat whose encode failed are retried from the words carried with them (review r1),
        # in order, before this chat's turns
        for item in [x for x in w.get("unread") or [] if x["reason"] in ("pending", "encode_failed")
                     and x["session"] < session]:
            pos = (item["session"], item["turn"])
            fresh.add(pos)
            prop = item.get("proposal") or {}
            prop_src = {k: prop[k] for k in ("session", "turn", "msg") if k in prop} or None
            prompt = self._prompt(w, item["text"], prop.get("text") or "", prop.get("msg"), pos[0], profile)
            try:                                # a reply that breaks the checks counts as a failed encode (codex 9);
                # so does any error in the coverage check (codex r2 6)
                request, entries = U.parse_reply(self.llm(None, prompt, temperature=0))
                ctx = U.Ctx(words=item["text"], proposal=prop.get("text") or "", store=w["units"], profile=profile,
                            known=sorted({u["topic"] for u in w["units"].values()}))
                checked, log = U.check_reply(entries, ctx)
                res = U.apply(w, checked, pos, request=request, words=item["text"], msg=item.get("msg") or 0,
                              proposal_src=prop_src, records_arm=self.records_arm, ran_since_group=True)
                dropped = any(x["outcome"] == "DROP" for x in log)
                miss = [] if dropped else U.uncovered(item["text"], entries, checked)
            except Exception as ex:  # noqa: BLE001
                item["attempts"] = item.get("attempts", 0) + 1
                if item["attempts"] >= MAX_ATTEMPTS:
                    item["reason"] = "given_up"
                    _mark_not_read(w, pos)
                info.setdefault("encode_error", []).append(f"{pos}: {type(ex).__name__}: {ex}"[:200])
                # this chat's turns wait behind it: list them as pending, as when this chat's encode fails (Opus N3)
                self._pending(w, E, session, done, 0, upto_turn)
                return True
            new = res["state"]
            new["unread"] = [x for x in new.get("unread") or [] if (x["session"], x["turn"]) != pos]
            if dropped:
                self._unread(new, pos, item.get("msg"), item["text"], None, "entries_dropped")
            elif miss:                          # the same coverage check as this chat's turns (codex 5)
                self._unread(new, pos, item.get("msg"), " ".join(miss), None, "not_covered")
            self.state["w3"] = w = new
            changed = True
            worked = worked or not (dropped or miss)
            info.setdefault("encoded", []).append({"pos": list(pos), "carried_retry": True, **res["stats"]})
        for e in [x for x in E if x["type"] == tx.USER]:
            pos = (session, e["turn"])
            if pos in done or (upto_turn is not None and e["turn"] > upto_turn):
                continue
            fresh.add(pos)
            words = e["text"] if e.get("known") else None
            if words is not None and U.is_approval_only(words):
                w.setdefault("encoded", []).append(list(pos))
                done.add(pos)
                continue
            if words is None or CARRY_HEAD in (words or ""):
                self._unread(w, pos, e["i"], "", None, "words_unknown")
                w.setdefault("given_up", []).append(list(pos))
                _mark_not_read(w, pos)
                done.add(pos)
                changed = True
                continue
            prop_text, prop_k = _proposal(raw, e["i"])
            prop_src = {"session": session, "turn": _turn_of_msg(E, prop_k), "msg": prop_k} if prop_k is not None else None
            prompt = self._prompt(w, words, prop_text, prop_k, session, profile)
            group = w.get("group")
            ran = group is not None and group[0] == session and any(
                x["type"] == tx.OPERATOR and group[1] <= x["turn"] < e["turn"] for x in E)
            try:                                # a reply that breaks the checks counts as a failed encode (codex 9)
                reply = self.llm(None, prompt, temperature=0)
                request, entries = U.parse_reply(reply)
                ctx = U.Ctx(words=words, proposal=prop_text, store=w["units"], profile=profile,
                            known=sorted({u["topic"] for u in w["units"].values()}))
                checked, log = U.check_reply(entries, ctx)
                found_values = {f["key"]: f["value"] for f in R.get("found") or [] if f.get("status") == "current"}
                res = U.apply(w, checked, pos, request=request, words=words, msg=e["i"], proposal_src=prop_src,
                              records_arm=self.records_arm, ran_since_group=ran, found_values=found_values)
                miss = [] if any(x["outcome"] == "DROP" for x in log) else U.uncovered(words, entries, checked)
            except Exception as ex:  # noqa: BLE001 — the turn stays pending; its words are shown whole
                key = f"{pos[0]}-{pos[1]}"
                w.setdefault("attempts", {})[key] = w.get("attempts", {}).get(key, 0) + 1
                info.setdefault("encode_error", []).append(f"{key}: {type(ex).__name__}: {ex}"[:200])
                given = w["attempts"][key] >= MAX_ATTEMPTS
                self._unread(w, pos, e["i"], words, (prop_text, prop_src), "given_up" if given else "encode_failed")
                changed = True
                if given:
                    w.setdefault("given_up", []).append(list(pos))
                    _mark_not_read(w, pos)
                    done.add(pos)
                    continue
                self._pending(w, E, session, done, e["turn"], upto_turn)
                return changed
            new = res["state"]
            new.setdefault("encoded", []).append(list(pos))
            new["unread"] = [x for x in new.get("unread") or [] if (x["session"], x["turn"]) != pos]
            dropped = [x for x in log if x["outcome"] == "DROP"]
            if dropped:
                self._unread(new, pos, e["i"], words, (prop_text, prop_src), "entries_dropped")
            else:
                if miss:                        # sentences no rule quotes and the encoder did not mark "no rule"
                    self._unread(new, pos, e["i"], " ".join(miss), None, "not_covered")
                    info.setdefault("not_covered", []).append({"pos": list(pos), "sentences": len(miss)})
                else:
                    fine = pos
            self.state["w3"] = w = new
            done.add(pos)
            changed = True
            info.setdefault("encoded", []).append({"pos": list(pos), **res["stats"], "dropped": len(dropped),
                                                   "checks": log[-40:]})
        try:                                    # never a broken chat turn: the words stay as they were
            if self._late_retry(raw, E, profile, info, session, fresh, fine, worked or fine is not None):
                changed = True
        except Exception as ex:  # noqa: BLE001
            info.setdefault("late_retry", []).append({"error": f"{type(ex).__name__}: {ex}"[:200]})
            changed = True
        return changed

    def _late_retry(self, raw, E, profile, info, session, fresh, fine, worked=True) -> bool:
        """r3 design (owner-approved): a turn given up, or read only in part, is tried ONCE more later: after a later
        turn of this chat was read in full, or in the next chat. When it now reads in full, and it cannot clash
        with the turns read after it (_late_in_order), its rules are used and the block it caused is lifted for
        good; snapshots made at or after it are made again. Otherwise it stays as it was (no claim). Any error
        here leaves the words as they were."""
        w = self._w3(session)
        changed = False
        todo = sorted((x["session"], x["turn"]) for x in w.get("unread") or []
                      if _open_item(x) and x.get("reason") in LATE_REASONS)
        for q in todo:
            # an earlier chat's turn: only when an encode read a turn in full in this call (Opus r4 F7)
            if q in fresh or not ((q[0] < session and worked) or (fine is not None and q < fine)):
                continue
            # the item as it is in the CURRENT state (a late read before it made a new state)
            item = next((x for x in w.get("unread") or [] if (x["session"], x["turn"]) == q and _open_item(x)), None)
            if item is None:
                continue
            item["late_tried"] = True
            changed = True
            text = item["text"]
            prop = item.get("proposal") or {}
            prop_text = prop.get("text") or ""
            prop_src = {k: prop[k] for k in ("session", "turn", "msg") if isinstance(prop.get(k), int)} or None
            msg = item.get("msg") if isinstance(item.get("msg"), int) else None
            if q[0] == session and msg is not None and msg < len(raw):
                pt, pk = _proposal(raw, msg)    # this chat: the proposal the words answered, whole
                if pt:
                    prop_text, prop_src = pt, {"session": session, "turn": _turn_of_msg(E, pk), "msg": pk}
            why = None
            try:
                prompt = self._prompt(w, text, prop_text, (prop_src or {}).get("msg"), q[0], profile)
                request, entries = U.parse_reply(self.llm(None, prompt, temperature=0))
                ctx = U.Ctx(words=text, proposal=prop_text, store=w["units"], profile=profile,
                            known=sorted({u["topic"] for u in w["units"].values()}))
                checked, log = U.check_reply(entries, ctx)
                if any(x["outcome"] == "DROP" for x in log):
                    why = "entries dropped"
                elif U.uncovered(text, entries, checked):
                    why = "sentences no rule holds"
                elif request == "new" and any(
                        x["status"] == "active" and x["lifetime"] == "once" and _pos_of(x) < q
                        and _pos_of(x)[0] == q[0] for x in w["units"].values()):
                    why = "a new request while a one-off rule is in force"   # its expiry is not known (Opus r4 F4)
                else:
                    # read at its own place, inside the current request (no one-off rule expires)
                    g = [q[0], q[1]]
                    res = U.apply(dict(w, group=g), checked, q, request="same", words=text, msg=msg or 0,
                                  proposal_src=prop_src, records_arm=self.records_arm, ran_since_group=False)
                    new = res["state"]
                    if not _late_in_order(w, new, q):
                        why = "it may clash with a later turn"
            except Exception as ex:  # noqa: BLE001
                why = f"{type(ex).__name__}: {ex}"[:200]
            if why:
                info.setdefault("late_retry", []).append({"pos": list(q), "read": False, "why": why})
                continue
            new["group"] = copy.deepcopy(w.get("group"))
            new["groups"] = copy.deepcopy(w.get("groups") or {})
            # snapshots made at or after the turn were made without its rules: they are made again; a carried
            # verdict on a topic it changed is dropped (_earlier_snapshots)
            snaps = new.get("snapshots") or {}
            gone = {k for k, sn in snaps.items() if _ints(sn.get("rule_pos"), 2) and tuple(sn["rule_pos"]) >= q}
            for k in gone:
                del snaps[k]
            new["run_snap"] = {k: v for k, v in (new.get("run_snap") or {}).items() if v not in gone}
            names = [n for uid, u in new["units"].items() if w["units"].get(uid) != u for n in _names_of(u)]
            new.setdefault("late_names", []).append([list(q), names])
            new["unread"] = [x for x in new.get("unread") or [] if (x["session"], x["turn"]) != q]
            if q[0] < session and item.get("reason") in ("given_up", "entries_dropped"):
                # 0.3.1 (r3 R1): an earlier chat's whole message was stored once, in the unread part only; now
                # read, its words go back to the user's words (and so to every later carry), once
                new.setdefault("late_words", []).append([list(q), text])
            if q[0] == session and list(q) not in new.setdefault("encoded", []):
                new["encoded"].append(list(q))
            _refresh_not_read(new)
            self.state["w3"] = w = new
            info.setdefault("late_retry", []).append({"pos": list(q), "read": True, **res["stats"]})
        return changed

    def _pending(self, w, E, session, done, after_turn: int, upto_turn) -> None:
        """This chat's turns after `after_turn` that are not read yet wait for an earlier failed encode: they are
        listed as pending (their words shown whole). A turn that already failed keeps its own item."""
        for x in E:
            if x["type"] != tx.USER or x["turn"] <= after_turn or (session, x["turn"]) in done \
                    or (upto_turn is not None and x["turn"] > upto_turn):
                continue
            lw = x["text"] if x.get("known") else ""
            have = next((y for y in w.get("unread") or [] if (y["session"], y["turn"]) == (session, x["turn"])), None)
            if lw and not U.is_approval_only(lw) and CARRY_HEAD not in lw \
                    and (have or {}).get("reason") != "encode_failed":
                self._unread(w, (session, x["turn"]), x["i"], lw, None, "pending")

    @staticmethod
    def _unread(w, pos, msg, words, prop, reason):
        items = [x for x in w.get("unread") or [] if (x["session"], x["turn"]) != tuple(pos)]
        prev = next((x for x in w.get("unread") or [] if (x["session"], x["turn"]) == tuple(pos)), None)
        p = None
        if prop and prop[1] and words and (len(words) <= 200 or reason in ("pending", "encode_failed")):
            # kept for a short "yes" (display) and for a turn that may be retried later (its context); cut short
            p = dict(prop[1], text=prop[0][:1500])
        items.append({"session": pos[0], "turn": pos[1], "msg": msg, "text": words, "proposal": p, "reason": reason,
                      "attempts": (prev or {}).get("attempts", 0) + (1 if reason in ("encode_failed", "given_up") else 0)})
        w["unread"] = sorted(items, key=lambda x: (x["session"], x["turn"]))

    def _prompt(self, w, words, prop_text, prop_k, session, profile) -> str:
        live = [u for u in w["units"].values() if u["status"] in U.LIVE]
        live.sort(key=lambda u: (u["priority"] != "hard", [-x for x in _pos_of(u)]))
        lines = []
        for u in live[:MAX_UNIT_LINES]:
            flag = f" [{u['status']}: {u.get('reason')}]" if u["status"] != "active" else ""
            lines.append(f"[{u['id']}] ({u['kind']}, {u['priority']}, {u['lifetime']}, {u['applies_to']}, "
                         f"topic: {u['topic']}) {u['content']}{flag}")
        if len(live) > MAX_UNIT_LINES:
            lines.append(f"(+{len(live) - MAX_UNIT_LINES} more rules not shown)")
        known = sorted({u["topic"] for u in w["units"].values()}
                       | {a["key"] for u in w["units"].values() for a in u["attachments"]})
        for v in (profile.get("tracked_vars") or [])[:MAX_KNOWN]:
            if isinstance(v, dict) and v.get("name"):
                al = ", ".join(v.get("aliases") or [])
                known.append(f"{v['name']} ({v.get('label') or ''}{'; ' + al if al else ''}; {v.get('unit') or ''})")
        prop = f"[proposal s{session} m{prop_k}]\n{_clip_proposal(prop_text)}" if prop_text else "(none)"
        return U.ENCODER_PROMPT_V3.format(units="\n".join(lines) or "(none yet)",
                                          known_topics="\n".join(known[:MAX_KNOWN * 2]) or "(none yet)",
                                          proposal=prop, user_words=words,
                                          categories=", ".join(tx.DECISION_CATEGORIES))

    # ------------------------------------------------------------------ turn hooks
    def _encode_safe(self, raw, E, R, profile, info) -> bool:
        """_encode, and an unexpected error on the words side never breaks a turn (Opus r4 F6): it is logged, and
        the turns not encoded stay so (their runs get no final snapshot, so no claim)."""
        try:
            return self._encode(raw, E, R, profile, info, upto_turn=None)
        except Exception as ex:  # noqa: BLE001
            info["encode_guard_error"] = f"{type(ex).__name__}: {ex}"[:200]
            return True

    def end_turn(self, messages: list[dict]) -> dict:
        info: dict = {}
        E, R, profile = self.records(messages)
        if self._encode_safe(messages, E, R, profile, info):
            E, R, profile = self.records(messages)
        self._refresh_note(messages, E, R, profile, info)
        self.state["carry"] = self._carry(E, R, profile, messages)
        info["carry_chars"] = len(self.state["carry"])
        if self.state.get("run_check_error"):
            info["run_check_error"] = self.state.pop("run_check_error")
        return info

    def prepare(self, prior: list[dict], current: list[dict]):
        self.set_model(None)                       # the model saved in the state (if any)
        info_pre: dict = {}
        if prior and self.llm is not None and not any(m.get("role") in ("assistant", "tool") for m in current) \
                and self.state.get("w3_retry_at") != len(prior):
            self.state["w3_retry_at"] = len(prior)
            E, R, profile = self.records(list(prior))
            self._encode_safe(list(prior), E, R, profile, info_pre)
        view, info = super().prepare(prior, current)
        if self.window and self.note:
            info["window"] = self.window
            if self.window_default:                # the 32k default guess: shown in calls.jsonl too
                info["window_default"] = self.window_default
            before = view
            view = self._fit_window(view, info)
            if view is not before:
                self._relog(prior, current, before, view, info)
        if info_pre:
            info["encode_at_prepare"] = info_pre
        if self.state.get("run_check_error"):
            info["run_check_error"] = self.state.pop("run_check_error")
        return view, info

    def _relog(self, prior, current, before, view, info) -> None:
        """0.3.1 (codex r2 #1): after the last-step clip, the call log says what is really sent: est_tokens and kept
        count the messages (the note left out, as in prepare), and each clipped tool output's item row says "clip"
        with the tokens really sent."""
        off = 1 if self.state.get("note") and view and view[0].get("role") == "system" \
            and view[0].get("content") == self.state["note"] else 0
        msgs = view[off:]
        info["kept"], info["est_tokens"] = len(msgs), round(est_tokens(msgs))
        if not info.get("items"):
            return
        idx = self._view_idx([*prior, *current])
        if len(idx) != len(msgs):
            return
        rows = {r[0]: r for r in info["items"]}
        for p, (a, b) in enumerate(zip(before[off:], msgs)):
            if a is not b and idx[p] in rows:
                row = rows[idx[p]]
                row[-3], row[-1] = "clip", round(est_tokens(b))

    def carry_over(self, messages: list[dict] | None = None) -> str:
        if messages:
            E, R, profile = self.records(list(messages))
            if self._encode_safe(list(messages), E, R, profile, {}):
                E, R, profile = self.records(list(messages))
            self.state["carry"] = self._carry(E, R, profile, list(messages))
        return self.state.get("carry", "")

    # ------------------------------------------------------------------ recall (0.3.3, ladder level 2)
    def recall(self, query: str, messages: list[dict]) -> str:
        """Answer the agent's recall tool from this chat's messages and the carried earlier chats. Read only: the
        policy state is the same after the call; any error gives a plain answer, never a broken turn."""
        saved, cut = copy.deepcopy(self.state), self._cut
        try:
            return rd.no_gate_phrase(rc.lookup(query, self._recall_sources(list(messages))))
        except Exception as ex:  # noqa: BLE001 — never a broken chat turn
            return f"recall failed ({type(ex).__name__}); read the file or run record again instead"
        finally:
            self.state, self._cut = saved, cut

    def _recall_sources(self, raw: list[dict]) -> dict:
        E, R, profile = self.records(raw)
        sno = int(R.get("session_no") or 1)
        self._cut = None                           # the reports whole, not as the size check cut them
        here = lambda lb: lb if lb.startswith("session ") else f"session {sno}, {lb}"   # noqa: E731
        words = [(here(lb), w) for lb, w in self._user_words(E)]
        reports = [(here(lb), w) for lb, w in self._reports(raw, E)]
        turn_at, n = {}, 0
        for k, m in enumerate(raw):
            if ev.is_real_user(m):
                n += 1
            turn_at[k] = n
        user_turns = sorted((e["i"], e["turn"]) for e in E if e["type"] == tx.USER)
        def turn_of(k):
            t = [tu for i, tu in user_turns if i <= k]
            return t[-1] if t else turn_at.get(k, 0)
        names = {}
        for m in raw:
            for c in m.get("tool_calls") or []:
                names[c.get("id")] = (c.get("function") or {}).get("name")
        rid_of = {r["msg"]: r["id"] for r in R["receipts"] if r.get("msg") is not None}
        tools = []
        for k, m in enumerate(raw):
            if m.get("role") != "tool":
                continue
            name = names.get(m.get("tool_call_id")) or m.get("name") or "tool"
            if name == "recall":                   # earlier recall answers are not searched again
                continue
            tag = f" ({rid_of[k]})" if k in rid_of else ""
            tools.append((f"session {sno}, turn {turn_of(k)}, {name} output{tag}", ev.text_of(m)))
        receipts = {r["id"]: ev.text_of(raw[r["msg"]]) for r in R["receipts"]
                    if r.get("msg") is not None and r["msg"] < len(raw)}
        ids = {x["id"]: rc.recall(x["id"], raw, R) for x in [*R.get("failures", []), *R.get("trials", [])]}
        reads = {}
        for r in R.get("reads") or []:
            if r.get("msg") is not None and r["msg"] < len(raw) and r.get("target"):
                reads[r["target"]] = ev.text_of(raw[r["msg"]])
        runs = {str(r.get("id")): r for r in R.get("earlier_runs") or [] if r.get("id")}
        units = dict((self.state.get("w3") or {}).get("units") or {})
        return {"session": sno, "words": words, "reports": reports, "runs": runs, "receipts": receipts,
                "tools": tools, "ids": ids, "reads": reads, "units": units}

    # ------------------------------------------------------------------ note (plan 13)
    @staticmethod
    def _facts(R: dict) -> list:
        return [sorted(_sig(u) for u in R.get("units") or []),
                sorted(c["name"] for c in R["open_choices"]),
                sorted(f"{f['id']}:{f['key']}:{f['value']}:{f['status']}" for f in R.get("found") or []
                       if f["status"] in ("current", "disagree")),
                sorted(f"{x['session']}-{x['turn']}-{x['reason']}" for x in R.get("unread") or [])]

    @staticmethod
    def _signature(R: dict) -> list:
        return [R["status"].get("stage"),
                sorted(f"{u['id']}:{u['status']}:{u['applies_to']}" for u in R.get("units") or []
                       if u["status"] in ("superseded", "withdrawn", "unclear", "recheck")),
                len(R["status"].get("approved_turns") or []),
                sorted(f["id"] for f in R["failures"] if not f["open"])]

    def _render(self, R: dict, profile: dict, summary: str = "", **kw) -> str:
        # 0.3.2: one cut ladder on every path (window known or not; the 0.3 level ladder cut user words)
        return self._render_tiers(R, profile, summary, **kw)

    def _render_tiers(self, R, profile, summary, **kw) -> str:
        """The note within the note limit. The carry is cut by _carry (note part, hard cap). The note in a chat, the
        same order in short (0.3.2 S2): the agent's old reports over their own budget (oldest first), then searches
        and file lists, then more old reports. Never cut: the user's words, the newest report, a report whose
        proposal the user accepted, the rules, unread words, status."""
        if kw.get("carry"):
            if self._whole:                        # the carry's words and reports, not clipped by the 0.2 caps
                kw = dict(kw, user_words=self._whole["words"], reports=self._whole["reports"])
            return self._render_level(R, profile, summary, 0, **kw)
        cap = min(NOTE_CAP_V3, self.note_tokens) if self.note_tokens else NOTE_CAP_V3
        reps = list(kw.get("reports") or [])
        cut_ok = self._cuttable_reports(reps, R)
        lines, n_rep = [], 0

        def drop(k):
            gone = set(cut_ok[:k])
            return dict(kw, reports=[x for x in reps if x[0] not in gone])

        def old_size(k):
            gone = set(cut_ok[:k])
            return sum(len(lb) + len(rd.clip_report(t)) + 4 for lb, t in reps if lb in cut_ok and lb not in gone)
        while n_rep < len(cut_ok) and old_size(n_rep) > REPORTS_NOTE_CHARS:      # their own budget
            n_rep += 1
        note = self._render_level(R, profile, summary, 0, **drop(n_rep))
        if est_tokens(note) > cap and (R.get("searches") or R.get("files") or R.get("reads")):
            R = dict(R, searches=[], files=[], reads=[])
            lines.append("(searches and file lists cut to fit the size limit; search or list again if needed)")
            note = self._render_level(R, profile, summary, 0, **drop(n_rep))
        if est_tokens(note) > cap and n_rep < len(cut_ok):
            k, note = _least(len(cut_ok) - n_rep, lambda j: self._render_level(R, profile, summary, 0,
                                                                              **drop(n_rep + j)),
                             lambda x: est_tokens(x) <= cap)
            n_rep += k
        if n_rep:
            lines.append(f"({n_rep} older reports of yours cut to fit the size limit; the chat history still has "
                         "them)")
        if est_tokens(note) > cap:
            R["over_budget"] = True
            lines.append(OVER_LIMIT_LINE[2:])
        if not lines:
            return note
        return rd.no_gate_phrase(note + "\n### Cut to fit the size limit\n" + "\n".join(f"- {x}" for x in lines))

    def _cuttable_reports(self, reps, R) -> list[str]:
        """Labels of the agent's reports that a size step may cut or summarise, oldest first: never the newest, never
        one whose proposal the user accepted (0.3.2, plan 7.2)."""
        acc = accepted_positions(self.state.get("w3") or {})
        sno = int(R.get("session_no") or (self.state.get("w3") or {}).get("session") or 1)
        return [lb for lb, _ in reps[:-1] if _label_pos(lb, sno) not in acc]

    def _accepted_label(self, label: str, R) -> bool:
        sno = int(R.get("session_no") or (self.state.get("w3") or {}).get("session") or 1)
        return _label_pos(label, sno) in accepted_positions(self.state.get("w3") or {})

    def _tail_sections(self, R, summary, user_words, reports, replaced) -> list[str]:
        """The last note sections of rd.render, without the 0.2 caps (each user message clipped to 1500 chars, all
        of them to 16 000; reports chosen by their facts). The cut ladders decide what goes instead. A report whose
        proposal the user accepted is shown whole, labelled as history (0.3.2, plan 7.2)."""
        out = []
        hidden = max(0, len(R.get("earlier_runs") or []) - rd.MAX_RECEIPTS) \
            + max(0, len(R.get("receipts") or []) - rd.MAX_RECEIPTS)
        if hidden:                                 # plan 7.8: the note lists the newest runs only
            out.append(f"### Older runs not listed here: {hidden} (their run folders are on disk; read them if needed)")
        if user_words:
            out.append("### The user's own words (earlier messages, word for word)")
            out += [f"- {label}: {rd.no_gate_phrase(words.strip())}" for label, words in user_words]
        if reports:
            out.append("### Your own reports to the user (earlier turns, word for word: what you found in the data and "
                       "chose; the user's words and the decisions above win over them, and older reports may hold values "
                       "the user has changed since)")
            gone = rd.replaced_lines(R, [*(replaced or []), *rd.replaced_items(R)])
            if gone:
                out.append("Values in these reports that the user has replaced or ruled out since (do NOT use them for "
                           "that quantity): " + "; ".join(list(dict.fromkeys(gone))[-12:]))
            for lb, w in reports:
                if self._accepted_label(lb, R):
                    out.append(f"- {lb} (history: your proposal that the user accepted, kept whole): {w.strip()}")
                else:
                    out.append(f"- {lb}: {w if lb.startswith(('session ', 'earlier session')) else rd.clip_report(w)}")
        if summary.strip():
            out.append("### Earlier reasoning (summary; numbers checked against the records)")
            out.append(summary.strip())
        return out

    def _render_level(self, R, profile, summary, level, *, stale=True, carry=False, user_words=None, reports=None,
                      replaced=None, used_facts=None) -> str:
        R = self._group_lines(R)                  # display only: the records keep one line per run
        RT = R
        if self.words_only:
            RT = dict(R, receipts=[], failures=[], trials=[], files=[], reads=[], searches=[], found=[],
                      earlier_runs=[], stale=[], conflicts=[], checks=[], open_choices=[])
            reports = None
        # 0.3.2: the 0.3 level ladder is gone (it dropped user words at level 6); `level` is always 0 here and the
        # cut ladders (_render_tiers, _fit) decide what goes
        uw = list(user_words or [])
        # 0.3.2: words and reports whole on every path; the cut ladders decide instead
        base = rd.render(RT, profile, "", stale=stale and not self.words_only, carry=carry, user_words=None,
                         reports=None, replaced=replaced, used_facts=used_facts)
        base = rd.no_gate_phrase("\n".join([base, *self._tail_sections(RT, summary, uw, reports, replaced)]))
        lines = base.split("\n")
        cut = next((k + 1 for k, x in enumerate(lines) if x.startswith("Model: ")), 2)
        head, rest = lines[:cut], lines[cut:]
        return rd.no_gate_phrase("\n".join([*head, *self._unit_sections(R, carry, level), *rest]))

    def _unit_sections(self, R, carry, level) -> list[str]:
        units = {u["id"]: u for u in R.get("units") or []}
        live = [u for u in units.values() if u["status"] in U.LIVE]
        live.sort(key=_pos_of)

        def where(u):
            return f"s{u['source']['session']} t{u['source']['turn']}"

        def cat(u):
            return f"[{u['category']}] " if u.get("category") else ""

        def derived_suffix(u):
            a = next((x for x in u["attachments"] if x["kind"] == "derived"), None)
            c = u.get("computed") or []
            if not a or not c:
                return ""
            last = c[-1]
            how = f"{a['factor']} x {last['base_value']}" if a["op"] == "*" else f"{last['base_value']} + {a['add']}"
            s = f" = {last['value']}{(' ' + a['unit']) if a.get('unit') else ''} (code: {how})"
            olds = [x for x in c[:-1] if x["value"] != last["value"]]
            if olds:
                s += f"; was {olds[-1]['value']} with base {olds[-1]['base_value']}"
                if olds[-1]["value"] in U.fold(u["content"]):
                    s += f" (the {olds[-1]['value']} in the sentence is from the old base)"
            return s

        def line(u):
            nc = "" if _checkable(u) else " (words checked; no value to compare)"
            return f"- {u['id']} {cat(u)}{u['content']}{derived_suffix(u)} (user, {where(u)}){nc}"

        out = []
        group = (R.get("_group") or None)
        force = [u for u in live if u["status"] == "active" and u["kind"] == "setting" and u["priority"] == "hard"
                 and u["lifetime"] == "study"]
        if force:
            out.append("### Decisions in force")
            out += [line(u) for u in force]
        shown, cut = trim_unread(R.get("unread") or [], 10 ** 9)      # 0.3.2: whole on every path
        if shown:
            out.append("### User words not yet read into rules (these override rules from EARLIER turns that "
                       "disagree; rules from LATER turns override them)")
            if cut:
                out.append(f"- ({cut} older items not shown; they are in kimem-state)")
            for x in shown:
                why = " (no rule holds these words; read them as the user's)" if x.get("reason") == "not_covered" else ""
                out.append(f"- s{x['session']} t{x['turn']}{why}: \"{x['text']}\"")
                if x.get("proposal"):
                    out.append(f"  in answer to: \"{x['proposal']['text'][:1500]}\"")
        pro = [u for u in live if u["status"] == "active" and u["kind"] == "prohibition"]
        if pro:
            out.append("### Prohibitions (binding)")
            out += [line(u) for u in pro]
        unc = [u for u in live if u["status"] == "unclear"]
        if unc:
            out.append("### Unclear rules (do not use until the user's words settle them)")
            for u in unc:
                out.append(f"- {u['id']} {u['content']} (user, {where(u)}): {u.get('reason')}")
                out += [f"  words: \"{s['text']}\"" for s in u["spans"][:3]]
        rec = [u for u in live if u["status"] == "recheck"]
        if rec and not self.records_arm:
            out.append("### Needs recheck (an input changed)")
            out += [f"- {u['id']} {u['content']} (user, {where(u)}): {u.get('reason')}" for u in rec]
        soft = [u for u in live if u["status"] == "active" and u["kind"] == "setting" and u["priority"] == "soft"
                and u["lifetime"] == "study"]
        if soft:
            out.append("### Preferences (soft)")
            out += [line(u) for u in soft] if level < 6 else [f"- {len(soft)} preferences (in kimem-state)"]
        w = self.state.get("w3") or {}
        g = tuple(w.get("group") or ())
        once = [u for u in live if u["status"] == "active" and u["lifetime"] == "once"
                and g and _pos_of(u) >= g and _pos_of(u)[0] == g[0]]
        # 0.3.2: not in the carry. A "still open at the break" section was tried (plan 7.5) and dropped after the
        # held-out judging: kimem cannot tell a finished one-off step from an open one, so it listed done steps as
        # open (21 of 23 wrong-active items). The request stays in the user's words, word for word.
        if once and not carry:
            out.append("### One-off steps for the current request")
            out += [line(u) for u in once]
        na = [u for u in live if u["status"] == "active" and u["kind"] == "not_adopted"]
        if na:
            out.append("### Not adopted (options the user considered, NOT chosen; not prohibitions)")
            out += [line(u) for u in na] if level < 5 else [f"- {len(na)} options not adopted (in kimem-state)"]
        ch = [u for u in units.values() if u["status"] in ("superseded", "withdrawn")]
        ch.sort(key=lambda u: tuple(units[u["superseded_by"]]["source"]["pos"]) if u.get("superseded_by") in units
                else tuple(u.get("withdrawn_at") or u["source"]["pos"]))
        if ch:
            out.append("### Changed by the user")
            for u in ch[-(8 if level >= 4 else 24):]:
                if u["status"] == "superseded" and u.get("superseded_by") in units:
                    n = units[u["superseded_by"]]
                    out.append(f"- {where(n)}: {n['id']} replaces {u['id']}: \"{u['content']}\"")
                elif u["status"] == "withdrawn":
                    at = u.get("withdrawn_at") or ["?", "?"]
                    out.append(f"- s{at[0]} t{at[1]}: {u['id']} dropped by the user: \"{u['content']}\"")
        nr = R.get("not_read")
        if nr and not self.words_only:          # one line, so a missing check is not read as "all runs fine" (Opus S3)
            out.append(f"### Run checks are off since s{nr[0][0]} t{nr[0][1]}: those words could not be read.")
        if R.get("off_rule") and not self.words_only:
            out.append("### Runs that did not use the rule in force (from their receipts)")
            for x in R["off_rule"][-24:]:
                out.append(f"- {x['receipt']} used {x['key']} = {x['used']} while {x['unit']} said {x['rule']}")
        if R.get("changed_rule") and not self.records_arm and not self.words_only:
            out.append("### Runs made under a rule that changed later (not checked by code)")
            for c in R["changed_rule"]:
                by = f"replaced by {c['by']} at {c['at']}" if c.get("by") else f"dropped at {c['at']}"
                out.append(f"- {c['receipt']} was made under {c['unit']} ({c['topic']}), {by} (not checked by code)")
        if self.scenario_warning and R.get("scenario_unknown") and not self.records_arm and not self.words_only:
            out.append("### Runs whose receipt does not say their scenario")
            for x in R["scenario_unknown"]:
                by = f"replaced by {x['by']} at {x['at']}" if x.get("by") else f"dropped at {x['at']}"
                ids = ", ".join(x["runs"][:6]) + (f" and {len(x['runs']) - 6} more" if len(x["runs"]) > 6 else "")
                out.append(f"- {len(x['runs'])} runs ({ids}) do not say their scenario, so it is not known whether "
                           f"{x['unit']} ({x['topic']}, {x['applies_to']} only), {by}, applied to them")
        return out

    # ------------------------------------------------------------------ carry (plan 12)
    def _carry(self, E, R, profile, raw=None) -> str:
        """The carry: a note under a HARD size limit + the kimem-state line (0.3.2, docs/PLAN_v0.3.2_COMPACTION_v2.md).
        The limit counts the note part only (the model never sees the state, see _view). The state is built once,
        uncut: a display cut never deletes a machine record. Note cut order: the agent's old reports over their own
        budget, then searches, file lists, older run lines, then more old reports (an LLM summary, else oldest
        first). Never cut: the user's words, the newest report, reports the user accepted, the rules, not adopted,
        changes, one-off steps, open failures, unread words, status. Each cut leaves one pointer line."""
        self.set_model(None)
        cap = self.carry_cap()
        c = {"searches": False, "files": False, "run_ids": [], "summary": None, "drop_summary": False, "reports": [],
             "over": False}
        full = self._carry_cut(E, R, profile, raw, c)
        note, js = split_carry(full)
        self._fit(E, R, profile, raw, c, cap, full)
        if c != {"searches": False, "files": False, "run_ids": [], "summary": None, "drop_summary": False,
                 "reports": [], "over": False}:
            note = split_carry(self._carry_cut(E, R, profile, raw, c))[0]
        self.state["carry_size"] = {"chars": len(note), "cap": cap, "over_cap": len(note) > cap,
                                    "state_chars": len(js)}
        return f"{note}{STATE_TAG}{js}"

    def _fit(self, E, R, profile, raw, c, cap, text) -> None:
        """Sets the cuts in `c` (the note is redrawn with them by _carry)."""
        def again():
            return self._carry_cut(E, R, profile, raw, c)

        def fits(x):
            return len(split_carry(x)[0]) <= cap

        reps = self._reports(raw or [], E)
        cut_ok = self._cuttable_reports(reps, R)

        def old_size():                            # the old reports left in the note (each clipped as shown)
            gone = set(c["reports"]) | (set(c["summary"][0]) if c["summary"] else set())
            n = sum(len(lb) + len(rd.clip_report(t)) + 4 for lb, t in reps if lb in cut_ok and lb not in gone)
            return n + (len(c["summary"][1]) if c["summary"] and not c["drop_summary"] else 0)

        def cut_reports(done):                     # summary, then the summary itself, then oldest first
            nonlocal text
            if done(text) or not cut_ok:
                return
            if c["summary"] is None:
                short = self._report_summary([x for x in reps if x[0] in cut_ok], R, raw)
                if short:
                    c["summary"] = (list(cut_ok), short)
                    text = again()
            if c["summary"]:
                if not done(text) and not c["drop_summary"]:
                    c["drop_summary"] = True
                    text = again()
                return
            free = [lb for lb in cut_ok if lb not in set(c["reports"])]
            if not free or done(text):
                return
            base = list(c["reports"])

            def make(k):
                c["reports"] = base + free[:k]
                return again()
            k, text = _least(len(free), make, done)
            c["reports"] = base + free[:k]
        # the old reports' own budget, then the size limit
        cut_reports(lambda x: old_size() <= REPORTS_NOTE_CHARS)
        if not fits(text) and R.get("searches"):
            c["searches"] = True
            text = again()
        if not fits(text) and (R.get("files") or R.get("reads")):
            c["files"] = True
            text = again()
        runs = self._cuttable_runs(R)
        if not fits(text) and runs:
            def make_runs(k):
                c["run_ids"] = runs[:k]
                return again()
            k, text = _least(len(runs), make_runs, fits)
            c["run_ids"] = runs[:k]
        cut_reports(fits)
        if not fits(text):                         # the never-cut part alone is over: keep it whole, say so
            c["over"] = True

    def _carry_cut(self, E, R, profile, raw, c) -> str:
        """The carry with the cuts in `c` applied to the NOTE only. The state line of this text follows the cut
        records, so _carry takes the state from the uncut run."""
        RR = R
        if c["searches"]:
            RR = dict(RR, searches=[])
        if c["files"]:
            RR = dict(RR, files=[], reads=[])
        if c["run_ids"]:
            gone = set(c["run_ids"])
            RR = dict(RR, earlier_runs=[r for r in R.get("earlier_runs") or [] if ("e", r.get("id")) not in gone],
                      receipts=[r for r in R["receipts"] if ("r", r["id"]) not in gone])
        self._cut = c
        try:
            text = self._carry_once(E, RR, profile, raw)
        finally:
            self._cut = None
        note, js = split_carry(text)
        lines = []
        if c["searches"]:
            lines.append(f"- ({len(R.get('searches') or [])} searches and inspections cut; search again if needed)")
        if c["files"]:
            lines.append(f"- ({len(R.get('files') or []) + len(R.get('reads') or [])} file names (written or read) "
                         "cut; the files are on disk, list or read them again if needed)")
        if c["run_ids"]:
            lines.append(f"- ({len(c['run_ids'])} older run lines cut; kimem keeps their records; read the run folder "
                         "if needed)")
        if c["summary"] and not c["drop_summary"]:
            lines.append(f"- ({len(c['summary'][0])} older reports of yours shortened to one summary; numbers not in "
                         "the run records were removed)")
        n_rep = len(c["reports"]) + (len(c["summary"][0]) if c["summary"] and c["drop_summary"] else 0)
        if n_rep:
            lines.append(f"- ({n_rep} older reports of yours cut to fit the size limit; their details are not kept "
                         "in this note)")
        if c["over"]:
            lines.append(OVER_LIMIT_LINE)
        if lines:
            note = note.rstrip("\n") + "\n### Cut to fit the size limit\n" + "\n".join(lines) + "\n"
        return rd.no_gate_phrase(note) + STATE_TAG + js

    @staticmethod
    def _cuttable_runs(R) -> list[tuple[str, str]]:
        """Run lines that may be cut, oldest first: earlier sessions' runs, then this chat's. Never the newest run
        (of both lists), a failed run, a stale one (now or as carried), one an open failure points at, or one a
        warning names (off the rule in force, made under a changed rule, scenario not known)."""
        keep = {x.get("receipt") for x in R.get("stale") or []}
        keep |= {a.get("receipt") for f in lg.open_failures(R) for a in f["attempts"]}
        keep |= {x.get("receipt") for x in R.get("off_rule") or []}
        keep |= {x.get("receipt") for x in R.get("changed_rule") or []}
        keep |= {r for x in R.get("scenario_unknown") or [] for r in x.get("runs") or []}
        earlier, recs = R.get("earlier_runs") or [], R["receipts"]
        newest = ("r", recs[-1]["id"]) if recs else ("e", earlier[-1].get("id")) if earlier else None
        out = [("e", r.get("id")) for r in earlier
               if r.get("ok") is True and not r.get("stale") and not r.get("error") and not r.get("off_rule")
               and r.get("id") not in keep]
        out += [("r", r["id"]) for r in recs if r.get("ok") is True and r["id"] not in keep]
        return [x for x in out if x != newest]

    def _report_summary(self, reps, R, raw) -> str:
        """The existing summary path for the agent's old reports (numbers not in the records removed); "" when there
        is no LLM or it fails. Kept in the state, so the same reports are summed up once."""
        text = "\n\n".join(f"{lb}: {t}" for lb, t in reps)
        key = hashlib.sha1(text.encode("utf-8")).hexdigest()
        saved = self.state.get("report_summary") or {}
        if saved.get("sha1") == key:
            return saved.get("summary") or ""
        if not (self.summary and self.llm is not None):
            return ""
        try:
            reply = self.llm(SUMMARY_SYSTEM, f"Agent text to condense:\n{text[-40000:]}", allow_empty=True,
                             temperature=0)
            short, _ = vf.clean_summary(reply or "", vf.known_numbers(R, raw or []))
        except Exception:  # noqa: BLE001 — no summary: the reports are cut oldest first instead
            short = ""
        short = short.strip()
        self.state["report_summary"] = {"sha1": key, "summary": short}
        return short

    def _user_words(self, E, before=None):
        """All the user's messages, whole (0.3.2 S1: no size step ever cuts them). A whole message stored in the
        unread part is shown there only, once (0.3.1, Opus r2 N1); the unread part is never trimmed either."""
        out = self._with_late_words(super()._user_words(E, before))
        once = self._shown_unread()
        if once:
            sno = int((self.state.get("w3") or {}).get("session") or 1)
            out = [x for x in out if once.get(_label_pos(x[0], sno)) != _norm_words(x[1])]
        return out

    def _with_late_words(self, out: list) -> list:
        """0.3.1 (r3 R1): an earlier chat's given-up / entries-dropped message that a late retry read in this chat is
        put back in the user's words at its own place (turn order), unless that message is already there."""
        w = self.state.get("w3") or {}
        sno = int(w.get("session") or 1)
        out = list(out)
        for pos, text in w.get("late_words") or []:
            pos = tuple(pos)
            if any(_label_pos(lb, sno) == pos and _norm_words(t) == _norm_words(text) for lb, t in out):
                continue
            k = next((i for i, (lb, _) in enumerate(out) if (_label_pos(lb, sno) or (0, 0)) > pos), len(out))
            out.insert(k, (f"session {pos[0]}, turn {pos[1]}", text))
        return out

    def _shown_unread(self) -> dict:
        """(session, turn) -> words of given-up / part-read unread items (note section and carry JSON "unread"). The
        user's-words section and the carry's "words" leave a message out ONLY when its unread text is the whole
        message (same text); a not_covered item holds only the missed sentences, so that message stays in the words."""
        w = self.state.get("w3") or {}
        return {(x.get("session"), x.get("turn")): _norm_words(x["text"]) for x in w.get("unread") or []
                if x.get("reason") in ONCE_REASONS and isinstance(x.get("text"), str) and x["text"].strip()}

    def _reports(self, raw, E, before=None):
        out = super()._reports(raw, E, before)
        c = self._cut
        if c and (c["summary"] or c["reports"]):
            gone = set(c["reports"])
            summed = set(c["summary"][0]) if c["summary"] else set()
            res, placed = [], False
            for lb, t in out:
                if lb in summed:                   # the summary sits where the first summed-up report was
                    if not placed and not c["drop_summary"]:
                        res.append(("earlier reports (summary)", c["summary"][1]))
                    placed = True
                elif lb not in gone:
                    res.append((lb, t))
            out = res
        return out

    def _carry_once(self, E, R, profile, raw=None) -> str:
        whole = True                               # 0.3.2: no 0.2 caps on words / reports / unread on any path
        if whole:
            sno = int(R.get("session_no") or 1)
            self._whole = {
                "words": [(lb if lb.startswith(("earlier", "session ")) else f"session {sno}, {lb}",
                           rd.no_gate_phrase(w.strip())) for lb, w in self._user_words(E)],
                "reports": [(lb if lb.startswith("session ") else f"session {sno}, {lb}",
                             rd.no_gate_phrase(w.strip() if self._accepted_label(lb, R) else rd.clip_report(w)))
                            for lb, w in self._reports(raw or [], E)]}
        try:
            text = super()._carry(E, R, profile, raw)
            words = self._whole
        finally:
            self._whole = None
        note, js = split_carry(text)               # review r1: a quoted "kimem-state: " must not split it
        try:
            st = json.loads(js)
        except json.JSONDecodeError:
            st = {}
        if whole:
            st["words"] = [list(x) for x in words["words"]]
            st["reports"] = [list(x) for x in words["reports"]]
        w = self.state.get("w3") or U.new_state()
        st["version"] = 3
        st["decisions"] = []
        st.update(carry_units(w, R, self.words_only, whole=whole))
        if self.words_only:
            st.update(runs=[], reports=[], found=[], replaced=[])
        else:
            snap_of = {r["id"]: r.get("snap") for r in R["receipts"]}
            sno = int(R.get("session_no") or 1)
            for run in st.get("runs") or []:
                rid = str(run.get("id") or "")
                if rid.startswith(f"s{sno}-"):
                    local = rid.split("-", 1)[1]
                    run["snap"] = snap_of.get(local)
                    mine = next((r for r in R["receipts"] if r["id"] == local), {})
                    # what the receipt showed, for re-run checks and late snapshots in a later chat (codex 3, 5);
                    # values used are kept only against a final snapshot; a run at or after a turn kimem never read
                    # keeps none (no claim, Opus N1); inputs are capped in size (Opus N6)
                    blind = bool(mine.get("blind"))
                    final = mine.get("snap_final") and not blind
                    run["used_values"] = {k: v for k, v in (mine.get("used_values") or {}).items()
                                          if len(v) <= INPUT_VALUE_CHARS} if final else {}
                    # the off-rule verdict is carried, so it survives the next breaks (codex r3 4, Opus S1)
                    run["off_rule"] = [[x["key"], str(x["used"])[:INPUT_VALUE_CHARS], x["unit"],
                                        str(x["rule"])[:INPUT_VALUE_CHARS]]
                                       for x in R.get("off_rule") or [] if x.get("receipt") == local][:OFF_RULE_KEEP] \
                        if final else None
                    run["case"] = mine.get("case")
                    ins, cut = carry_inputs({} if blind else mine.get("inputs") or {}, w.get("units") or {}, profile,
                                            mine.get("input_units"))
                    run["inputs"] = ins
                    run["input_units"] = {k: v for k, v in (mine.get("input_units") or {}).items()
                                          if k in ins and isinstance(v, str) and len(v) <= INPUT_VALUE_CHARS}
                    if cut:
                        run["inputs_cut"] = True
                    run["run_kind"] = mine.get("run_kind")
                    run["rule_pos"] = mine.get("rule_pos")
                    run["case_known"] = bool(mine.get("case_known"))
            cap_run_inputs(st.get("runs") or [], w.get("units") or {}, profile)   # all runs together (Opus S2)
            found = {x["receipt"]: x["rerun"] for x in R.get("stale") or [] if x.get("rerun")}
            for run in st.get("runs") or []:     # a re-run found for an EARLIER session's run is kept (review r1 M1)
                rid = str(run.get("id") or "")
                if rid in found and not run.get("rerun"):
                    run["rerun"], run["stale"] = f"s{sno}-{found[rid]}", None
            refs = {run.get("snap") for run in st.get("runs") or [] if run.get("snap")}
            carried = {u["id"] for u in st.get("units") or []}
            st["snapshots"] = {k: pack_snapshot(v, carried) for k, v in (w.get("snapshots") or {}).items()
                               if k in refs}
        return rd.no_gate_phrase(f"{note}{STATE_TAG}" + json.dumps(st, ensure_ascii=False))


_STATE_LINE = re.compile(rf"^{re.escape(STATE_TAG)}(\{{.*\}})[ \t\r]*(?:\n|$)", re.M)      # \r: CRLF text


def _state_span(content) -> tuple[int, int] | None:
    """(start, end) of the carried state line that strip_carried reads (policy.pick_state: the last one that parses
    to a records object), in a carried user message; None when there is none."""
    if not isinstance(content, str) or CARRY_HEAD not in content:
        return None
    m, _ = pick_state(list(_STATE_LINE.finditer(content)))
    return (m.start(), m.end()) if m else None


def hide_state(m: dict) -> dict:
    """0.3.2 S3: the outgoing copy of a message without the carried kimem-state line (the same message when there is
    none). Only the line goes: the note before it and the user's words after it stay."""
    sp = _state_span(m.get("content")) if m.get("role") == "user" else None
    if sp is None:
        return m
    c = m["content"]
    return dict(m, content=c[:sp[0]] + c[sp[1]:])


def split_carry(text: str) -> tuple[str, str]:
    """A carry -> (note part, state JSON). The state is the last line (JSON has no raw new lines), so a user's words
    quoting "kimem-state: " inside the note do not split it."""
    i = text.rfind("\n" + STATE_TAG)
    if i < 0:
        return (text, "") if not text.startswith(STATE_TAG) else ("", text[len(STATE_TAG):])
    return text[:i + 1], text[i + 1 + len(STATE_TAG):]


def accepted_positions(w: dict) -> set:
    """0.3.2 (plan 7.2): (session, turn) of the agent's reports whose proposal a user message accepted (a unit's
    proposal source), this chat and carried. Such a report is never cut, summarised or clipped."""
    out = {tuple(p) for p in w.get("accepted") or [] if _ints(p, 2)}
    for u in (w.get("units") or {}).values():
        p = u.get("proposal")
        if isinstance(p, dict) and _ints([p.get("session"), p.get("turn")], 2):
            out.add((p["session"], p["turn"]))
    return out


def _turn_of_msg(E, k):
    if k is None:
        return None
    t = None
    for e in E:
        if e["type"] == tx.USER and e["i"] <= k:
            t = e["turn"]
    return t


# ============================================================================ carry / load (plan 12)

def carry_units(w: dict, R: dict, words_only: bool, whole: bool = False) -> dict:
    units = w.get("units") or {}
    live = [u for u in units.values() if u["status"] in U.LIVE and u["lifetime"] == "study"]
    hist = [u for u in units.values() if u["status"] in ("superseded", "withdrawn")]
    hist.sort(key=_pos_of)
    hist = hist[-40:]
    keep_ids = {u["id"] for u in live} | {u["id"] for u in hist}
    for u in live:
        keep_ids |= set(u.get("derived_from") or []) | set(u.get("coupled_with") or [])
        keep_ids |= {a["base_ref"] for a in u["attachments"] if a.get("base_ref")}
    for sid, snap in (w.get("snapshots") or {}).items():
        keep_ids |= set(snap.get("units") or [])
    out = []
    for uid in sorted(keep_ids):
        u = units.get(uid)
        if not u or u["status"] == "expired" or u["lifetime"] == "once":
            continue
        c = copy.deepcopy(u)
        c.pop("base", None)
        if c["status"] not in ("unclear", "recheck"):
            idx = {k for a in c["attachments"] for k in a.get("span_idx") or []}
            keep = []
            raws = [r for a in c["attachments"] for r in U._att_raws(a)]
            for k, s in enumerate(c["spans"]):
                if k in idx or s["src"] == "proposal":
                    keep.append(dict(s, text=_around(s["text"], raws)))
            c["spans"] = keep or [dict(c["spans"][0], text=_around(c["spans"][0]["text"], raws))]
        for f in ("reason", "clash", "superseded_by", "withdrawn_at", "proposal", "category"):
            if c.get(f) in (None, [], ""):
                c.pop(f, None)
        for f in ("supersedes", "derived_from", "coupled_with", "computed", "seen"):
            if not c.get(f):
                c.pop(f, None)
        c.pop("initial_status", None)
        c.pop("links0", None)
        c["source"] = {k: v for k, v in c["source"].items() if k != "pos"}
        for a in c["attachments"]:
            for f in [k for k, v in a.items() if v in (None, False, "")]:
                a.pop(f)
        out.append(c)
    # no change log: a later session only looks at positions after the break, where a carried unit starts as it
    # ended (load_units puts that in its "base")
    unread, lost = carry_unread(w.get("unread") or [], whole)
    # "not_read": every turn never read; "not_read_lost": those whose words are no longer kept, so they can never be
    # read later; the others are carried as items and may still be read once more (r3 design)
    nr = {"not_read": w["not_read"]} if w.get("not_read") else {}
    gone = {"not_read": w["not_read_lost"]} if w.get("not_read_lost") else {}
    for p in lost:
        _mark_not_read(nr, p)
        _mark_not_read(gone, p)
    for x in unread:
        if x.get("reason") in NOT_READ_REASONS:
            _mark_not_read(nr, (x["session"], x["turn"]))
    return {"units": out, "next_id": w.get("next_id", 0), "unread": unread, "session": w.get("session"), **nr,
            "not_read_lost": gone.get("not_read"),
            "accepted": [list(p) for p in sorted(accepted_positions(w))]}      # 0.3.2: reports never cut


UNREAD_KEEP_CHARS = 6000        # unread words shown / carried, newest first (Opus S5)
RETRY_KEEP_CHARS = 24000        # turns to retry carried whole, newest first (codex r2 4)
RETRY_REASONS = ("pending", "encode_failed")
UNREAD_LINE_CHARS = 40          # what one shown item costs besides its words: "- s1 t2 (...): "..."" (codex r2 4)


def unread_cost(x: dict) -> int:
    """Characters one unread item takes in the note: its words, the proposal it answers, and the line heads."""
    n = len(x.get("text") or "") + UNREAD_LINE_CHARS
    p = x.get("proposal")
    if isinstance(p, dict):
        n += min(len(p.get("text") or ""), 1500) + UNREAD_LINE_CHARS    # the note shows at most 1500
    return n


def trim_unread(items: list[dict], budget: int = UNREAD_KEEP_CHARS) -> tuple[list[dict], int]:
    """-> (items to show, number left out). Empty texts are left out; the newest items are kept, oldest dropped
    first, counting each item's words, its proposal and its line heads; the newest item alone is cut to the budget
    (its proposal dropped when it does not fit)."""
    items = [x for x in items if (x.get("text") or "").strip()]
    kept, used = [], 0
    for x in reversed(items):
        n = unread_cost(x)
        if used + n > budget:
            if not kept:                        # a cut item is never read again (its words are not whole)
                kept.append(dict(x, text=x["text"][:budget - UNREAD_LINE_CHARS] + " [... cut]", proposal=None,
                                 cut=True, late_tried=True))
            break
        kept.append(x)
        used += n
    return list(reversed(kept)), len(items) - len(kept)


def carry_unread(items: list[dict], uncapped: bool = False) -> tuple[list[dict], list[list[int]]]:
    """-> (items to carry, positions whose words are lost). Turns to retry are carried whole, newest first, within
    RETRY_KEEP_CHARS; older ones are given up (never read: no claims after them, Opus N1). The rest within
    UNREAD_KEEP_CHARS. A turn never read, or read only in part, whose words are left out or cut is "lost": kimem
    makes no claim after it, ever (codex r3 1). `uncapped` (0.3.1, window known): no size caps, all are carried."""
    retry_cap, keep_cap = (10 ** 9, 10 ** 9) if uncapped else (RETRY_KEEP_CHARS, UNREAD_KEEP_CHARS)
    retry, used = [], 0
    rest = [x for x in items if x.get("reason") not in RETRY_REASONS]
    for x in reversed([x for x in items if x.get("reason") in RETRY_REASONS]):
        n = unread_cost(x)
        if used + n <= retry_cap:
            retry.append(x)
            used += n
        else:
            rest.append(dict(x, reason="given_up"))
    rest = sorted(rest, key=lambda x: (x["session"], x["turn"]))
    kept, _ = trim_unread(rest, keep_cap)
    whole = {(x["session"], x["turn"]) for x in kept if not x.get("cut")}
    lost = [[x["session"], x["turn"]] for x in rest if x.get("reason") in (*NOT_READ_REASONS, *PARTIAL_REASONS)
            and (x["session"], x["turn"]) not in whole]
    return sorted(retry + kept, key=lambda x: (x["session"], x["turn"])), lost


INPUTS_KEEP = 30                # receipt inputs carried per run (Opus N6, codex r2 4)
INPUT_VALUE_CHARS = 200
INPUTS_KEEP_CHARS = 2000        # one run's inputs AND their units (Opus S2)
TOTAL_INPUTS_CHARS = 8000       # all carried runs together, newest runs first (Opus S2): about 9% of the median
#                                 0.2 carry (88 KB, dev replay), so inputs stay inside the owner's +10% budget
CARRY_MAX_CHARS = 135000        # the whole carry: 1.1 x the largest 0.2 carry in the dev replay (122.6 KB)
# 0.3.2 (docs/PLAN_v0.3.2_COMPACTION_v2.md 7.4): the agent's OLD reports (not the newest, not an accepted proposal)
# have their own budget inside the note, so they are cut at DeepSeek size too. 0.2's REPORTS_CARRY; held-out 0.3.1
# break carries held 1.6-29.6k chars of reports (median 4k).
REPORTS_NOTE_CHARS = 12000
OFF_RULE_KEEP = 10              # off-rule verdicts carried per run (codex r3 4)


def _inputs_size(ins: dict, units: dict) -> int:
    return len(json.dumps(ins, ensure_ascii=False)) + len(json.dumps(units, ensure_ascii=False))


def _rule_named(ok: dict, units: dict, profile: dict | None) -> list[str]:
    """The input names some rule's key matches (what kimem compares with rules), sorted."""
    names = {input_for(a.get("key"), u.get("topic") or a.get("key"), ok, profile or {})
             for u in units.values() for a in u.get("attachments") or []}
    return sorted(n for n in names if n)


def carry_inputs(inputs: dict, units: dict, profile: dict | None, input_units: dict | None = None) \
        -> tuple[dict, bool]:
    """-> (inputs to carry for one run, cut?). All of them when small (their units counted too). Otherwise only the
    names some rule's key matches, within the same size, each value at most INPUT_VALUE_CHARS, and the run is marked
    cut: a run with cut inputs is never named as a re-run's source (the other inputs are not known), nothing is
    guessed."""
    if not isinstance(inputs, dict):
        return {}, False
    ok = {k: v for k, v in inputs.items() if isinstance(k, str) and isinstance(v, str)
          and len(k) <= INPUT_VALUE_CHARS and len(v) <= INPUT_VALUE_CHARS}
    iu = {k: v for k, v in (input_units if isinstance(input_units, dict) else {}).items()
          if k in ok and isinstance(v, str) and len(v) <= INPUT_VALUE_CHARS}
    if len(ok) == len(inputs) and len(ok) <= INPUTS_KEEP and _inputs_size(ok, iu) <= INPUTS_KEEP_CHARS:
        return dict(ok), False
    keep: dict = {}
    for k in _rule_named(ok, units, profile)[:INPUTS_KEEP]:
        trial = dict(keep, **{k: ok[k]})
        if _inputs_size(trial, {n: iu[n] for n in trial if n in iu}) > INPUTS_KEEP_CHARS:
            break
        keep = trial
    return keep, True


def cap_run_inputs(runs: list[dict], units: dict, profile: dict | None, total: int = TOTAL_INPUTS_CHARS) -> None:
    """One cap over the inputs of ALL carried runs (Opus S2): the newest runs keep theirs first; an older run keeps
    only the names some rule matches, or none, and is marked inputs_cut (never a re-run source)."""
    used = 0
    for run in reversed(runs):
        ins = run.get("inputs") if isinstance(run.get("inputs"), dict) else {}
        iu = run.get("input_units") if isinstance(run.get("input_units"), dict) else {}
        if not ins and not iu:
            continue
        n = _inputs_size(ins, iu)
        if used + n <= total:
            used += n
            continue
        keep = {k: ins[k] for k in _rule_named(ins, units, profile) if k in ins}
        kiu = {k: v for k, v in iu.items() if k in keep}
        n = _inputs_size(keep, kiu)
        if not keep or used + n > total:
            keep, kiu, n = {}, {}, 0
        run.update(inputs=keep, input_units=kiu, inputs_cut=True)
        used += n


def _around(text: str, raws: list[str], width: int = 120) -> str:
    """A carried quote: `width` characters around the first value it supports (the start when none is found)."""
    t = text or ""
    if len(t) <= width:
        return t
    low = U.fold(t)
    for r in raws:
        k = low.find(U.fold(r))
        if r and k >= 0:
            a = max(0, k - width // 2)
            return t[a:a + width]
    return t[:width]


def pack_snapshot(sn: dict, carried: set | None = None) -> dict:
    """Only what the carried units cannot give back: derived values as computed THEN ("d"), and every value of a
    unit that is not carried, e.g. a one-off rule ("o", review r1)."""
    carried = carried or set()
    vals = sn.get("values") or []
    return {"p": sn["rule_pos"], "c": sn.get("case"), "k": sn.get("case_known"), "u": sn.get("units") or [],
            # which values of the carried units won in this snapshot (codex 4: never the beaten ones)
            "s": [[v["unit"], v["key"]] for v in vals if v["kind"] != "derived" and v["unit"] in carried],
            "d": [[v["unit"], v["key"], v.get("value"), v.get("unit_of_measure")] for v in vals
                  if v["kind"] == "derived" and v["unit"] in carried],
            "o": [[v["unit"], v["key"], v["kind"], v.get("value"), v.get("start"), v.get("end"),
                   v.get("unit_of_measure"), v.get("operation") or "all", v.get("rank", 99)]
                  for v in vals if v["unit"] not in carried],
            "x": sn.get("unchecked") or []}


def _rows(x, n: int) -> list[list]:
    """The rows of a packed list that have at least `n` fields (a broken carry gives fewer, never a crash)."""
    return [r for r in (x if isinstance(x, list) else []) if isinstance(r, list) and len(r) >= n]


def unpack_snapshot(p: dict, units: dict) -> dict:
    vals = []
    won = {(r[0], r[1]) for r in _rows(p.get("s"), 2) if isinstance(r[0], str) and isinstance(r[1], str)}
    for uid in _strs(p.get("u")):
        u = units.get(uid)
        for a in (u or {}).get("attachments") or []:
            if a.get("relative") or a.get("excluded") or a["kind"] in ("bound", "derived"):
                continue
            if (uid, a["key"]) not in won:
                continue
            vals.append({"unit": uid, "key": a["key"], "applies_to": u["applies_to"],
                         "operation": u.get("operation") or "all", "rank": _rank(u), "kind": a["kind"],
                         "value": a.get("value"), "start": a.get("start"), "end": a.get("end"),
                         "unit_of_measure": a.get("unit"), "computed_from": None})
    for row in _rows(p.get("o"), 7):
        uid, key, kind, val, start, end, uom = row[:7]
        if not isinstance(uid, str) or not isinstance(key, str):
            continue
        op = row[7] if len(row) > 7 and isinstance(row[7], str) else "all"
        rank = row[8] if len(row) > 8 and isinstance(row[8], int) else 99
        vals.append({"unit": uid, "key": key, "applies_to": None, "operation": op, "rank": rank, "kind": kind,
                     "value": val, "start": start, "end": end, "unit_of_measure": uom, "computed_from": None})
    for uid, key, val, uom in [r[:4] for r in _rows(p.get("d"), 4)]:
        if not isinstance(uid, str) or not isinstance(key, str):
            continue
        u = units.get(uid) or {}
        vals.append({"unit": uid, "key": key, "applies_to": u.get("applies_to"),
                     "operation": u.get("operation") or "all", "rank": _rank(u) if u else 99,
                     "kind": "derived", "value": val, "start": None, "end": None, "unit_of_measure": uom,
                     "computed_from": None})
    return {"rule_pos": p.get("p"), "case": p.get("c") if isinstance(p.get("c"), str) else None,
            "case_known": bool(p.get("k")), "units": _strs(p.get("u")),
            "values": vals, "unchecked": _strs(p.get("x")), "final": True}


def _strs(x) -> list[str]:
    """The texts of a packed list; anything else (a number, a dict) gives none (codex r2 7)."""
    return [y for y in x if isinstance(y, str)] if isinstance(x, list) else []


MAX_ID = 10 ** 7                # unit numbers in a carry above this are broken (codex r2 7)


def _ints(x, n: int) -> bool:
    return isinstance(x, list) and len(x) == n and all(isinstance(k, int) and not isinstance(k, bool) for k in x)


def _plain(x) -> bool:
    """A text or a number (not True / False)."""
    return isinstance(x, (str, int, float)) and not isinstance(x, bool)


def good_unit(u) -> bool:
    """A carried unit with the right field types (a broken one is dropped, never a crash; Opus S6)."""
    if not isinstance(u, dict):
        return False
    if not re.fullmatch(r"s\d{1,6}-U\d{1,7}", str(u.get("id") or "")):
        return False
    if u.get("kind") not in U.UNIT_KINDS or u.get("status") not in U.STATUSES:
        return False
    if u.get("lifetime") not in ("study", "once") or not isinstance(u.get("content"), str):
        return False
    if not isinstance(u.get("topic"), str) or not isinstance(u.get("applies_to", "all"), str) \
            or not isinstance(u.get("operation", "all"), str) or u.get("priority", "hard") not in ("hard", "soft"):
        return False
    spans = u.get("spans")
    if not isinstance(spans, list) or not all(isinstance(s, dict) and isinstance(s.get("text"), str)
                                              and isinstance(s.get("src"), str) for s in spans) \
            or not any(s.get("src") == "user" for s in spans):
        return False
    atts = u.get("attachments")
    if not isinstance(atts, list) or not all(isinstance(a, dict) and a.get("kind") in U.ATT_KINDS
                                             and isinstance(a.get("key"), str) for a in atts):
        return False
    src = u.get("source")
    if not isinstance(src, dict) or not _ints([src.get("session"), src.get("turn")], 2):
        return False
    for f in ("supersedes", "derived_from", "coupled_with", "seen", "computed"):
        if u.get(f) is not None and not isinstance(u.get(f), list):
            return False
    for f in ("supersedes", "derived_from", "coupled_with"):
        if not all(isinstance(x, str) for x in u.get(f) or []):
            return False                        # links are unit ids (codex r2 7)
    # single references and notes: a unit id or text, a position, a dict (codex r3 6)
    sb = u.get("superseded_by")
    if sb is not None and not (isinstance(sb, str) and re.fullmatch(r"s\d{1,6}-U\d{1,7}", sb)):
        return False
    if u.get("withdrawn_at") is not None and not _ints(u["withdrawn_at"], 2):
        return False
    if not all(u.get(f) is None or isinstance(u.get(f), str) for f in ("reason", "clash", "category")):
        return False
    if u.get("proposal") is not None and not isinstance(u["proposal"], dict):
        return False
    if not all(isinstance(x, list) for x in u.get("seen") or []):
        return False
    for a in atts:                              # each attachment field of the type kimem writes (codex r2 7)
        if not all(a.get(f) is None or isinstance(a.get(f), str) for f in ("unit", "base_ref", "op", "raw")):
            return False
        if not all(a.get(f) is None or _plain(a.get(f)) for f in ("value", "start", "end", "factor", "add")):
            return False
        if a.get("span_idx") is not None and not (isinstance(a["span_idx"], list)
                                                  and all(_plain(k) and isinstance(k, int) for k in a["span_idx"])):
            return False
    if not all(isinstance(c, dict) and isinstance(c.get("value"), str) and isinstance(c.get("base_value"), str)
               for c in u.get("computed") or []):
        return False
    if not all(isinstance(c, dict) and _ints(c.get("pos"), 2) and "value" in c and "base_value" in c
               and "base_unit" in c for c in u.get("computed") or []):
        return False                            # a computed entry needs its base (Opus N4)
    return True


UNREAD_REASONS = ("pending", "encode_failed", "given_up", "not_covered", "entries_dropped", "words_unknown")


def _good_unread(x) -> dict | None:
    if not (isinstance(x, dict) and _ints([x.get("session"), x.get("turn")], 2) and isinstance(x.get("text"), str)
            and x.get("reason") in UNREAD_REASONS):
        return None
    prop = x.get("proposal")
    if not (isinstance(prop, dict) and isinstance(prop.get("text"), str)):
        prop = None
    else:                                       # where the proposal sits: whole numbers only (codex r3 6)
        prop = {"text": prop["text"], **{k: prop[k] for k in ("session", "turn", "msg") if _ints([prop.get(k)], 1)}}
    att = x.get("attempts")
    return dict(x, proposal=prop, msg=x.get("msg") if _ints([x.get("msg")], 1) else None,
                attempts=att if _ints([att], 1) else 0, late_tried=x.get("late_tried") is True,
                cut=x.get("cut") is True)


def load_units(carried: dict, session: int) -> dict:
    units = {}
    for u in carried.get("units") if isinstance(carried.get("units"), list) else []:
        if good_unit(u):
            u = copy.deepcopy(u)
            for f, d in (("reason", None), ("clash", None), ("superseded_by", None), ("withdrawn_at", None),
                         ("proposal", None), ("category", None), ("supersedes", []), ("derived_from", []),
                         ("coupled_with", []), ("computed", []), ("seen", []), ("applies_to", "all"),
                         ("operation", "all"), ("priority", "hard")):
                u.setdefault(f, copy.deepcopy(d))
            u["source"] = dict(u["source"], pos=[u["source"].get("session"), u["source"].get("turn")])
            u["initial_status"] = u["status"]
            u["base"] = {k: copy.deepcopy(u.get(k)) for k in ("status", "reason", "clash", "superseded_by",
                                                                "withdrawn_at", "computed", "seen")}
            for a in u.get("attachments") or []:
                for f in ("key", "kind", "value", "unit", "op", "factor", "add", "base_ref", "start", "end"):
                    a.setdefault(f, None)
                a.setdefault("excluded", False)
                a.setdefault("relative", False)
                a.setdefault("span_idx", [0])
                a.setdefault("raw", "")
            units[u["id"]] = u
    for u in units.values():
        u["derived_from"] = [r for r in u.get("derived_from") or [] if r in units]
        u["coupled_with"] = [r for r in u.get("coupled_with") or [] if r in units]
        for a in u["attachments"]:
            if a.get("base_ref") and not str(a["base_ref"]).startswith("F:") and a["base_ref"] not in units:
                a["base_ref"] = None
        # a replacement that left the carry history stays named as text
        u["base"]["links"] = U._links(u)         # the links as they were at the break
    log = []
    raw_snaps = carried.get("snapshots") if isinstance(carried.get("snapshots"), dict) else {}
    snaps = {k: unpack_snapshot(v, units) for k, v in raw_snaps.items()
             if isinstance(v, dict) and _ints(v.get("p"), 2) and isinstance(v.get("u", []), list)}
    unread = [y for y in (_good_unread(x) for x in (carried.get("unread") if isinstance(carried.get("unread"), list)
                                                     else [])) if y]
    try:                                        # Infinity, NaN, a huge number or a wrong type: 0 (codex r2 7)
        next_id = int(carried.get("next_id") or 0)
    except (TypeError, ValueError, OverflowError):
        next_id = 0
    if not 0 <= next_id <= MAX_ID:
        next_id = 0
    next_id = max([next_id, *(int(uid.split("-U", 1)[1]) for uid in units)])
    # turns never read stay never read across the break (Opus N1), except a carried turn read later (r3 design):
    # only the turns whose words were lost stay never read for good. A carry without "not_read_lost" (written
    # before this change) counts its whole "not_read" as lost.
    def rng(x):
        return [list(x[0]), list(x[1])] if isinstance(x, list) and len(x) == 2 and all(_ints(p, 2) for p in x) \
            else None
    lost = rng(carried.get("not_read_lost")) if "not_read_lost" in carried else rng(carried.get("not_read"))
    out = {"not_read_lost": lost} if lost else {}
    out.update(unread=unread)
    _refresh_not_read(out)
    out.pop("unread")
    acc = carried.get("accepted") if isinstance(carried.get("accepted"), list) else []
    accepted = [list(p) for p in acc if _ints(p, 2)][:10000]
    return {"units": units, "log": log, "next_id": next_id, "unread": unread,
            "snapshots": snaps, "group": None, "encoded": [], "given_up": [], "attempts": {}, **out,
            "accepted": accepted}


class KITypedRecordsV3(KITypedV3):
    """Records ablation of 0.3: no recheck status, no stale / changed-rule / conflict sections or state."""
    name = "ki_typed_records_v3"

    def __init__(self, **kw):
        super().__init__(records_arm=True, stale=False, **kw)


class KIWordsOnlyV3(KITypedV3):
    """Layer W only: units + the user's words; no run records in note or state."""
    name = "ki_words_only_v3"

    def __init__(self, **kw):
        super().__init__(words_only=True, stale=False, **kw)


ARMS_V3 = {c.name: c for c in (KITypedV3, KITypedRecordsV3, KIWordsOnlyV3, KITypedV2Reads)}
