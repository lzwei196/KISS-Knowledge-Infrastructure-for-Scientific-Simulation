"""Runtime records (HANDOFF section 5.3), rebuilt by code from the typed events.

`build(events, profile)` is a pure function: the records are never edited in place, so they can
always be rebuilt from the raw history and can never drift from it. Every value in a record is
copied from the history (user words, tool arguments, tool output); nothing is written by an LLM,
except decisions from the optional extractor, which are kept only when their value appears in the
user's own words (`extra_decisions`).

Records: decisions (current / superseded / once / mention), rules, derived values, receipts
(operator runs with key values), failures (open / closed, attempts, loop flag), status (stage,
checks, plan approval), calibration trials, stale results, reads, own files.
"""

from __future__ import annotations

import json
import re

from . import events as ev
from . import taxonomy as tx

METRIC_WORDS = ("pbias", "nse", "kge", "rmse", "mae", "r2", "bias", "r")
LOOP_ATTEMPTS = 3


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _fmt(x) -> str:
    if x is None:
        return "?"
    if isinstance(x, float):
        return f"{x:.6g}"
    return str(x)


def _token(value: str) -> re.Pattern:
    """A whole value token: not a piece of a date (2020-06-15), a thousands group (1,200) or a decimal."""
    return re.compile(rf"(?<![\w.,-]){re.escape(value)}(?![\w]|[.,-]\d)")


def _swap_all(text: str, swap: dict[str, str]) -> str:
    """Every old value -> its new value in ONE pass (a value written by one swap is never swapped again)."""
    if not swap:
        return text
    alt = "|".join(re.escape(o) for o in sorted(swap, key=len, reverse=True))
    return re.sub(rf"(?<![\w.,-])(?:{alt})(?![\w]|[.,-]\d)", lambda m: swap[m.group(0)], text)


def _derive(d: dict, base_value) -> float | None:
    """A derived decision's value from a base value; None when anything is not a number."""
    bv = _num(base_value)
    if bv is None:
        return None
    if d.get("op") == "*":
        f = _num(d.get("factor"))
        return None if f is None else bv * f
    a = _num(d.get("add"))
    return None if a is None else bv + a


_ELEMENTS = {"n": "nitrogen", "p": "phosphorus", "k": "potassium", "c": "carbon"}


def _names_unit_quantity(key: str, unit: str, other_unit: str | None = None) -> bool:
    """A name that says only what the unit already says ("nitrogen rate", "N rate", "the standard
    nitrogen rate" for kg N/ha): the element word (or letter) and generic / source / base words,
    nothing that names a part of it ("starter", "topdress", "residue")."""
    el = re.search(r"\s([npkc])\s*/", " " + unit.lower()) or re.search(r"\s([npkc])\s*/", " " + (other_unit or "").lower())
    words = {_ELEMENTS.get(w, w) for w in key.split()} - ev.GENERIC_NOUNS - ev.SOURCE_WORDS - BASE_WORDS
    return bool(el) and words == {_ELEMENTS[el.group(1)]}


BASE_WORDS = {"standard", "base", "main", "default", "baseline"}


def _elements(unit: str | None) -> set:
    return set(re.findall(r"\s([npkc])\s*/", " " + (unit or "").lower()))


def _different_elements(a: str | None, b: str | None) -> bool:
    ea, eb = _elements(a), _elements(b)
    return bool(ea and eb and ea != eb)


def _repeat_unit(a: str | None, b: str | None) -> bool:
    """The same unit said twice: equal, or equal apart from an element letter that ONE side leaves out
    ("kg N/ha" / "kg/ha"); two different elements ("kg N/ha" / "kg P/ha") are different quantities."""
    if ev.norm_unit(a) == ev.norm_unit(b):
        return True
    has = [bool(re.search(r"\s[npkc]\s*/", " " + (u or "").lower())) for u in (a, b)]
    return has[0] != has[1] and ev.norm_unit(a, loose=True) == ev.norm_unit(b, loose=True)


def _same_quantity_unit(unit: str | None, key: str, rule_unit: str | None, rule_key: str = "") -> bool:
    """The same unit: exactly (element letter kept: "kg N/ha" is not a yield in "kg/ha"), or the
    same apart from the element when the value's own name says that element ("nitrogen rate 220 kg/ha")."""
    if not unit or not rule_unit:
        return False
    if ev.norm_unit(unit) == ev.norm_unit(rule_unit):
        return True
    if _elements(unit) and _elements(rule_unit):        # both name an element: it must be the same one
        return False
    if ev.norm_unit(unit, loose=True) != ev.norm_unit(rule_unit, loose=True):
        return False
    el = re.search(r"\s([npkc])\s*/", " " + rule_unit.lower()) or re.search(r"\s([npkc])\s*/", " " + unit.lower())
    words = {_ELEMENTS.get(w, w) for w in (key + " " + rule_key).split()}
    return bool(el) and _ELEMENTS[el.group(1)] in words


