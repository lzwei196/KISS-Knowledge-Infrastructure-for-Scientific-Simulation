"""Event classifier: raw OpenAI-wire messages -> typed events (HANDOFF section 5.1).

Order: tool name -> regex (the KI's triplet patterns + generic failure text) -> decision rules on
the user's own words. Pure functions of the messages and the profile: the same history always
gives the same events, so the records can be rebuilt from the raw history at any time.
"""

from __future__ import annotations

import hashlib
import json
import re
from functools import lru_cache

from . import taxonomy as tx

RETRY_NOTE = "Your previous response printed internal tool-call markup"
START_PHRASE = re.compile(r"«\s*start simulation\s*»|\bstart simulation\b", re.I)


def text_of(m: dict) -> str:
    c = m.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "\n".join(str(p.get("text", "")) if isinstance(p, dict) else str(p) for p in c)
    return ""


def user_words(m: dict) -> str:
    """The user's own words: the web server wraps them in its instructions and keeps the bare
    text in `user_text`; without it the whole message is the user's."""
    return m["user_text"] if isinstance(m.get("user_text"), str) else text_of(m)


def _common_prefix(a: str, b: str) -> int:
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def user_words_all(messages: list[dict]) -> dict[int, str | None]:
    """The user's own words for every real user message, by index. A message without `user_text`
    (the CURRENT turn: the agent adds the field only when the turn is saved; or an old log) loses the
    server wrapper it shares with another user message (cut back to a paragraph break). When there is
    no such message the words cannot be told apart from the server's text: None (no decisions and no
    approval are read from it; the message itself stays in the view whole)."""
    idx = [i for i, m in enumerate(messages) if is_real_user(m)]
    texts = {i: text_of(messages[i]) for i in idx}
    out = {}
    for i in idx:
        m = messages[i]
        if isinstance(m.get("user_text"), str):
            out[i] = m["user_text"]
            continue
        t = texts[i]
        cut = max([_common_prefix(t, texts[j]) for j in idx if j != i] or [0])
        if cut > 200:
            brk = t.rfind("\n\n", 0, cut + 1)
            rest = t[brk + 2 if brk >= 0 else cut:].strip()
            # the wrapper can change mid-way (e.g. its flow-state line): what is left must not still
            # carry server section headers, or it is not the user's words
            heads = [h.group(0) for h in _SERVER_HEAD.finditer(rest)]
            out[i] = None if any(h in texts[j] for h in heads for j in idx if j != i) else rest
        elif not t.lstrip().startswith("["):
            out[i] = t                          # no server wrapper at all
        else:
            out[i] = None
    return out


_SERVER_HEAD = re.compile(r"^\[[A-Z][A-Z0-9 _/—–:-]{3,}", re.M)


def is_real_user(m: dict) -> bool:
    return m.get("role") == "user" and not text_of(m).startswith(RETRY_NOTE)


def args_of(call: dict) -> dict:
    raw = (call.get("function") or {}).get("arguments")
    if isinstance(raw, dict):
        return raw
    try:
        v = json.loads(raw or "{}")
        return v if isinstance(v, dict) else {"_raw": v}
    except (TypeError, ValueError):
        return {"_raw": str(raw)}


def short_hash(obj) -> str:
    return hashlib.sha1(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:10]


# ----------------------------------------------------------------------------- profile helpers


@lru_cache(maxsize=64)
def _compiled(patterns_json: str):
    out = []
    for p in json.loads(patterns_json):
        if p.get("regex"):
            try:
                out.append((p, re.compile(p["regex"], re.M)))
            except re.error:
                pass
    return out


def failure_regexes(profile: dict):
    return _compiled(json.dumps(profile.get("failure_patterns") or [], sort_keys=True))


def operator_info(profile: dict, tool_path: str) -> dict:
    tp = str(tool_path or "").lstrip("./")
    for o in profile.get("operators") or []:
        if o.get("path") == tp or tp.endswith("/" + str(o.get("path"))) or str(o.get("path")).endswith(tp):
            return o
    return {"path": tp, "stage": None, "function": tx.operator_function(None, tp)}


def stage_index(profile: dict, stage: str | None) -> int | None:
    stages = profile.get("stages") or []
    if not stage:
        return None
    if stage in stages:
        return stages.index(stage)
    m = re.match(r"s(\d+)", str(stage))
    if m:
        for i, s in enumerate(stages):
            if s.startswith(f"s{m.group(1)}_"):
                return i
    return None


# ----------------------------------------------------------------------------- tool events

_EXIT = re.compile(r"^exit_code=(-?\d+)", re.M)
_SUCCESS_JSON = re.compile(r"\"success\":\s*(true|false)")
_OK_STATUS = ("ok", "done", "success", "succeeded", "completed", "complete", "finished")


