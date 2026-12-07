"""The memory note: a fixed template filled from the records by code (HANDOFF section 5.4).

Only the last section ("Earlier reasoning") may come from an LLM, and verify.py removes any of its
sentences that carry a number no record or source text holds.
"""

from __future__ import annotations

import re

from . import events as ev
from . import ledgers as lg

MAX_RECEIPTS = 25
MAX_TRIALS = 5
MAX_FILES = 15
MAX_FOUND = 30

HEAD = ("## KI MEMORY NOTE\nBuilt by code from this chat's run records; the full raw history is "
        "archived. Decisions below are the user's and stay in force until the user changes them.")


def pinned_fact(f: dict, R: dict) -> bool:
    """A found fact the note must always show: the base of a derived decision, or a KI choice."""
    return bool(f.get("choice_of")) or any(d.get("computed_from") == f["id"] for d in R["decisions"])


def _rule(d: dict) -> str:
    f, a = lg._num(d.get("factor")), lg._num(d.get("add"))
    return (f"{f:g} x {d.get('base')}" if d.get("op") == "*" and f is not None
            else f"{d.get('base')} {a:+g}" if a is not None else f"from {d.get('base')}")


#: per-run names, not settings: a new scenario or output folder each turn is no "replaced value"
_PER_RUN = re.compile(r"\b(scenarios?|outputs?|folders?|directory|directories|paths?|files?|runs?)\b", re.I)


def replaced_items(R: dict) -> list[dict]:
    """What the user replaced or ruled out, as {key, old, new} (new None: ruled out), for the warning next to
    old reports: settings only (not a scenario name or an output folder), a derived decision by its rule and
    its old values."""
    by_id = {d["id"]: d for d in R["decisions"]}
    out = []
    for d in R["decisions"]:
        key = d.get("key") or "value"
        if d["kind"] == "derived":
            if d["status"] == "current":
                for w in d.get("was") or []:      # an old value of a rule whose input changed ("96 (from D1)")
                    out.append({"key": key, "old": f"{w.split(' (')[0]} {d.get('computed_unit') or ''}".rstrip(),
                                "new": _val(d) if d.get("computed") else None})
            elif d["status"] == "superseded":
                new = by_id.get(d.get("superseded_by") or "")
                out.append({"key": key, "old": _rule(d) + (f" = {_val(d)}" if d.get("computed") else ""),
                            "new": (_rule(new) + (f" = {_val(new)}" if new.get("computed") else ""))
                            if new and new["kind"] == "derived" else None})
            continue
        v0 = str(d.get("value") or "")
        if _PER_RUN.search(key) or "/" in v0 or " " in v0.strip() or len(v0) > 24:
            continue                            # a setting is a number, a date or a code, not a phrase
        new = by_id.get(d.get("superseded_by") or "")
        if d["status"] == "superseded" and new and new["kind"] != "mention":
            out.append({"key": key, "old": _val(d), "new": _val(new)})
        elif d["status"] == "superseded" or (d["kind"] == "mention" and d.get("excluded")):
            out.append({"key": key, "old": _val(d), "new": None})
    return out


def _amount(text: str):
    """(number, unit words) of a shown value ("120 kg N/ha" -> (120.0, "kg n/ha")), or None."""
    m = re.match(r"\s*(-?\d+(?:\.\d+)?)\s*(.*)$", str(text or ""))
    return (float(m.group(1)), ev.norm_unit(m.group(2), loose=True) if m.group(2).strip() else "") if m else None


def _same_shown(a: str, b: str, strict: bool = False) -> bool:
    """Two shown values are the same: the same text, or the same number with a fitting unit (120 kg N/ha is
    120.0 kg N/ha and 120 kg/ha)."""
    if str(a).strip().lower() == str(b).strip().lower():
        return True
    x, y = _amount(a), _amount(b)
    if not (x and y) or x[0] != y[0]:
        return False
    ua, ub = re.sub(r"^\s*-?\d+(?:\.\d+)?\s*", "", str(a)), re.sub(r"^\s*-?\d+(?:\.\d+)?\s*", "", str(b))
    if ua and ub and (lg._different_elements(ua, ub) or (strict and bool(lg._elements(ua)) != bool(lg._elements(ub)))):
        return False        # 96 kg N/ha is never 96 kg P/ha; across names (strict), nor 120 kg/ha of yield
    if strict and bool(ua.strip()) != bool(ub.strip()):
        return False        # across names, "96 kg N/ha" is not a bare "ensemble count 96"
    return not x[1] or not y[1] or x[1] == y[1] or lg._repeat_unit(x[1], y[1]) \
        or set(x[1].replace("/", " ").split()) <= set(y[1].replace("/", " ").split()) \
        or set(y[1].replace("/", " ").split()) <= set(x[1].replace("/", " ").split())