def _label_words(label: str) -> set[str]:
    return {_ELEMENTS.get(w, w) for w in re.findall(r"[a-z]+", label.lower())
            if len(w) >= 3 or w in _ELEMENTS}


def _variable(key: str, profile: dict) -> str | None:
    """The profile input a user-named quantity names: by code or alias, by two label words, or by a
    per-code label all of whose words are in the key ("FAMN N rate" -> "standard nitrogen rate")."""
    words = set(key.split())
    deps = profile.get("dependencies") or {}
    for code in deps:                           # "FAMN 200 kg N/ha": the code the dag edges use
        if code.lower() in words:
            return code
    for v in profile.get("tracked_vars") or []:
        if v.get("role") != "input":
            continue
        names = {str(v.get("name") or "").lower(), *(a.lower() for a in v.get("aliases") or [])}
        if words & names or len(words & _label_words(str(v.get("label") or ""))) >= 2:
            return v.get("name")
        for code, label in (v.get("code_labels") or {}).items():
            lw = _label_words(label)
            if len(lw) >= 2 and lw <= words:
                return code
    return None


_OUT_FLAG = re.compile(r"^--?(out|output|output-dir|output_dir|outdir|out-dir|dir|workdir|save|save-dir|o)$", re.I)
_OUT_KEY = re.compile(r"(^|_)(out|output|outdir|dir|workdir|save|dest|target)(_|$)", re.I)


def out_location(args: dict) -> str | None:
    """Where a run writes (its scenario): the value after an output flag in the argument list, or an
    output-like key. None when the run names none."""
    argv = args.get("arguments") or args.get("argv")
    if isinstance(argv, list):
        for a in argv:                                    # "--output-dir=outputs/x"
            if isinstance(a, str) and "=" in a and _OUT_FLAG.match(a.split("=", 1)[0]):
                return a.split("=", 1)[1]
        for a, b in zip(argv, argv[1:]):
            if isinstance(a, str) and _OUT_FLAG.match(a):
                return str(b)
    for k, v in args.items():
        if isinstance(v, str) and _OUT_KEY.search(k):
            return v
    return None


def args_without_out(args: dict) -> str:
    """The arguments as text with the output location left out (for re-run matching)."""
    a = dict(args)
    argv = a.get("arguments") or a.get("argv")
    if isinstance(argv, list):
        argv = list(argv)
        for i in range(len(argv)):
            if isinstance(argv[i], str) and "=" in argv[i] and _OUT_FLAG.match(argv[i].split("=", 1)[0]):
                argv[i] = argv[i].split("=", 1)[0] + "=<out>"
            elif i + 1 < len(argv) and isinstance(argv[i], str) and _OUT_FLAG.match(argv[i]):
                argv[i + 1] = "<out>"
        a["arguments" if "arguments" in a else "argv"] = argv
    for k in list(a):
        if isinstance(a[k], str) and _OUT_KEY.search(k):
            a[k] = "<out>"
    return json.dumps(a, sort_keys=True, ensure_ascii=False)


def output_values(text: str, profile: dict) -> dict:
    """Key result values in an operator's output: the profile's output variables and common metric
    names followed by a number (last occurrence wins: tools print the final value last)."""
    names = [v["name"] for v in profile.get("tracked_vars") or [] if v.get("role") == "output"
             and re.fullmatch(r"[A-Za-z][\w]{0,15}", str(v.get("name") or ""))]
    vals: dict[str, str] = {}
    pat = "|".join(re.escape(n) for n in [*names, *METRIC_WORDS]) or "$^"
    for m in re.finditer(rf"(?<![\w.])\"?({pat})\"?\s*[:=]\s*(-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)", text, re.I):
        key = m.group(1)
        key = next((n for n in names if n.lower() == key.lower()), key.lower())
        vals[key] = m.group(2)
    units = {v["name"]: v.get("unit") for v in profile.get("tracked_vars") or []}
    return {k: {"value": v, "unit": units.get(k)} for k, v in list(vals.items())[-12:]}


def _json_tail(text: str) -> dict | None:
    i = text.find("{")
    while i >= 0:
        try:
            obj, _ = json.JSONDecoder().raw_decode(text[i:])
            if isinstance(obj, dict):
                return obj
        except ValueError:
            pass
        i = text.find("{", i + 1)
    return None


def _category(key: str, profile: dict) -> str | None:
    """The KISS decision category of a user-named quantity, when its words name a profile input."""
    words = set(key.split())
    best = None
    for v in profile.get("tracked_vars") or []:
        if v.get("role") != "input":
            continue
        names = {str(v.get("name") or "").lower(), *(a.lower() for a in v.get("aliases") or [])}
        label = set(re.findall(r"[a-z]{3,}", str(v.get("label") or "").lower()))
        if words & names or (len(words & label) >= 2):
            best = v.get("decision_category")
            break
    return best


#: words a found fact's name may add or drop and still name the same quantity ("real total nitrogen" /
#: "field's real total nitrogen"): they say whose or which measurement, not which amount
FOUND_WORDS = {"field", "fields", "real", "actual", "measured", "observed", "recorded", "site", "plot", "the"}