def _top_json(output: str):
    """The output's own JSON object, when the output IS one (it starts with '{')."""
    t = output.lstrip()
    if not t.startswith("{"):
        return None
    try:
        return json.JSONDecoder().raw_decode(t)[0]
    except ValueError:
        return None


_STATUS_JSON = re.compile(r"\"status\":\s*\"(ok|done|success|succeeded|completed|finished|failed|error|"
                          r"failure|crashed|timeout|aborted)\"", re.I)
_ERR_JSON = re.compile(r"\"error\":\s*\"([^\"]{1,300})\"")


def tool_ok(name: str, output: str) -> bool | None:
    """True / False when the output says so; None when it does not say. The exit code line may come
    after a JSON header (run_calibration_trial puts its result first): the first one anywhere counts."""
    if output.startswith("ERROR:") or output.startswith("TIMEOUT after"):
        return False
    top = _top_json(output)
    if isinstance(top, dict) and isinstance(top.get("status"), str):
        # run_calibration: its own status word decides (ok / engine_error / failed / ...)
        return top["status"].lower() in _OK_STATUS
    sj = _SUCCESS_JSON.findall(output)
    if sj and sj[-1] == "false":
        return False
    m = _EXIT.search(output)
    if m:
        return m.group(1) == "0"
    if sj:
        return sj[-1] == "true"
    st = _STATUS_JSON.findall(output[:4000])
    if st:                                   # run_calibration: {"status": "failed", "reason": ..., ...}
        return st[0].lower() in ("ok", "done", "success", "succeeded", "completed", "finished")
    return None


#: The server's own refusals (the gate owns these; they are checks, not model failures). Same
#: wordings as the agent's context._REFUSAL_MARKS.
REFUSAL_MARKS = ("blocked by the server", "is not allowed in state", "cannot be used:",
                 "is not available here", "not available in the web chat",
                 "is not allowed by the server", "the server's tool rules could not be read",
                 "a server rule check failed", "accepts http(s) URLs only", "bad filename",
                 "download exceeds", "download took longer than")


def is_refusal(output: str) -> bool:
    return output.startswith("ERROR:") and any(m in output[:600] for m in REFUSAL_MARKS)


_HITS_CACHE: dict[tuple[str, str], list[dict]] = {}


def _patterns_key(profile: dict) -> str:
    return hashlib.sha1(json.dumps(profile.get("failure_patterns") or [], sort_keys=True).encode()).hexdigest()


def failure_hits(profile: dict, output: str) -> list[dict]:
    """KI triplet patterns first; one generic hit only when no triplet matched. Remembered per
    (profile, output): the history is append-only, so old outputs are not searched again."""
    key = (_patterns_key(profile), hashlib.sha1(output.encode("utf-8", "replace")).hexdigest())
    if key in _HITS_CACHE:
        return [dict(h) for h in _HITS_CACHE[key]]
    hits = _failure_hits(profile, output)
    if len(_HITS_CACHE) > 20000:
        _HITS_CACHE.clear()
    _HITS_CACHE[key] = hits
    return [dict(h) for h in hits]


def _failure_hits(profile: dict, output: str) -> list[dict]:
    hits = []
    for p, rx in failure_regexes(profile):
        m = rx.search(output)
        if m:
            hits.append({"pattern": p["id"], "root_cause": p.get("root_cause"), "stage": p.get("stage"),
                         "failure_domain": p.get("failure_domain"), "match": m.group(0)[:200]})
    if not hits:
        e = _ERR_JSON.search(output)
        g = tx.GENERIC_FAILURE.search(output)
        if e or g:
            line = e.group(1) if e else output[g.start():output.find("\n", g.start()) % (len(output) + 1)]
            # KISS rules were written for triplet prose; on live output only the error line is
            # classified (the lines around it carry warnings and paths that match unrelated rules)
            hits.append({"pattern": None, "root_cause": tx.root_cause_of_text(line), "stage": None,
                         "failure_domain": None, "match": line.strip()[:200]})
    return hits


def failure_key(hit: dict) -> str:
    if hit.get("pattern"):
        return hit["pattern"]
    return "generic:" + re.sub(r"\d+", "#", re.sub(r"/tmp/\S+|/\S+/", "<path>/", hit["match"]))[:120]


# ----------------------------------------------------------------------------- decisions in user words

_NUM = r"-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|-?\d+(?:\.\d+)?"
_UNIT = r"(?:%|°C|[A-Za-z°µ][\w°µ/²³.-]*)(?:\s+[A-Za-z]{1,3}/[\w²³]+)?"
_VALUE = re.compile(rf"(?<![\w/.-])(?P<num>{_NUM})(?:\s*(?P<unit>{_UNIT}))?")
_CODE_VALUE = re.compile(r"\b(?:[A-Z]{2,4}\d{3,8}|\d{4}-\d{2}-\d{2})\b")
_RULE = re.compile(r"\b(never (?:above|below|more than|less than|exceed)|not (?:above|below|more than|exceed)|"
                   r"(?:no )?(?:more|less|fewer) than|at (?:most|least)|maximum|minimum|max(?:imum)?\.?|"
                   r"min(?:imum)?\.?|cap(?:ped)? at|limit(?:ed)? to|(?:must|do|does|don't|should) not exceed|"
                   r"exceed(?:ing)?|up to)\b", re.I)