def replaced_lines(R: dict, items: list) -> list[str]:
    """The items as text, never one whose old value is in force again for that quantity (120 -> 150 -> 120, also
    written 120.0 or 120 kg/ha, under the same or an equivalent name, also when carried), a ruled-out value that is
    in force again under any name, a rule that is in force again, "96 -> 96" or "None"."""
    cur = [d for d in R["decisions"] if d["status"] == "current" and d["kind"] in ("value", "choice", "derived")]
    rules = [d for d in R["decisions"] if d["status"] == "current" and d["kind"] == "derived"]
    out = []
    for it in items:
        if not (isinstance(it, dict) and isinstance(it.get("key"), str) and isinstance(it.get("old"), str)):
            continue
        key, old, new = it["key"], it["old"], it.get("new")
        old_v = old.split(" = ")[-1]
        if old in ("None", "") or (new is not None and _same_shown(old_v, str(new).split(" = ")[-1])
                                   and old.split(" = ")[0] == str(new).split(" = ")[0]):
            continue
        same_q = [d for d in cur if ev.same_key(d.get("key") or "", key) or d.get("key") == key]
        if any(_same_shown(old_v, _val(d)) for d in same_q) or (new is None and any(
                _same_shown(old_v, _val(d), strict=True) for d in cur if d not in same_q)):
            continue                            # in force again (a ruled-out value: under any name, same unit)
        if " x " in old or re.search(r" [+-]\d", old):
            if any(old.split(" = ")[0] == _rule(d) for d in rules if ev.same_key(d.get("key") or "", key)
                   or d.get("key") == key):
                continue                        # the old rule is the rule again
        name = "" if _amount(key) is not None or key.strip().lower() in ("kg n/ha", "kg/ha", "value") else f"{key} "
        out.append(f"{name}{old} -> {new}" if new else f"{name}{old} (ruled out)")
    return list(dict.fromkeys(out))


def replaced_values(R: dict) -> list[str]:
    return replaced_lines(R, replaced_items(R))


def _val(d: dict) -> str:
    v = d.get("value") if d["kind"] != "derived" else d.get("computed")
    u = d.get("unit") if d["kind"] != "derived" else d.get("computed_unit")
    return f"{v} {u}".strip() if u else str(v)


def _decision_line(d: dict, R: dict, recheck: bool = True) -> str:
    cat = f"[{d['category']}] " if d.get("category") else ""
    if d["kind"] == "derived":
        f, a = lg._num(d.get("factor")), lg._num(d.get("add"))
        how = (f"{f:g} x {d['base']}" if d.get("op") == "*" and f is not None
               else f"{d['base']} {a:+g}" if a is not None else f"from {d.get('base')}")
        src = (f"found fact {d['computed_from']}" if str(d.get("computed_from", "")).startswith("F")
               else f"current {d.get('computed_from')}")
        cur = f" = {_val(d)} (from {src})" if d.get("computed") else \
            (" (its input is not set by the user: use the value you found in the data (your own reports below, "
             "if any) or ask; do not guess)")
        olds = [w for w in d.get("was") or [] if lg._num(w.split(" (")[0]) != lg._num(d.get("computed"))]
        was = f"; NOT the earlier {', '.join(olds)}" if olds and recheck else ""
        return f"- {d['id']} {cat}{d['key']} = {how}{cur}{was} (turn {d['turn']})"
    if d["kind"] == "rule":
        return f"- {d['id']} RULE {cat}{d['key']}: {d['op']} {_val(d)} (turn {d['turn']})"
    rep = ""
    if d.get("replaces"):
        old = next((x for x in R["decisions"] if x["id"] == d["replaces"]), None)
        if old:
            rep = f"; replaces {old['id']} = {_val(old)} (turn {old['turn']}), which is no longer valid"
    return f"- {d['id']} {cat}{d['key']} = {_val(d)} (user, turn {d['turn']}{rep})"