def found_key(a: str, b: str) -> bool:
    """A found fact names this quantity: the same name, or the same words up to FOUND_WORDS (>= 2 left)."""
    if ev.same_key(a, b):
        return True
    ta, tb = set((a or "").split()) - FOUND_WORDS, set((b or "").split()) - FOUND_WORDS
    return len(ta) >= 2 and ta == tb


def same_as_shown(x: float, shown: str) -> bool:
    """x is the number `shown` at its precision: 109.9 is "110", 23.1 is "23.1" (a report rounds)."""
    v = _num(shown)
    if v is None:
        return False
    places = len(shown.split(".")[1]) if "." in shown else 0
    return abs(round(x, places) - v) <= 1e-9 * max(1.0, abs(v))


def _same_value(a: dict, b: dict) -> bool:
    x, y = str(a.get("value")), str(b.get("value"))
    if _num(x) is not None or _num(y) is not None:
        return _num(x) == _num(y)
    return x.lower() in y.lower() or y.lower() in x.lower()


def open_choice_words(profile: dict) -> dict:
    """KI open choices: name -> (its name, its label words, its variable)."""
    out = {}
    for name in profile.get("open_choices") or []:
        var = next((v for v in profile.get("tracked_vars") or [] if v.get("name") == name), {})
        out[name] = (name.lower(), set(re.findall(r"[a-z]{3,}", str(var.get("label") or "").lower())), var)
    return out


def choice_of(key: str, choices: dict) -> str | None:
    """The KI open choice a found fact's name names: its name ("ingeno"), or ALL its label words
    ("cultivar code"); one shared word ("soil profile code", "cultivar name") is not enough."""
    words = set((key or "").lower().split())
    for name, (low, label, _) in choices.items():
        if low in words or (label and label <= words):
            return name
    return None


def _units_fit(a: str | None, b: str | None) -> bool:
    """Two amounts may be the same kind: no unit on one side, or the same unit (not kg N vs kg P)."""
    if not a or not b:
        return True
    return not _different_elements(a, b) and _repeat_unit(a, b)


def _is_scenario(f: dict, pool: list[dict], derived: list[dict]) -> bool:
    """A scenario value, not a field fact: a derived decision applied to another known amount of a fitting
    unit gives it ("0.7 x 157" = 109.9, "157 + 40" = 197, "0.7 x 33" = 23.1), at its shown precision."""
    if _num(f.get("value")) is None:
        return False
    for d in derived:
        for w in pool:
            if w is f or _num(w.get("value")) is None or not _units_fit(w.get("unit"), f.get("unit")):
                continue
            x = _derive(d, w.get("value"))
            if x is not None and same_as_shown(x, str(f["value"])):
                return True
    return False