_ONCE = re.compile(r"\b(only (?:for|in) (?:this|that|the)\b[^.;,]{0,40}|(?:for|to) this \w+ only|"
                   r"this \w+ only|just (?:for|this) (?:once|run|scenario)|one-off|this time only)", re.I)
_MENTION = re.compile(r"\b(for your information|fyi|just so you know|(?:someone|colleague|they|people) mentioned|"
                      r"for reference only|for example|e\.g\.|such as|for instance)", re.I)
_DERIVED = re.compile(rf"(?P<k>{_NUM})\s*(?:x|×|\*|times)\s+(?:the\s+)?(?P<base>[a-zA-Z][\w' -]{{2,40}})"
                      rf"|(?P<pct>{_NUM})\s*%\s+of\s+(?:the\s+)?(?P<base2>[a-zA-Z][\w' -]{{2,40}})", re.I)
_INSTRUCTION = re.compile(r"\b(but|use|set|apply|keep|run|make|change|is now|go with)\b", re.I)
#: an ORDER to the agent, not a description ("use 150", "but use 150", "the rate is now 150"); "some studies
#: use IB0035" describes, it does not order
_ORDER = re.compile(r"^\s*(?:and\s+|so\s+|then\s+)?(?:please\s+)?(?:use|set|apply|keep|run|make|change|go with)\b"
                    r"|\bbut\b|\b(?:we|i|you)\s+(?:will|'ll|shall|should)\s+(?:now\s+)?(?:use|apply|set)\b"
                    r"|\blet'?s\s+(?:now\s+)?(?:use|apply|set)\b", re.I)
#: what ends a mention cue that comes AFTER the clause: only an order to the agent at the clause start
#: ("Use 120 ..., for your information" is an order; "The neighbour's rate is now 180, FYI" is not)
_ORDER_BACK = re.compile(r"^\s*(?:and\s+|so\s+|then\s+)?(?:please\s+)?(?:use|set|apply|keep|make|go with)\b"
                         r"|^\s*but\b", re.I)
_RULE_CUE = re.compile(r"\b(never|not|don'?t|exceed|above|below|under|over|at most|at least|no more|maximum|minimum)\b",
                       re.I)
#: a negation that rules a value OUT ("never use", "avoid", "don't apply", "cannot use", "not IB0035")
_NEGATION = re.compile(r"\b(never|don['’]?t|do not|does not|avoid|cannot|can['’]?t|can not|not|no longer|"
                       r"won['’]?t|shouldn['’]?t|mustn['’]?t|wouldn['’]?t|isn['’]?t|aren['’]?t)\b", re.I)
#: a negation that KEEPS a value ("do not change the 150 rate", "never change it")
_KEEP_NEG = re.compile(r"\b(?:never|don'?t|do not|does not|cannot|can'?t|not)\s+(?:\w+\s+)?(?:change|alter|modify|"
                       r"touch|replace|drop|lower|raise)\b", re.I)
#: a bound said with a verb or a negation ("don't go below 5 mm", "stay under 200 kg/ha", "never above")
_BOUND = re.compile(r"\b(?P<neg>never|don'?t|do not|must not|should not|cannot|can'?t|not)?\s*"
                    r"(?:go|be|stay|keep|fall|drop|remain)?\s*(?:it\s+)?(?P<dir>above|below|under|over)\s*$", re.I)
#: words after a value that reject it ("150 kg N/ha is wrong; don't use it")
_REJECT_AFTER = re.compile(r"^\W{0,3}(?:\w+\W+){0,3}?(?:is|are|was)\s+(?:wrong|incorrect|not right|not allowed|too high|too low)\b"
                           r"|^\W{0,3}(?:\w+\W+){0,3}?(?:must|should|may)\s+not\s+be\s+used\b"
                           r"|^[^,;]{0,30}[,;]?\s*(?:don'?t|do not|never)\s+use\s+(?:it|that|this)\b", re.I)
_CHANGES = re.compile(r"\b(now|instead|change[ds]?|correction|corrected|from now on|replace[ds]?|update[ds]?)\b", re.I)
#: a negation word at the END of a text ("we will not", "must not", "won't", "no longer") — the words
#: right before "use / set / apply" decide whether that order is negated
_NEG_TAIL = re.compile(r"(?:\b(?:never|avoid|not|no longer|cannot|can not|nor)|n['’]t|\bdont|\bwont|\bshouldnt)"
                       r"\s*(?:ever\s+)?(?:be\s+)?$", re.I)