USER_WORDS_EACH = 1500
#: the server run gate's own phrases (gate_simulation_start.py TRIGGER_PHRASES): it lowercases the text and
#: looks for any of them ANYWHERE, so they are matched as substrings, with any run of spaces
GATE_PHRASES = ("start simulation", "start the simulation", "begin simulation", "begin the simulation",
                "run the simulation", "开始模拟", "开始仿真", "开始计算")
_PHRASES = "(?:" + "|".join(r"\s+".join(map(re.escape, p.split())) for p in GATE_PHRASES) + ")"
_GATE = re.compile(rf"«\s*{_PHRASES}\s*»|{_PHRASES}", re.I)


def clip_words(w: str) -> str:
    w = w.strip()
    if len(w) > USER_WORDS_EACH:
        w = w[:USER_WORDS_EACH * 2 // 3] + " [...] " + w[-USER_WORDS_EACH // 3:]
    return w


def no_gate_phrase(text: str) -> str:
    """The server's run gate reads «start simulation» (and its other phrases) from the chat: quoted user
    words or agent reports in a note (which the runners paste into a NEW chat) must never carry one, or they
    would approve a run."""
    return _GATE.sub("[run approval]", text)


USER_WORDS_ALL = 16000
REPORT_EACH, REPORTS_ALL = 3000, 12000
REPORTS_CARRY = REPORTS_ALL                    # what a session break carries; the next session keeps it whole
REPORTS_OWN_MIN = REPORTS_ALL // 2             # and adds at least this much of its own reports


_FACT = re.compile(r"\d[\d.,:/-]*\d|\d|\b[A-Z][A-Za-z]*\d[\w-]*")
#: a fact that names something (a date, a code), weighed above a plain number when reports are dropped
_KEY_TOKEN = re.compile(r"\d{4}-\d{2}-\d{2}|[A-Z]{2,}[A-Za-z]*\d{2,}[\w-]*")      # not a run id like R4
_FILE = re.compile(r"\b[\w-]+\.[A-Za-z]{2,4}\b")                                  # KBSX3101.MZX, UMKB3101.WTH
#: a line that names a fact, not a table row: a date, a code, a unit
_KEY_FACT = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b[A-Z]{2,}\d[\w-]*|\bkg\b|/ha\b|\btotal\b", re.I)


def clip_report(w: str, size: int | None = None) -> str:
    """A long report cut to `size` characters by keeping, in order, its lines that hold numbers or codes
    (the table rows with the facts) before the others."""
    size = size or REPORT_EACH
    w = w.strip()
    if len(w) <= size:
        return w
    lines = []
    for line in w.splitlines():                 # a very long line (a report in one paragraph) is cut in pieces
        while len(line) > 400:
            cut = line.rfind(" ", 200, 400)
            cut = cut if cut > 0 else 400
            lines.append(line[:cut])
            line = line[cut:]
        lines.append(line)
    shape = [re.sub(r"\d+(\.\d+)?", "0", re.sub(r"[A-Za-z]+", "a", ln)).strip() for ln in lines]
    in_table = [False] * len(lines)              # a run of more than 10 lines of one shape (or "|" rows): a table
    k = 0
    while k < len(lines):
        j = k
        while j + 1 < len(lines) and (shape[j + 1] == shape[k] or (lines[k].lstrip().startswith("|")
                                                                   and lines[j + 1].lstrip().startswith("|"))):
            j += 1
        if j - k + 1 > 10 and sum(1 for x in range(k, j + 1) if _FACT.search(lines[x])) > 10:   # a header row too
            for x in range(k, j + 1):
                in_table[x] = True
        k = j + 1

    def rank_of(k: int) -> int:                 # fact lines first, long table rows next, prose last
        n = len(_FACT.findall(lines[k]))
        if n and not in_table[k] and (n <= 3 or _KEY_FACT.search(lines[k])):
            return 0
        return 1 if n else 2
    keep, used = set(), 0
    for r in (0, 1, 2):
        for k, line in enumerate(lines):
            if k not in keep and rank_of(k) == r and used + len(line) + 8 <= size:   # 8: room for a "[...]" mark
                keep.add(k)
                used += len(line) + 8
    out, gap = [], False
    for k, line in enumerate(lines):
        if k in keep:
            out.append(line)
            gap = False
        elif not gap:
            out.append("[...]")
            gap = True
    return "\n".join(out)


def used_facts_of(raw: list[dict]) -> set:
    """Facts (numbers, dates, codes) the agent put in its tool calls: arguments and the files it wrote."""
    out = set()
    for m in raw:
        for c in m.get("tool_calls") or [] if m.get("role") == "assistant" else []:
            out |= set(_FACT.findall(str((c.get("function") or {}).get("arguments") or "")))
    return out


def cap_reports(reports: list, total: int | None = None, used: set | None = None) -> list:
    """Reports within `total` characters: the newest always stays; otherwise the report dropped first is
    the one with the fewest facts of its own (that no other kept report holds), counting first the dates and
    codes (2011-05-09, DKC52-59, IB1068), then the facts the agent USED in its tool calls or files (`used`),
    then any number."""
    total = total or REPORTS_ALL
    used = used or set()
    reps = list(reports)

    def size(r):
        return sum(len(x[1]) + len(x[0]) + 4 for x in r)
    while size(reps) > total and len(reps) > 1:
        facts = [set(_FACT.findall(x[1])) for x in reps]
        files = [" ".join(_FILE.findall(x[1])) for x in reps]

        def unique(i):
            others = set().union(*(f for j, f in enumerate(facts) if j != i))
            own = facts[i] - others
            return (sum(1 for x in own if _KEY_TOKEN.fullmatch(x) and x not in files[i]), len(own & used), len(own),
                    -len(reps[i][1]))           # on a tie the bigger report goes first
        drop = min(range(len(reps) - 1), key=lambda i: (*unique(i), i))
        reps.pop(drop)
    return reps


def render(R: dict, profile: dict, summary: str = "", *, stale: bool = True, carry: bool = False,
           user_words: list[tuple[str, str]] | None = None,
           reports: list[tuple[str, str]] | None = None, replaced: list[dict] | None = None,
           used_facts: set | None = None) -> str:
    """The note text. `stale=False` leaves out derived-value rechecks, stale results and rule
    conflicts (the 'records only' ablation). `carry=True`: the copy carried to a new session (no
    one-off exceptions). `user_words`: (label, words) of every user message the view no longer shows,
    kept word for word (site, years, folders: things the decision rules do not record). `reports`: (label, text)
    of the agent's own final reports of earlier turns, word for word (the facts it found in the data)."""
    out = [HEAD, f"Model: {profile.get('model')} · stage: {R['status'].get('stage') or '-'} · "
                 f"last run: {R['status'].get('last_run') or '-'} · turn {R['status'].get('turns')}"]

    cur = [d for d in R["decisions"] if d["status"] == "current"]
    if cur:
        out.append("### Decisions in force")
        out += [_decision_line(d, R, recheck=stale) for d in cur]
    once = [d for d in R["decisions"] if d["status"] == "once"] if not carry else []
    if once:
        out.append("### One-off exceptions (applied only to the run they were given for; never carry over)")
        out += [f"- {d['id']} {d['key']} = {_val(d)} (turn {d['turn']}: \"{d['evidence'][:120]}\")" for d in once]
    mention = [d for d in R["decisions"] if d["status"] == "mention"]
    if mention:
        out.append("### Mentioned only (NOT decisions; do not use)")
        out += [f"- {d['id']} {_val(d)} (turn {d['turn']})" for d in mention]
    allf = [f for f in R.get("found") or [] if f["status"] == "current"]
    pinned = [f for f in allf if pinned_fact(f, R)]
    found = [f for f in allf if f in pinned or f in [g for g in allf if g not in pinned][-MAX_FOUND:]]
    if found:
        out.append("### Facts the agent found in the data (checked against the tool outputs; use them; "
                   "the user's words win)")
        for f in found:
            v = f"{f['value']} {f['unit']}".strip() if f.get("unit") else str(f["value"])
            how = f" = {' + '.join(map(str, f['parts']))}" if f.get("parts") else ""
            seen = f", seen in {f['source']}" if f.get("source") else ""
            mine = "; the agent's choice: keep it unless the user changes it" if f.get("choice") else ""
            out.append(f"- {f['id']} {f['key']} = {v}{how} (turn {f.get('turn')}{seen}{mine})")
    differ = [f for f in R.get("found") or [] if f["status"] == "disagree"][-MAX_FOUND:]
    if differ:
        out.append("### Found facts that disagree (the agent reported different values: check the data again "
                   "before using any of them)")
        out += [f"- {f['id']} {f['key']} = {f['value']}" + (f" {f['unit']}" if f.get("unit") else "")
                + f" (turn {f.get('turn')}" + (f", seen in {f['source']}" if f.get("source") else "") + ")"
                for f in differ]
    if R["open_choices"]:
        out.append("### Unresolved choices (the KI leaves these open and the user has not set them: keep the one "
                   "you already chose and ran (your own reports below, if any); otherwise ask, do not choose silently)")
        out += [f"- {c['name']} ({c.get('label') or ''})" for c in R["open_choices"]]
    if stale and R["conflicts"]:
        out.append("### Rule conflicts (a value breaks a user rule: do not run it as is)")
        out += [f"- {c['decision']} = {c['value']} {c.get('unit') or ''} breaks {c['rule']} ({c['op']} {c['limit']})"
                for c in R["conflicts"]]
    if stale and R["stale"]:
        out.append("### Stale results (made before a decision changed: re-run before using as current)")
        for s in R["stale"]:
            again = f"; re-run as {s['rerun']}" if s.get("rerun") else "; not re-run yet"
            out.append(f"- {s['receipt']} used {s.get('key')} = {s['old']} {s.get('unit') or ''}".rstrip()
                       + f", now {s.get('new')} ({s['new_decision']}){again}")

    st = R["status"]
    lines = []
    if st.get("stages_done"):
        lines.append(f"- stages with a clean run: {', '.join(st['stages_done'])}")
    if st.get("plans"):
        lines.append(f"- plan written at turn {st['plans'][-1]['turn']}")
    if st.get("approved_turns"):
        lines.append(f"- runs approved by the user at turns {', '.join(map(str, st['approved_turns']))}")
    for c in R["checks"][-6:]:
        lines.append(f"- {c['tool']} {c['verdict']} (turn {c['turn']}"
                     + (f", stage {c['stage']}: {c.get('status')}" if c.get("stage") else "") + ")")
    if lines:
        out.append("### Status")
        out += lines

    opened = lg.open_failures(R)
    if opened:
        out.append("### Open failures")
        for f in opened:
            loop = (" — LOOP: the same failure came back after "
                    f"{len(f['attempts'])} tries; stop repeating, change the approach or ask") if f.get("loop") else ""
            out.append(f"- {f['id']} [{f['root_cause']}] {f['target']}: {f['first']} "
                       f"(since turn {f['opened_turn']}, {len(f['attempts'])} tries){loop}")
    closed = [f for f in R["failures"] if not f["open"]]
    if closed:
        out.append("### Fixed failures")
        out += [f"- {f['id']} [{f['root_cause']}] {f['target']}: fixed by {f['closed_by']} (turn {f['closed_turn']})"
                for f in closed]

    if R["receipts"]:
        out.append("### Run receipts (exact values from the tool outputs)")
        rs = R["receipts"][-MAX_RECEIPTS:]
        if len(R["receipts"]) > len(rs):
            out.append(f"- ({len(R['receipts']) - len(rs)} earlier receipts not listed)")
        for r in rs:
            vals = ", ".join(f"{k}={v['value']}" + (f" {v['unit']}" if v.get("unit") else "")
                             for k, v in r["values"].items())
            ok = {True: "OK", False: "FAILED", None: "no status"}[r["ok"]]
            out.append(f"- {r['id']} turn {r['turn']} {r['target'] or r['tool']} {ok}"
                       + (f" · {vals}" if vals else "")
                       + (f" · best params {r['best_params']}" if r.get("best_params") else "")
                       + f" · args {r['args'][:240]}")
    if R.get("earlier_runs"):
        out.append("### Runs from earlier sessions (exact values carried over; their files are in the workspace)")
        for r in R["earlier_runs"][-MAX_RECEIPTS:]:
            vals = ", ".join(f"{k}={v.get('value')}" + (f" {v['unit']}" if v.get("unit") else "")
                             for k, v in (r.get("values") if isinstance(r.get("values"), dict) else {}).items()
                             if isinstance(v, dict))
            ok = {True: "OK", False: "FAILED"}.get(r.get("ok") if isinstance(r.get("ok"), bool) else None, "no status")
            line = (f"- {r.get('id')} {r.get('target') or ''} {ok}" + (f" · output {r['out']}" if r.get("out") else "")
                    + (f" · {vals}" if vals else ""))
            if r.get("best_params"):
                line += f" · best params {r['best_params']}"
            if r.get("error"):
                line += f" · error: {r['error']}"
            if stale and r.get("rerun"):
                line += f" · re-run as {r['rerun']}"
            if stale and r.get("stale"):
                line += f" · STALE: {r['stale']}"
            out.append(line)
    if R["trials"]:
        ok = [t for t in R["trials"] if t["ok"] and t["metrics"]]
        out.append(f"### Calibration trials ({len(R['trials'])} run, {len(ok)} with metrics)")
        key = next(iter(ok[0]["metrics"]), None) if ok else None

        higher_better = str(key).lower() in ("nse", "kge", "r", "r2", "pearson_r", "kge_2012", "ioa", "d")

        def score(t):
            v = lg._num(t["metrics"].get(key))
            if v is None:
                return float("inf")
            return -v if higher_better else abs(v)
        if key:
            best = sorted(ok, key=score)[:MAX_TRIALS]
            for t in best:
                out.append(f"- {t['id']} ({t['receipt']}, split {t['split']}): "
                           + ", ".join(f"{k}={v}" for k, v in t["metrics"].items())
                           + (f" · params {t['params']}" if t.get("params") else ""))
    if R["files"]:
        out.append("### Files the agent wrote")
        seen = []
        for f in reversed(R["files"]):
            if f["path"] not in seen:
                seen.append(f["path"])
        out += [f"- {p}" for p in reversed(seen[:MAX_FILES])]
    if R["reads"]:
        out.append("### Files read (shortened after use; read again if needed)")
        seen = {}
        for r in R["reads"]:
            seen[r.get("target") or r["tool"]] = r
        for t, r in list(seen.items())[-MAX_FILES:]:
            out.append(f"- {r['tool']} {t} (turn {r['turn']})")
    if R.get("searches"):                       # 0.3 read handling: searches listed apart from file reads
        out.append("### Searches and inspections")
        out += [f"- {x['tool']} {x.get('target') or ''} (turn {x['turn']})" for x in R["searches"][-10:]]
    if user_words:
        out.append("### The user's own words (earlier messages, word for word)")
        lines, used = [], 0
        for label, words in user_words:
            w = no_gate_phrase(clip_words(words))
            lines.append(f"- {label}: {w}")
            used += len(lines[-1])
        while used > USER_WORDS_ALL and len(lines) > 2:     # keep the first (the study set-up) and the newest
            used -= len(lines.pop(1))
        out += lines
    if reports:
        out.append("### Your own reports to the user (earlier turns, word for word: what you found in the data and "
                   "chose; the user's words and the decisions above win over them, and older reports may hold values "
                   "the user has changed since)")
        gone = replaced_lines(R, [*(replaced or []), *replaced_items(R)])
        if gone:
            out.append("Values in these reports that the user has replaced or ruled out since (do NOT use them for "
                       "that quantity): " + "; ".join(list(dict.fromkeys(gone))[-12:]))
        # reports carried from earlier sessions were chosen at the break (with that session's knowledge) and
        # stay as they are; this session's reports share the rest of the budget
        old_s = [(lb, w) for lb, w in reports if lb.startswith(("session ", "earlier session"))]
        own = [(lb, clip_report(w)) for lb, w in reports if (lb, w) not in old_s]
        room = max(REPORTS_ALL - sum(len(lb) + len(w) + 4 for lb, w in old_s), REPORTS_OWN_MIN)
        out += [f"- {label}: {words}" for label, words in old_s + cap_reports(own, total=room, used=used_facts)]
    if summary.strip():
        out.append("### Earlier reasoning (summary; numbers checked against the records)")
        out.append(summary.strip())
    return no_gate_phrase("\n".join(out))