def build(events: list[dict], profile: dict, extra_decisions: list[dict] | None = None,
          raw: list[dict] | None = None, carried: list[dict] | None = None,
          carried_runs: list[dict] | None = None, found: list[dict] | None = None) -> dict:
    """All records from one history. `raw` (the messages) is needed for tool output text.
    `carried`: decisions carried over from an earlier session (added at their user turn, first).
    `carried_runs`: run receipts and stale lines of earlier sessions (kept as they were, for the note).
    `found`: facts the agent found in the data (already checked against the tool outputs, carried ones
    first); they fill only quantities the user never set."""
    raw = raw or []
    R = {"decisions": [], "receipts": [], "failures": [], "checks": [], "trials": [], "stale": [],
         "reads": [], "files": [], "conflicts": [], "open_choices": [], "status": {}, "found": [],
         "earlier_runs": [r for r in carried_runs or [] if isinstance(r, dict)]}
    nd = nr = nf = nt = 0
    files_content: dict[str, str] = {}
    current_stage, stages_done, last_run = None, [], None
    approved_turns, plans = [], []
    extra, carry = {}, {}
    for d in extra_decisions or []:
        extra.setdefault(d.get("turn"), []).append(d)
    for d in carried or []:
        carry.setdefault(d.get("turn"), []).append(d)

    def out_text(e):
        return ev.text_of(raw[e["j"]]) if e.get("j") is not None and e["j"] < len(raw) else ""

    def add_decision(d: dict, turn: int, source: str):
        nonlocal nd
        nd += 1
        rec = dict(d, id=f"D{nd}", turn=turn, source=source,
                   category=d.get("category") or _category(d.get("key") or "", profile))
        if rec["kind"] == "mention":
            rec["status"] = "mention"
            if rec.get("excluded"):             # "never use 120 kg N/ha ...": that value is no longer in force
                nameless = not rec.get("key") or rec.get("key") == rec.get("unit")
                for old in R["decisions"]:
                    if old["status"] != "current" or old["kind"] not in ("value", "choice", "derived"):
                        continue
                    old_v = old.get("computed") if old["kind"] == "derived" else old.get("value")
                    old_u = old.get("computed_unit") if old["kind"] == "derived" else old.get("unit")
                    # only the SAME value is ruled out: with the same name, or by a mention that names none
                    unit_ok = _repeat_unit(old_u, rec.get("unit")) if rec.get("unit") else not old_u
                    if str(old_v) == str(rec.get("value")) and unit_ok and (
                            nameless or old.get("generic") or ev.same_key(old.get("key") or "", rec.get("key") or "")):
                        old["status"], old["superseded_by"], old["superseded_turn"] = "superseded", rec["id"], turn
                        old["reason"] = "ruled out by the user"
        elif rec.get("scope") == "once":
            rec["status"] = "once"
        else:
            rec["status"] = "current"
            for old in R["decisions"]:
                if old["status"] != "current" or old["kind"] not in _FAMILY[rec["kind"]]:
                    continue
                if rec["kind"] == "rule" and old.get("op") != rec.get("op"):
                    continue
                same = ev.same_key(old.get("key") or "", rec.get("key") or "")
                # an earlier value said with no name ("use 120 kg N/ha") is the quantity a later NAMED
                # value of the same unit names only when that name says nothing but the unit's quantity
                # ("the nitrogen rate is now 130"); "residue nitrogen", "topdress rate" are other amounts
                if not same and old.get("generic") and not rec.get("generic") and old.get("unit") \
                        and _repeat_unit(old["unit"], rec.get("unit")) \
                        and _names_unit_quantity(rec.get("key") or "", old["unit"], rec.get("unit")):
                    same = True
                if same and _different_elements(old.get("unit"), rec.get("unit")):
                    same = False                # "120 kg N/ha" and "120 kg P/ha" are two quantities
                if same:
                    if rec["kind"] == "derived":
                        if all(str(old.get(k)) == str(rec.get(k)) for k in ("op", "factor", "add", "base")):
                            rec["status"], rec["repeats"] = "repeat", old["id"]
                            break               # a changed factor / amount is a change, not a repeat
                    elif old.get("value") == rec.get("value") and _repeat_unit(old.get("unit"), rec.get("unit")):
                        rec["status"] = "repeat"          # said again: the old record stays current
                        rec["repeats"] = old["id"]
                        break
                    old["status"], old["superseded_by"], old["superseded_turn"] = "superseded", rec["id"], turn
                    rec["replaces"] = old["id"]
        R["decisions"].append(rec)

    for e in events:
        t = e["type"]
        if t == tx.USER:
            if e.get("approve"):
                approved_turns.append(e["turn"])
            for d in carry.get(e["turn"], []):
                add_decision({k: v for k, v in d.items() if k != "turn"}, e["turn"], "carried")
            for d in e.get("decisions") or []:
                add_decision(d, e["turn"], "user")
            for d in extra.get(e["turn"], []):
                same = next((x for x in R["decisions"] if x["turn"] == e["turn"] and x["source"] == "user"
                             and (str(x.get("value")) == str(d.get("value"))
                                  or ev.same_key(x.get("key") or "", d.get("key") or ""))), None)
                if same is not None:            # the rules found it (or its quantity): keep theirs, take the category
                    same["category"] = same.get("category") or d.get("category")
                else:
                    add_decision({k: v for k, v in d.items() if k != "turn"}, e["turn"], "extractor")
        elif t == tx.OPERATOR:
            nr += 1
            text = out_text(e)
            rec = {"id": f"R{nr}", "turn": e["turn"], "tool": e["tool"], "target": e.get("target"),
                   "stage": e.get("stage"), "function": e.get("function"), "ok": e.get("ok"),
                   "args": json.dumps(e.get("args"), ensure_ascii=False)[:600], "chars": e.get("chars"),
                   "args_full": json.dumps(e.get("args"), ensure_ascii=False),
                   "args_key": args_without_out(e.get("args") or {}), "out": out_location(e.get("args") or {}),
                   "call_id": e.get("call_id"), "msg": e.get("j"), "values": output_values(text, profile),
                   "in_force": [d["id"] for d in R["decisions"] if d["status"] in ("current", "once")
                                and (d["status"] == "current" or d["turn"] == e["turn"])]}
            R["receipts"].append(rec)
            top = ev._top_json(text) if e["tool"] == "run_calibration" else None
            if isinstance(top, dict) and (top.get("best_params") is not None or top.get("best_loss") is not None):
                nt += 1                         # run_calibration: the whole search in one receipt
                if top.get("best_loss") is not None:
                    rec["values"]["best_loss"] = {"value": str(top["best_loss"]), "unit": None}
                R["trials"].append({"id": f"T{nt}", "receipt": rec["id"], "turn": e["turn"], "ok": e.get("ok"),
                                    "split": top.get("split"), "params": top.get("best_params"),
                                    "params_file": None, "metrics": {"best_loss": top.get("best_loss")}})
                rec["best_params"] = json.dumps(top.get("best_params"), ensure_ascii=False)[:400]
            last_run = e.get("target")
            if e.get("stage") and e.get("ok"):
                current_stage = e["stage"]
                if e["stage"] not in stages_done:
                    stages_done.append(e["stage"])
            if e["tool"] == "run_calibration_trial":
                nt += 1
                res = _json_tail(text) or {}
                pf = (e.get("args") or {}).get("params_file")
                params = None
                if pf and pf in files_content:
                    try:
                        params = json.loads(files_content[pf])
                    except ValueError:
                        params = None
                R["trials"].append({"id": f"T{nt}", "receipt": rec["id"], "turn": e["turn"], "ok": e.get("ok"),
                                    "split": res.get("split") or (e.get("args") or {}).get("split"),
                                    "params": params, "params_file": pf,
                                    "metrics": res.get("metrics") if isinstance(res.get("metrics"), dict) else {}})
        elif t == tx.CHECK:
            text = out_text(e)
            verdict = "PASS" if e.get("ok") is not False and not re.search(r"\b(FAIL|BLOCK|ERROR)\b", text[:2000]) \
                else "FAIL"
            R["checks"].append({"turn": e["turn"], "tool": e["tool"], "verdict": verdict,
                                "stage": e.get("stage"), "status": e.get("status"), "msg": e.get("j")})
            if e.get("stage"):
                current_stage = str(e["stage"])
        elif t == tx.DECISION:
            if e["tool"] == "write_plan":
                plans.append({"turn": e["turn"], "msg": e["i"], "ok": e.get("ok")})
        elif t == tx.READ:
            R["reads"].append({"turn": e["turn"], "tool": e["tool"], "target": e.get("target"),
                               "chars": e.get("chars"), "msg": e.get("j")})
        elif t == tx.CODE:
            content = (e.get("args") or {}).get("content")
            if isinstance(content, str) and e.get("target"):
                files_content[e["target"]] = content
            R["files"].append({"turn": e["turn"], "path": e.get("target"),
                               "chars": len(content) if isinstance(content, str) else None})
        if e.get("refused"):
            R["checks"].append({"turn": e["turn"], "tool": e["tool"], "verdict": "REFUSED by the server",
                                "stage": None, "status": None, "msg": e.get("j")})
        # failures: on any event that carries them
        for hit in e.get("failures") or []:
            key = ev.failure_key(hit) + "@" + str(e.get("target") or e.get("tool")) + \
                "@" + str(out_location(e.get("args") or {}))
            f = next((x for x in R["failures"] if x["key"] == key and x["open"]), None)
            if f is None:
                nf += 1
                f = {"id": f"F{nf}", "key": key, "pattern": hit.get("pattern"),
                     "out": out_location(e.get("args") or {}),
                     "args_key": args_without_out(e.get("args") or {}),
                     "root_cause": hit.get("root_cause") or "OTHER", "stage": hit.get("stage") or e.get("stage"),
                     "target": e.get("target") or e.get("tool"), "first": hit.get("match"),
                     "opened_turn": e["turn"], "open": True, "attempts": []}
                R["failures"].append(f)
            f["attempts"].append({"turn": e["turn"], "args": e.get("args_hash"),
                                  "receipt": f"R{nr}" if t == tx.OPERATOR else None})
            f["loop"] = len(f["attempts"]) >= LOOP_ATTEMPTS
        # a clean run of the same tool + target (any tool type) closes its open failures when it is the
        # same scenario (output location) or the same run apart from the output location; another
        # scenario of the same script succeeding does not
        if e.get("tool") and e.get("ok") is True:
            where = out_location(e.get("args") or {})
            for f in R["failures"]:
                if f["open"] and f["target"] == (e.get("target") or e.get("tool")) \
                        and (f.get("out") is None or f.get("out") == where
                             or f.get("args_key") == args_without_out(e.get("args") or {})):
                    f["open"], f["closed_turn"] = False, e["turn"]
                    f["closed_by"] = f"R{nr}" if t == tx.OPERATOR else f"{e['tool']} (turn {e['turn']})"

    # ---- facts the agent found in the data (policy.py checked each against the data folder). The user's words
    # always win: a found fact is not in force when the user set the same quantity (by name or KI variable, at
    # any time, in any status but a one-off) or when its number is a value the user replaced or ruled out. A
    # different later value of the same quantity is never taken: both become a disagreement. A KI open choice
    # counts only when its code was used in a successful run (the latest such run's code wins).
    users = [d for d in R["decisions"] if d["status"] != "once" and d["kind"] != "mention"]
    gone = [d for d in R["decisions"] if d.get("excluded") or d["status"] == "superseded"]
    derived = [d for d in R["decisions"] if d["kind"] == "derived" and d["status"] == "current"]
    choices = open_choice_words(profile)
    ok_runs = [(r["turn"], str(r.get("args_full") or r.get("args") or "") + "\n"
                + (ev.text_of(raw[r["msg"]]) if r.get("msg") is not None and r["msg"] < len(raw) else ""))
               for r in R["receipts"] if r.get("ok") is True]
    cand = [dict(f, id=f"F{k}", status="current") for k, f in enumerate(found or [], 1)]
    pool = cand + [d for d in users if d["kind"] == "value"]
    for rec in cand:
        var = _variable(rec["key"], profile)
        if rec.get("choice_of") or choice_of(rec["key"], choices):
            name = rec.get("choice_of") or choice_of(rec["key"], choices)
            rec["choice_of"], rec["choice"] = name, True
            m = re.fullmatch(r"(\d+)-char code", str((choices.get(name) or (0, 0, {}))[2].get("unit") or ""))
            if m and not re.fullmatch(rf"[A-Za-z0-9]{{{m.group(1)}}}", str(rec["value"])):
                rec["status"] = "wrong_shape"
            elif not rec.get("carried") and not any(_token(str(rec["value"])).search(t) for _, t in ok_runs):
                rec["status"] = "not_run"       # named, but never used in a successful run
        elif _is_scenario(rec, pool, derived):
            rec["status"] = "scenario_value"
        user = next((d for d in users if found_key(d.get("key") or "", rec["key"])
                     or (var and _variable(d.get("key") or "", profile) == var)), None)
        if rec["status"] == "current" and user:
            rec["status"], rec["user_set"] = "user_set", user["id"]
        elif rec["status"] == "current" and _num(rec.get("value")) is not None and any(
                _num(x.get("computed") if x["kind"] == "derived" else x.get("value")) == _num(rec["value"])
                and _units_fit(x.get("computed_unit") if x["kind"] == "derived" else x.get("unit"), rec.get("unit"))
                for x in gone):
            rec["status"] = "ruled_out"         # an old user value must not come back under another name
        if rec["status"] == "current" and rec.get("choice_of"):
            for old in R["found"]:              # one code per choice: the newest run's (or the same, again)
                if old["status"] == "current" and old.get("choice_of") == rec["choice_of"]:
                    old["status"], old["superseded_by"] = "superseded", rec["id"]
        elif rec["status"] == "current":
            # the same quantity in a fitting unit (175.25 bu/ac and 9350 kg/ha are two ways to say a yield)
            same_q = [o for o in R["found"] if o["status"] in ("current", "disagree") and found_key(o["key"], rec["key"])
                      and _units_fit(o.get("unit"), rec.get("unit"))]
            again = next((o for o in same_q if _same_value(o, rec)), None)
            if again is not None:               # said again (also one value of an earlier list): a refresh
                if again["status"] == "current":
                    again["status"], again["superseded_by"] = "superseded", rec["id"]
                else:
                    rec["status"] = "disagree"
            elif rec.get("disagree"):           # carried as a disagreement: it stays one
                rec["status"] = "disagree"
                for o in same_q:
                    o["status"] = "disagree"
            else:
                later = [o for o in same_q if o.get("turn") != rec.get("turn")]
                if later:                       # a different value in another report: both disagree
                    for o in later:
                        o["status"] = "disagree"
                    rec["status"] = "disagree"
        R["found"].append(rec)
    # a base must be ONE value: two current values for it (one report listing T1 and T2) are a disagreement
    for d in derived:
        hits = [f for f in R["found"] if f["status"] == "current" and found_key(f["key"], d.get("base") or "")
                and _num(f.get("value")) is not None]
        if len({_num(f["value"]) for f in hits}) > 1:
            for f in hits:
                f["status"] = "disagree"

    def found_base(name: str, turn: int | None = None):
        """The found fact in force for a name now, or (at a run's turn) the one that was then: a later user
        correction or disagreement does not change what an earlier run was made with."""
        if turn is None:
            fs = [f for f in R["found"] if f["status"] == "current" and found_key(f["key"], name)
                  and _num(f.get("value")) is not None]
        else:
            fs = [f for f in R["found"] if f["status"] in ("current", "superseded", "user_set", "disagree")
                  and found_key(f["key"], name) and _num(f.get("value")) is not None and (f.get("turn") or 0) <= turn]
        return fs[-1] if fs else None

    # ---- derived values and rule conflicts (computed from the CURRENT inputs, by code)
    cur = [d for d in R["decisions"] if d["status"] == "current"]
    for d in R["decisions"]:
        if d["kind"] != "derived":
            continue
        base = next((b for b in reversed(cur) if b["kind"] == "value" and ev.same_key(b["key"], d.get("base") or "")),
                    None) or found_base(d.get("base") or "")
        if base is None:
            d["computed"] = None
            continue
        val = _derive(d, base.get("value"))
        if val is None:                         # a base or factor that is not a number: no value, no crash
            d["computed"] = None
            continue
        d.update(computed=_fmt(val), computed_unit=base.get("unit"), computed_from=base["id"])
        # an earlier derivation from a value that has since changed: say so
        firsts = [x for x in R["decisions"] if x["kind"] == "value" and ev.same_key(x["key"], base["key"])]
        d["was"] = [f"{_fmt(v)} (from {x['id']})" for x in firsts if x["id"] != base["id"]
                    for v in [_derive(d, x.get("value"))] if v is not None]
    # a value ruled out later ("never use 96 kg N/ha") also retires a derived value that comes to it
    for x in [d for d in R["decisions"] if d.get("excluded")]:
        nameless = not x.get("key") or x.get("key") == x.get("unit")
        for d in R["decisions"]:
            if d["kind"] == "derived" and d["status"] == "current" and d.get("computed") is not None \
                    and d["turn"] <= x["turn"] and str(d["computed"]) == str(x.get("value")) \
                    and (_repeat_unit(d.get("computed_unit"), x.get("unit")) if x.get("unit") else not d.get("computed_unit")) \
                    and (nameless or ev.same_key(d.get("key") or "", x.get("key") or "")):
                d["status"], d["superseded_by"], d["superseded_turn"] = "superseded", x["id"], x["turn"]
                d["reason"] = "ruled out by the user"
    cur = [d for d in R["decisions"] if d["status"] == "current"]
    for rule in (d for d in cur if d["kind"] == "rule"):
        lim = _num(rule["value"])
        rule_words = set((rule.get("key") or "").split())
        limit_only = not rule_words or rule_words <= ev.LIMIT_WORDS | {"funder", "owner", "client", "user"}
        for d in R["decisions"]:
            if d["status"] not in ("current", "once") or d is rule or d["kind"] in ("rule", "mention"):
                continue
            unit = d.get("computed_unit") if d["kind"] == "derived" else d.get("unit")
            same_unit = _same_quantity_unit(unit, d.get("key") or "", rule.get("unit"), rule.get("key") or "")
            # the same quantity: the same name; or a limit that names no quantity ("the funder's hard
            # limit") and the same unit
            if not (ev.same_key(d.get("key") or "", rule.get("key") or "")
                    or (same_unit and (limit_only or rule.get("generic")
                                       or ev.shares_word(d.get("key") or "", rule.get("key") or "")))):
                continue
            v = _num(d.get("computed") if d["kind"] == "derived" else d.get("value"))
            if v is None or lim is None:
                continue
            if (rule["op"] == "<=" and v > lim) or (rule["op"] == ">=" and v < lim):
                R["conflicts"].append({"decision": d["id"], "rule": rule["id"], "value": _fmt(v),
                                       "unit": rule.get("unit"), "limit": rule["value"], "op": rule["op"]})

    # ---- what each run used, and stale results. One rule for this session and for runs carried from
    # earlier ones. At each run, every in-force value (a derived value computed from the base in force
    # THEN) is known. A value counts as USED by the run when its number is in the run's arguments
    # (output location left out) and no other in-force value shares that number, or when its KI
    # variable influences a result the run produced (dag edges). A run is STALE when a value it used is
    # no longer the current value of that name. A RE-RUN is a later OK run of the same target whose
    # arguments equal the old run's once the old values are swapped for the current ones in one pass.
    deps = profile.get("dependencies") or {}
    by_id = {x["id"]: x for x in R["decisions"]}

    def at_run(force: list[dict], turn: int) -> dict:
        vals = {}
        for d in force:
            if d["kind"] in ("value", "choice"):
                vals[d["id"]] = d.get("value")
            elif d["kind"] == "derived":
                base = next((b for b in force if b["kind"] == "value"
                             and ev.same_key(b.get("key") or "", d.get("base") or "")), None) \
                    or found_base(d.get("base") or "", turn)
                v = _derive(d, base.get("value")) if base else None
                vals[d["id"]] = _fmt(v) if v is not None else None
        return vals

    cur_by_key = {}                             # the CURRENT value of each name
    for d in R["decisions"]:
        if d["status"] == "current" and d["kind"] in ("value", "choice", "derived"):
            cur_by_key[d.get("key")] = d.get("computed") if d["kind"] == "derived" else d.get("value")

    def current_of(key: str):
        """The current value of a name: a current record of that name, or the end of the replacement
        chain of an older record of that name ("use 120 kg N/ha" -> "the nitrogen rate is now 130")."""
        for k, v in cur_by_key.items():
            if k == key or ev.same_key(k or "", key or ""):
                return v
        for d in reversed(R["decisions"]):
            if d["kind"] in ("value", "choice", "derived") and (d.get("key") == key or ev.same_key(d.get("key") or "", key or "")):
                n = d
                while n.get("superseded_by") in by_id and n["status"] == "superseded":
                    n = by_id[n["superseded_by"]]
                if n["status"] == "current" and n["kind"] in ("value", "choice", "derived"):
                    return n.get("computed") if n["kind"] == "derived" else n.get("value")
                return None
        return None

    for r in R["receipts"]:
        force = [by_id[i] for i in r["in_force"] if i in by_id]
        vals = at_run(force, r["turn"])
        def unit_of(d):
            return ev.norm_unit(d.get("computed_unit") if d["kind"] == "derived" else d.get("unit"), loose=True)
        counts = {}
        for d in force:
            v = vals.get(d["id"])
            if v is not None:                   # a number shared by two in-force values (any units) is
                counts[str(v)] = counts.get(str(v), 0) + 1  # ambiguous: credited to neither (fail-safe)
        once_keys = [d.get("key") or "" for d in force if d.get("status") == "once"]
        used = {}
        for d in force:
            v = vals.get(d["id"])
            if v is None or d.get("status") == "once":
                continue                        # a one-off is right for its run by definition and never carries
            if any(ev.same_key(d.get("key") or "", k) for k in once_keys):
                continue                        # the study value this run's one-off replaced
            var = _variable(d.get("key") or "", profile)       # a derived value's own name, not its base's
            in_args = counts.get(str(v), 0) == 1 and _token(str(v)).search(r["args_key"]) is not None
            if in_args or (var and set(deps.get(var, [])) & set(r["values"])):
                used[d["id"]] = {"key": d.get("key"), "value": str(v), "unit": d.get("computed_unit")
                                 if d["kind"] == "derived" else d.get("unit"), "in_args": in_args}
        r["used_detail"] = used
        r["used"] = [f"{u['key']}={u['value']}" for u in used.values()]

    def find_rerun(r_target, args_key, swap, after_turn, receipts):
        if not swap or not any(_token(o).search(args_key) for o in swap):
            return None                         # a run whose command never held the value cannot prove a re-run
        want = _swap_all(args_key, {o: n for o, n in swap.items() if _token(o).search(args_key)})
        return next((x["id"] for x in receipts if x["ok"] and x["target"] == r_target and x["turn"] >= after_turn
                     and x["args_key"] == want), None)

    for r in R["receipts"]:
        if not r["ok"]:
            continue
        for did, u in r["used_detail"].items():
            d = by_id[did]
            now = current_of(d.get("key") or "")
            if now is None or str(now) == u["value"]:
                continue                        # (a derived value can be "current" yet have a new number)
            newest = d
            while newest.get("superseded_by") in by_id and newest["status"] == "superseded":
                newest = by_id[newest["superseded_by"]]
            swap = {u2["value"]: str(current_of(u2["key"] or "")) for u2 in r["used_detail"].values()
                    if current_of(u2["key"] or "") is not None and str(current_of(u2["key"] or "")) != u2["value"]
                    and u2["in_args"]}
            rerun = find_rerun(r["target"], r["args_key"], swap, d.get("superseded_turn") or 0, R["receipts"])
            R["stale"].append({"receipt": r["id"], "decision": did, "key": d.get("key"), "old": u["value"],
                               "unit": u["unit"], "new": str(now), "new_decision": newest.get("id"), "rerun": rerun,
                               "why": f"old value {u['value']} in its arguments" if u["in_args"] else
                               "its KI variable influences a result of this run"})
            break                               # one stale line per run

    # runs from earlier sessions: the same test on what they carried (used values + arguments)
    for r in R["earlier_runs"]:
        if not r.get("ok") or r.get("rerun"):  # failed, or already re-run in its own session
            r["stale"] = None if r.get("rerun") else r.get("stale")
            continue
        made = [m for m in r.get("made_with") or [] if isinstance(m, str) and "=" in m]
        changed = [(k, v, current_of(k)) for k, v in (m.split("=", 1) for m in made)
                   if current_of(k) is not None and str(current_of(k)) != v]
        if not changed:
            r["stale"] = None                   # every value it used is current again
            continue
        swap = {v: str(n) for _, v, n in changed}
        rerun = find_rerun(r.get("target"), r.get("args_key") or "", swap, 0, R["receipts"]) \
            if r.get("args_key") else None
        r["rerun_found"] = rerun
        r["stale"] = (f"made with {', '.join(f'{k} = {v}' for k, v, _ in changed)}; now "
                      f"{', '.join(f'{k} = {n}' for k, _, n in changed)}"
                      + (f"; re-run in this session as {rerun}" if rerun else
                         " (an earlier-session run: re-run before using it as current)"))

    # ---- open choices: profile choices the user has not settled
    settled = " ".join(d.get("key") or "" for d in R["decisions"] if d["status"] == "current")
    chosen = {f.get("choice_of") for f in R["found"] if f["status"] == "current" and f.get("choice_of")}
    for name in profile.get("open_choices") or []:
        var = next((v for v in profile.get("tracked_vars") or [] if v.get("name") == name), {})
        words = set(re.findall(r"[a-z]{4,}", f"{name} {var.get('label', '')}".lower()))
        if name not in chosen and not any(w in settled for w in words):
            R["open_choices"].append({"name": name, "label": var.get("label")})

    R["status"] = {"stage": current_stage, "last_run": last_run, "stages_done": stages_done, "approved_turns": approved_turns,
                   "plans": plans, "turns": max([e["turn"] for e in events] or [0])}
    return R


#: which decision kinds may replace which
_FAMILY = {"value": ("value", "choice"), "choice": ("choice", "value"), "rule": ("rule",),
           "derived": ("derived",), "mention": ()}


def open_failures(R: dict) -> list[dict]:
    return [f for f in R["failures"] if f["open"]]