#: a sentence that only asks, imagines or reports: its values are mentions, never decisions
_HYPOTHETICAL = re.compile(r"^\s*(?:what if|should we|shall we|could we|would it|maybe|perhaps|suppose|imagine|"
                           r"if we|do we|can we|is it)\b"
                           r"|\b(?:the|a|this|that|their|his|her) (?:paper|study|report|article|literature|neighbou?r|"
                           r"site report)\b[^.]{0,40}\b(?:used|uses|lists|listed|reports|reported|gave|found)\b"
                           r"|\b(?:last|previous|that) (?:year|season|study|time)\b[^.]{0,40}\b(?:was|were|used|had)\b",
                           re.I)
_INSTEAD_OF = re.compile(r"\b(?:instead of|rather than|replacing|in place of)\s*$", re.I)
_LABEL_WORDS = {"correction", "corrected", "note", "update", "updated", "fyi", "change", "changes", "new", "reminder"}
_SCENARIO_ONLY = re.compile(r"\s*(?:for|in) the [\w -]{2,30}? (?:scenario|run|case)\b", re.I)
_PLUS = re.compile(r"\b(plus|minus|\+|-)\s*$", re.I)
_STOP = {"the", "a", "an", "use", "using", "set", "is", "are", "be", "to", "of", "at", "now", "please",
         "change", "changed", "make", "it", "we", "our", "and", "with", "for", "keep", "so", "that",
         "this", "should", "will", "let", "lets", "let's", "i", "want", "then", "new", "value", "from",
         "into", "on", "in", "as", "by", "instead", "rather", "than", "go", "run", "always", "uses", "used",
         "may", "can", "must", "no", "not", "never", "more", "less", "most", "least", "apply", "applies",
         "plus", "minus", "same", "but", "every", "each", "all", "any", "only", "also", "time",
         # rule words are never part of a quantity's name
         "exceed", "exceeds", "exceeding", "above", "below", "over", "under", "beyond", "up", "least",
         "do", "does", "dont", "don't", "cannot", "can't", "avoid", "go", "stay", "remain", "says", "say",
         "forget", "fail", "remember", "won't", "wont"}
#: generic unit words; a profile adds its own units (kimem.events.unit_words)
UNIT_WORDS = {"kg", "g", "mg", "t", "ton", "tons", "tonnes", "mm", "cm", "m", "km", "ha", "ppm", "ppb",
              "%", "°c", "degc", "k", "mj", "w", "kw", "mw", "pa", "kpa", "hpa", "day", "days", "d", "h",
              "hr", "hours", "s", "min", "yr", "year", "years", "l", "ml", "m3", "plants", "seeds", "mol",
              "umol", "µmol", "gdd", "°", "deg", "degrees", "cumecs", "cms", "m2", "km2"}
_QUANTITY_WORD = re.compile(r"\b(rate|dose|date|depth|density|population|threshold|factor|nitrogen|"
                            r"level|amount|fraction|ratio|coefficient|number|count)\b\W*$", re.I)
#: rule keys that name only a limit, not a quantity ("the funder's hard limit")
LIMIT_WORDS = {"limit", "cap", "ceiling", "maximum", "minimum", "max", "min", "hard", "soft", "upper", "lower",
               "bound", "threshold"}


def unit_words(profile: dict | None) -> set[str]:
    words = set(UNIT_WORDS)
    for v in (profile or {}).get("tracked_vars") or []:
        for tok in re.split(r"[\s/]+", str(v.get("unit") or "").lower()):
            if tok and len(tok) <= 8 and not tok.isdigit():
                words.add(tok)
    return words


def is_unit(unit: str, units: set[str]) -> bool:
    """A unit when its first piece (split on space or '/') is a known unit word: 'kg/ha', 'MJ/m2/day'."""
    first = re.split(r"[\s/]+", unit.strip().lower(), 1)[0] if unit.strip() else ""
    return bool(first) and first in units


def norm_unit(unit: str | None, loose: bool = False) -> str:
    """Comparable unit text: lower case, 'per' -> '/', no spaces. The element letter ("kg N/ha") is kept:
    a nitrogen amount is not a yield. loose=True drops it (only to see that "120 kg N/ha" and
    "120 kg/ha" are the same statement said twice)."""
    u = (unit or "").lower().replace(" per ", "/")
    if loose:
        u = re.sub(r"(?<=[a-z0-9])\s+[npkc](?=\s*/)", "", u)
    return re.sub(r"\s+", "", u)


def _sentences(text: str) -> list[str]:
    # a sentence ends at . ! ? followed by a space (a decimal point never is) or at a line break
    return [x.rstrip(".!? ") for x in re.split(r"(?<=[.!?])\s+|\n", text) if x.strip(" .!?")]


def _clauses(sentence: str) -> list[str]:
    return [c for c in re.split(r";|,\s+(?=[a-zA-Z])", sentence) if c.strip()]


def _key(words: str) -> str:
    """A quantity's name: the content words before the value, after the last colon ("A correction from
    the co-op: the standard nitrogen rate is" -> "standard nitrogen rate"), at most six, so a leading
    qualifier stays ("recommended standard nitrogen rate" is not "standard nitrogen rate")."""
    if ":" in words and re.search(r"[A-Za-z]", words.rsplit(":", 1)[1]):
        words = words.rsplit(":", 1)[1]
    toks = [t.replace("'", "").replace("’", "") for t in re.findall(r"[A-Za-z][\w'’/-]*", words.lower())]
    toks = [t[:-1] if t.endswith("s") and len(t) > 3 and t[:-1] in ("funder", "owner", "user", "client") else t
            for t in toks if t not in _STOP]
    return " ".join(toks[-6:])


#: words that name WHO says a value, not WHICH quantity ("the co-op standard nitrogen rate" is the
#: standard nitrogen rate); any other extra word names a different quantity ("reduced nitrogen rate")
SOURCE_WORDS = {"co-op", "coop", "farm", "funder", "owner", "client", "user", "our", "my", "agreed", "official",
                "correct", "corrected", "updated", "actual", "current", "correction"}


def same_key(a: str, b: str) -> bool:
    """Two phrasings name the same quantity: equal, or one has all the other's words (>= 2) plus only
    source words ("standard nitrogen rate" / "co-op standard nitrogen rate"). "nitrogen rate" is not
    "standard nitrogen rate", "reduced nitrogen rate" is not "nitrogen rate", "soil" is not "soil depth"."""
    if not a or not b:
        return False
    if a == b:
        return True
    ta, tb = set(a.split()), set(b.split())
    small, big = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    return len(small) >= 2 and small <= big and (big - small) <= SOURCE_WORDS


#: nouns that every quantity name can carry: sharing one of them says nothing ("nitrogen rate" /
#: "seeding rate")
GENERIC_NOUNS = {"rate", "date", "level", "amount", "value", "depth", "total", "dose", "number", "count", "size"}


def shares_word(a: str, b: str) -> bool:
    """The keys share a content word that names a quantity (used only to tie a rule to a value of
    the same unit)."""
    skip = LIMIT_WORDS | SOURCE_WORDS | GENERIC_NOUNS
    wa = {w for w in (a or "").split() if w not in skip and len(w) > 2}
    wb = {w for w in (b or "").split() if w not in skip and len(w) > 2}
    return bool(wa & wb)


def _stems(text: str) -> set[str]:
    return {w[:5] for w in re.findall(r"[a-z][a-z-]+", text.lower()) if len(w) > 3 and w not in _STOP}


def _num_text(n: str) -> str:
    return n.replace(",", "")


_COUNTED = re.compile(r"\b(?:at most|at least|no more than|up to|maximum of|max(?:imum)?|never more than|"
                      r"not more than|fewer than|less than)\s+\d+\s+([A-Za-z][A-Za-z-]{2,})", re.I)


def decisions_in(text: str, units: set[str] | None = None) -> list[dict]:
    """Decisions stated in the user's words: values with units, codes, rules, one-off exceptions,
    derived values, and mentions (values named only as information: never adopted). A one-off or
    mention cue applies to its own sentence; a one-off cue in the NEXT sentence ("This planting date
    applies to this scenario only") applies when that sentence names the value's quantity. Each record
    keeps the clause it came from (the evidence)."""
    units = set(units or UNIT_WORDS)
    # a counted noun of a limit in this message is a unit for every value in it ("... 20 trials. At most 12 trials.")
    counted_nouns = {m.group(1).lower() for m in _COUNTED.finditer(text) if m.group(1).lower() not in _STOP} \
        | {u for u in units if u not in UNIT_WORDS and u.isalpha() and len(u) > 2}
    units |= counted_nouns
    out = []
    sents = _sentences(text)
    for si, sent in enumerate(sents):
        once_here = bool(_ONCE.search(sent)) or bool(_SCENARIO_ONLY.match(sent))
        nxt = sents[si + 1] if si + 1 < len(sents) else ""
        once_next = bool(_ONCE.search(nxt)) and bool(re.match(r"\s*(this|that|the)\b", nxt, re.I))
        clauses = _clauses(sent)

        subject = (re.match(r"\s*(?:this|that|the)\s+([\w -]{2,40}?)\s+(?:applies|apply|is|are|holds|only)\b",
                            nxt, re.I) or [None, ""])[1] or ""

        def scope_for(key: str, clause: str = "", value: str = "") -> str:
            if once_here:
                return "once"
            if not once_next:
                return "study"
            # the next sentence's cue names this value: the value itself (as a whole token), or its
            # subject ("This planting date ...") fits the value: a date for a "date", else a shared
            # word stem with the value's name or clause (planted ~ planting)
            if re.search(r"\bdate\b", subject, re.I):
                return "once" if value and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) else "study"
            return "once" if subject and _stems(f"{key} {clause}") & _stems(subject) else "study"

        # a mention cue marks its own clause and the clauses after it in the sentence ("A colleague
        # mentioned ... Denghai 605, or the generic IB0035 cultivar") until one gives an instruction or
        # a limit ("..., but use 150", "..., and never exceed 180"); a cue at the END of the sentence
        # ("... 180 kg N/ha, for your information only") marks the clauses before it the same way
        cue = [bool(_MENTION.search(c)) for c in clauses]
        stop = [bool(_ORDER.search(c) or _RULE_CUE.search(c)) and not cue[i] for i, c in enumerate(clauses)]
        stop_back = [bool(_ORDER_BACK.search(c) or _RULE_CUE.search(c)) and not cue[i] for i, c in enumerate(clauses)]
        marked = [False] * len(clauses)
        for i in range(len(clauses)):
            if cue[i]:
                marked[i] = True
                for j in range(i + 1, len(clauses)):
                    if stop[j]:
                        break
                    marked[j] = True
                for j in range(i - 1, -1, -1):
                    if stop_back[j]:
                        break
                    marked[j] = True
        hypothetical = sent.rstrip().endswith("?") or bool(_HYPOTHETICAL.search(sent))
        for ci, clause in enumerate(clauses):
            mention = marked[ci] or hypothetical
            changes = bool(_CHANGES.search(clause))
            lead = " ".join(clauses[:ci])                   # earlier clauses of the sentence (a name source)
            codes = list(_CODE_VALUE.finditer(clause))
            for m in codes:
                key = _key(clause[:m.start()]) or _key(lead) or "code"
                parts = re.split(r"\b(?:but|instead|use|set|go with)\b", clause[:m.start()], flags=re.I)
                pre = parts[-1]
                neg = (bool(_NEGATION.search(pre)) and not _KEEP_NEG.search(pre)) or \
                    (len(parts) > 1 and bool(_NEG_TAIL.search(parts[-2])))
                if _INSTEAD_OF.search(clause[:m.start()]) or hypothetical:
                    mention = True                      # "CN0001 instead of IB0035", "should we use CN0001?"
                out.append({"kind": "mention" if mention or neg else "choice", "key": key, "value": m.group(0),
                            "unit": None, "scope": scope_for(key, clause, m.group(0)), "changes": changes,
                            "excluded": neg, "evidence": clause.strip()[:300]})
            for m in _VALUE.finditer(clause):
                if any(c.start() <= m.start() < c.end() for c in codes):
                    continue
                num = _num_text(m.group("num"))
                unit = (m.group("unit") or "").strip()
                if not is_unit(unit, units):
                    unit = ""
                before = clause[:m.start()]
                d = _DERIVED.match(clause, m.start())
                if d:
                    base = d.group("base") or d.group("base2")
                    factor = float(_num_text(d.group("k"))) if d.group("k") else float(_num_text(d.group("pct"))) / 100
                    key = _key(before) or _key(base)
                    out.append({"kind": "derived", "op": "*", "factor": factor, "key": key, "base": _key(base),
                                "value": None, "unit": None, "scope": scope_for(key), "evidence": clause.strip()[:300]})
                    continue
                p = _PLUS.search(before)
                if p and unit:
                    sign = -1 if p.group(1).lower() in ("minus", "-") else 1
                    head = before[:p.start()]
                    # "[Correction:] the high-input scenario uses the standard nitrogen rate plus 50": the
                    # own name is before the verb, the base after it; a label before a colon is never a name
                    body = head.rsplit(":", 1)[1] if ":" in head else head
                    label = _key(head.rsplit(":", 1)[0]) if ":" in head else ""
                    verb = re.search(r"\b(?:uses|use|gets|get|is|are|=|takes|applies)\b", body, re.I)
                    if verb:
                        own, base = _key(body[:verb.start()]), _key(body[verb.end():])
                    else:
                        own, base = "", _key(body)
                    if not own and label:       # the label minus words like "correction", "note"
                        own = " ".join(w for w in label.split() if w not in _LABEL_WORDS)
                    out.append({"kind": "derived", "op": "+", "add": sign * float(num), "unit": unit,
                                "key": own or base + " +", "base": base, "value": None, "scope": scope_for(base),
                                "evidence": clause.strip()[:300]})
                    continue
                rm = list(_RULE.finditer(before[-40:]))
                rule = None
                counted = None
                bound = _BOUND.search(before)
                if rm:
                    w = rm[-1].group(0).lower()
                    rule = ">=" if any(x in w for x in ("below", "less", "fewer", "least", "min", "under")) else "<="
                    pre_w = before[:len(before) - len(before[-40:]) + rm[-1].start()]
                    if re.fullmatch(r"(more|less|fewer) than", w) and not re.search(r"\b(no|never|not|cannot)\b|n't\b", pre_w, re.I):
                        rule = "<=" if w.startswith(("less", "fewer")) else ">="    # bare "less than 25" = below 25
                elif bound and (bound.group("neg") or re.search(r"\b(go|be|stay|keep|fall|drop|remain)\s*(?:it\s+)?"
                                                               r"(above|below|under|over)\s*$", before, re.I)):
                    low = bound.group("dir").lower() in ("below", "under")
                    # "don't go below 5" = at least 5; "stay under 200" = at most 200
                    rule = (">=" if low else "<=") if bound.group("neg") else ("<=" if low else ">=")
                if rule and unit and unit.lower() in counted_nouns:
                    counted = unit.lower()          # "at most 12 trials": the counted noun names the rule
                if rule:
                    if not unit:                    # "at most 12 trials": the counted noun is the unit
                        noun = re.match(r"\s*([A-Za-z][A-Za-z-]{2,})", clause[m.end("num"):])
                        if noun and noun.group(1).lower() not in _STOP:
                            unit = noun.group(1)
                            counted = noun.group(1).lower()
                # the negation must GOVERN the value: within a few words before it, after the last colon /
                # change word ("Don't forget: the rate is now 150" is not a negation of 150), and not
                # "don't forget to" / "do not change"
                scope = re.split(r"[:;]|\b(?:is now|from now on|now|instead|but|correction)\b", before, flags=re.I)[-1]
                pre = re.split(r"\b(?:use|using|set|keep|apply|applying|go with)\b", scope, flags=re.I)
                negated_order = len(pre) > 1 and bool(_NEG_TAIL.search(pre[-2]))   # "we will not use", "won't use"
                neg_text = scope if negated_order else (pre[-1] if len(pre) > 1 else scope)
                neg_text = scope if negated_order else " ".join(neg_text.split()[-6:])
                if re.search(r"\b(?:don'?t|do not|never)\s+(?:forget|fail)\b", scope, re.I):
                    neg_text = ""
                nxt_c = clauses[ci + 1] if ci + 1 < len(clauses) else ""
                rejected = bool(_REJECT_AFTER.search(clause[m.end():])) or (
                    bool(re.match(r"\s*(?:so\s+|and\s+)?(?:don'?t|do not|never)\s+use\s+(?:it|this|that)\s*(?:value|rate|one)?\s*$",
                                  nxt_c, re.I)) and not re.search(r"\b(?:old|earlier|previous|former)\b", nxt_c, re.I))
                if not rule and (negated_order or (_NEGATION.search(neg_text) and not _KEEP_NEG.search(neg_text))
                                 or rejected):
                    # "never use 150 kg N/ha", "don't apply 150", "avoid 150", "150 is wrong": a value
                    # the user rules OUT is not a decision in force
                    out.append({"kind": "mention", "op": None, "key": _key(before) or unit, "value": num,
                                "unit": unit or None, "scope": "study", "generic": False, "excluded": True,
                                "evidence": clause.strip()[:300]})
                    continue
                if not rule and re.search(r"\b(?:over|under|above|below|beyond)\s*$", before, re.I):
                    continue                # "get over 200 kg/ha is impossible": not a setting
                if _INSTEAD_OF.search(before):
                    out.append({"kind": "mention", "op": None, "key": _key(before) or unit, "value": num,
                                "unit": unit or None, "scope": "study", "generic": False,
                                "evidence": clause.strip()[:300]})
                    continue                # "use 150 instead of 120": 120 is the old value named, not a decision
                if not unit and not rule and not _QUANTITY_WORD.search(before):
                    continue                # a bare number with no unit, no rule and no quantity word
                if re.fullmatch(r"(19|20)\d\d", num) and not rule and "year" not in _key(before) \
                        and (not unit or unit.lower() not in UNIT_WORDS):
                    continue                # a year inside a name ("SPAM 2020"), not a setting
                key = counted if rule and counted else _key(before)
                tail = re.sub(r"\b(?:instead of|rather than)\s+[\d.,]+\s*\S*(?:\s+[A-Za-z]{1,3}/\S+)?", "", clause[m.end():],
                              flags=re.I)
                named_after = re.match(r"\s*(?:\S+\s+){0,2}?(?:as|for)\s+(?:the|our|a)\s+([a-z][\w' -]{2,40})", tail, re.I)
                if named_after and not re.match(r"\s*(?:\S+\s+){0,2}?as\s", tail, re.I) \
                        and not re.search(r"\b(rate|dose|date|depth|density|population|amount|level|nitrogen|"
                                          r"phosphorus|potassium|irrigation|fertili[sz]er)\b", named_after.group(1), re.I):
                    named_after = None          # "for the next season" names a time, not the quantity
                if named_after and not rule and len(key.split()) <= 1:
                    key = _key(named_after.group(1))    # "apply 150 kg N/ha as the standard nitrogen rate"
                if not key and rule and lead:       # "For the trial count, never exceed 3"
                    key = _key(lead)
                if not key:                         # "never more than 25 mm of irrigation": name after it
                    after = clause[m.end():]
                    if unit and after.lower().lstrip().startswith(unit.lower()):
                        after = after.lstrip()[len(unit):]
                    after = re.sub(r"\b(?:in|for|of)\s+(?:all|any|every|each)\s+(?:runs?|scenarios?|cases?|trials?)\b", "",
                                   after, flags=re.I)
                    key = " ".join(t for t in re.findall(r"[a-z][\w'-]*", after.lower())
                                   if t not in _STOP and t not in ("per", "event", "events"))[:40].strip()
                    if not rule and not re.search(r"\b(rate|dose|date|depth|density|population|amount|level|nitrogen|"
                                                  r"phosphorus|potassium|irrigation|fertili[sz]er|n|p|k)\b", key):
                        key = ""                # a value named after itself only by a quantity ("for the next season": no)
                generic = not key or bool(rule and counted)   # no quantity name, or a counted noun ("12 trials")
                if not key and rule and ":" in before:        # "the funder's hard limit: no run may apply ..."
                    key = _key(before.rsplit(":", 1)[0])      # a label only: the rule stays unit-wide
                key = key or unit
                out.append({"kind": "rule" if rule else ("mention" if mention else "value"), "op": rule,
                            "key": key, "value": num, "unit": unit or None, "scope": scope_for(key, clause, num),
                            "generic": generic, "changes": changes, "evidence": clause.strip()[:300]})
    return out


# ----------------------------------------------------------------------------- the classifier


def classify(messages: list[dict], profile: dict, extra_units: set[str] | None = None) -> list[dict]:
    """Every message -> events, in order. Tool events pair the call with its result. `extra_units`:
    units of carried rules (a counted noun from an earlier session)."""
    results = {}
    for j, m in enumerate(messages):
        if m.get("role") == "tool":
            results[m.get("tool_call_id")] = (j, text_of(m))
    events: list[dict] = []
    units = unit_words(profile) | set(extra_units or ())
    words_by_index = user_words_all(messages)
    turn = 0
    for i, m in enumerate(messages):
        role = m.get("role")
        if role == "user":
            if not is_real_user(m):
                continue
            turn += 1
            words = words_by_index.get(i)
            events.append({"type": tx.USER, "i": i, "turn": turn, "text": words or "", "known": words is not None,
                           "raw_text": text_of(m),
                           "approve": bool(words and START_PHRASE.search(words)),
                           "decisions": decisions_in(words, units) if words else []})
            # a counted noun a rule uses ("at most 12 trials") is a unit for later values ("use 20 trials")
            units |= {str(d["unit"]).lower() for d in events[-1]["decisions"] if d["kind"] == "rule" and d.get("unit")}
        elif role == "assistant":
            txt = text_of(m)
            if txt.strip():
                events.append({"type": tx.REASONING, "i": i, "turn": turn, "text": txt})
            for call in m.get("tool_calls") or []:
                name = (call.get("function") or {}).get("name") or "?"
                a = args_of(call)
                j, out = results.get(call.get("id"), (None, ""))
                ev = {"type": tx.tool_type(name), "tool": name, "i": i, "j": j, "turn": turn,
                      "call_id": call.get("id"), "args": a, "args_hash": short_hash(a),
                      "chars": len(out), "ok": tool_ok(name, out) if j is not None else None}
                if ev["type"] == tx.OPERATOR:
                    tp = a.get("tool_path") or a.get("tool") or ""
                    op = operator_info(profile, tp) if tp else {"path": name, "stage": None,
                                                               "function": "other"}
                    ev.update(target=op["path"], stage=op.get("stage"), function=op["function"])
                elif ev["type"] == tx.CHECK and name == "report_project_progress":
                    ev.update(stage=a.get("stage"), status=a.get("status"))
                elif ev["type"] == tx.READ:
                    ev["target"] = a.get("path") or a.get("pattern") or a.get("subdir") or a.get("name") or ""
                elif ev["type"] == tx.CODE:
                    ev["target"] = a.get("path") or ""
                # failures: only on an output that says it FAILED, never on reads and diagnostic
                # searches (they quote patterns), and never on the server's own refusals (the gate's)
                if j is not None and is_refusal(out):
                    ev["refused"] = True
                elif ev["type"] not in (tx.READ, tx.DIAGNOSTIC) and ev["ok"] is False:
                    hits = failure_hits(profile, out)
                    ev["failures"] = hits or [{"pattern": None, "root_cause": "OTHER", "stage": None,
                                               "failure_domain": None, "match": out[:160].strip()}]
                events.append(ev)
    return events
