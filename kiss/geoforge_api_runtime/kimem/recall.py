"""Recall: get back what compaction hid (HANDOFF section 5.5). Keeps compaction reversible.

`recall(ref, messages, records)`: ref is a record id (R3, F1, D2, T4), "read:<path>" (the last
output of a read of that path), or free text (the newest tool outputs / user words that contain it).
TOOL_SCHEMA is the agent tool definition; wiring it into the agent is a separate step.
"""

from __future__ import annotations

import json
import re

from . import events as ev

MAX_CHARS = 20000

TOOL_SCHEMA = {
    "name": "recall",
    "description": ("Get back an earlier tool output or message that the memory note shortened. "
                    "ref: a record id from the memory note (R3 run receipt, F1 failure, D2 decision, "
                    "T4 calibration trial), or 'read:<path>' for the last read of a file, or a few words "
                    "to search the earlier tool outputs and user messages for."),
    "input_schema": {"type": "object", "properties": {"ref": {"type": "string"}}, "required": ["ref"]},
}


def _clip(text: str) -> str:
    if len(text) <= MAX_CHARS:
        return text
    return text[:MAX_CHARS // 2] + f"\n[... {len(text) - MAX_CHARS} characters cut ...]\n" + text[-MAX_CHARS // 2:]


def recall(ref: str, messages: list[dict], records: dict) -> str:
    ref = (ref or "").strip()
    m = re.fullmatch(r"([RFDT])(\d+)", ref)
    if m:
        kind = {"R": "receipts", "F": "failures", "D": "decisions", "T": "trials"}[m.group(1)]
        rec = next((r for r in records.get(kind, []) if r.get("id") == ref), None)
        if rec is None:
            return f"no record {ref}"
        if kind == "decisions":
            return f"{ref}: {rec.get('evidence')}"
        if kind == "trials":
            rec = next((r for r in records["receipts"] if r["id"] == rec["receipt"]), rec)
        if kind == "failures":
            last = rec["attempts"][-1].get("receipt")
            first = rec["first"]
            rec = next((r for r in records["receipts"] if r["id"] == last), None)
            if rec is None:
                return f"{ref}: {first}"
        j = rec.get("msg")
        return _clip(ev.text_of(messages[j])) if j is not None and j < len(messages) else f"{ref}: no raw output"
    if ref.startswith("read:"):
        path = ref[5:].strip()
        for r in reversed(records.get("reads", [])):
            if r.get("target") == path and r.get("msg") is not None:
                return _clip(ev.text_of(messages[r["msg"]]))
        return f"no earlier read of {path}"
    hits = []
    for i in range(len(messages) - 1, -1, -1):
        msg = messages[i]
        if msg.get("role") == "tool" or ev.is_real_user(msg):
            text = ev.text_of(msg) if msg.get("role") == "tool" else ev.user_words(msg)
            k = text.lower().find(ref.lower())
            if k >= 0:
                hits.append(f"[message {i}] ...{text[max(0, k - 600):k + 1400]}...")
                if len(hits) >= 5:
                    break
    return _clip("\n\n".join(hits)) if hits else f"nothing found for {ref!r}"


# ---------------------------------------------------------------------------------------------- 0.3.3 recall
# One read-only lookup over what the agent already had: this chat's messages and the carried state of earlier
# chats (their user words, reports and run records). It opens no file and reaches no network.

RECALL_CHARS = 6000                     # one answer, all pieces together (plan 0.3.3 section 2)
RECALL_HITS = 6                         # pieces in a word search answer
_PIECE = 1500                           # one piece of a word search answer, around the first matched word

TOOL_SCHEMA_V3 = {"type": "function", "function": {
    "name": "recall",
    "description": (
        "Look up an earlier message, report, run or tool output that your memory note shortened or left out. "
        "It returns only text you already had in an earlier turn or chat (never new data). query is one of: "
        "a record id from the note (R12 run, s1-R5 run of an earlier chat, F3 failure, T4 calibration trial, "
        "s1-U7 rule); 'read:<path>' for the last read of that file; 'user s1 t4' or 'report s1 t4' for the "
        "user's message or your report of session 1 turn 4, whole; or a few words to search for."),
    "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}}

_ID = re.compile(r"(?:s(\d+)-)?([RFTDU])(\d+)", re.I)
_TURN = re.compile(r"(user|report)s?\b[\s:,]*(?:s(?:ession)?\s*(\d+)[\s,]*)?t(?:urn)?\s*(\d+)", re.I)
_WORD = re.compile(r"[\w.\-/]+", re.U)
_STATE_LINE = re.compile(r"^kimem-state: .*$", re.M)


def _cap(text: str, size: int = RECALL_CHARS) -> str:
    if len(text) <= size:
        return text
    half = (size - 60) // 2
    return text[:half] + f"\n[... {len(text) - 2 * half} characters cut; ask for a narrower query ...]\n" + text[-half:]


def _excerpt(text: str, at: int, size: int = _PIECE) -> str:
    a = max(0, at - size // 3)
    b = min(len(text), a + size)
    a = max(0, b - size)
    return ("..." if a else "") + text[a:b] + ("..." if b < len(text) else "")


def _terms(query: str) -> list[str]:
    out = []
    for t in _WORD.findall(query.lower()):
        if (len(t) >= 2 or not t.isascii()) and t not in out:
            out.append(t)
    return out or ([query.lower().strip()] if query.strip() else [])


def run_text(run: dict) -> str:
    """One carried run record as plain lines (what the state keeps of it)."""
    head = f"{run.get('id')} {run.get('target') or ''} {'OK' if run.get('ok') else 'FAILED'}".strip()
    rows = [head]
    for key, label in (("values", "values"), ("best_params", "best parameters"), ("error", "error"),
                       ("inputs", "inputs"), ("case", "case"), ("run_kind", "run kind"), ("stale", "stale"),
                       ("rerun", "re-run by"), ("args_key", "call")):
        v = run.get(key)
        if v in (None, "", {}, []):
            continue
        rows.append(f"  {label}: {v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)}")
    return "\n".join(rows)


def unit_text(u: dict) -> str:
    src = u.get("source") or {}
    where = f"session {src.get('session')}, turn {src.get('turn')}" if src else "?"
    rows = [f"{u.get('id')} [{u.get('kind')}, {u.get('status')}] {u.get('content')} (from the user, {where})"]
    for s in u.get("spans") or []:
        if isinstance(s, dict) and s.get("text"):
            rows.append(f"  user's words: \"{s['text']}\"")
    for k in ("superseded_by", "withdrawn_at", "reason", "clash"):
        if u.get(k):
            rows.append(f"  {k.replace('_', ' ')}: {u[k]}")
    return "\n".join(rows)


def lookup(query: str, src: dict) -> str:
    """Answer one recall query from `src` (built by KITypedV3.recall):
    words / reports: [(label "session N, turn T", text)], runs: {id: run dict} (earlier chats, "s1-R5"),
    receipts: {id: raw tool output} (this chat, "R12"), tools: [(label, text)] this chat's tool outputs,
    units: {id: unit}, ids: {id: text} other record ids of this chat (F3, T4), reads: {path: last output},
    session: this chat's number."""
    q = (query or "").strip()
    if not q:
        return "recall needs a query: a record id, 'read:<path>', 'user s1 t4', 'report s1 t4' or a few words"
    sno = int(src.get("session") or 1)
    out = _answer(q, src, sno)
    return _cap(_STATE_LINE.sub("[memory state line left out]", out))


def _answer(q: str, src: dict, sno: int) -> str:
    m = _ID.fullmatch(q)
    if m:
        s, kind, n = m.group(1), m.group(2).upper(), m.group(3)
        rid = f"s{s}-{kind}{n}" if s else f"{kind}{n}"
        if kind == "U":
            u = (src.get("units") or {}).get(rid) or (src.get("units") or {}).get(f"s{sno}-U{n}")
            return unit_text(u) if u else f"no record {rid}"
        if s and int(s) != sno:
            run = (src.get("runs") or {}).get(rid)
            return f"[{rid}, carried from session {s}; the raw output is not kept]\n" + run_text(run) if run \
                else f"no record {rid} (an earlier chat keeps run records only, as listed in the note)"
        local = f"{kind}{n}"
        text = (src.get("receipts") or {}).get(local) if kind == "R" else (src.get("ids") or {}).get(local)
        if text is None and kind == "R":
            run = (src.get("runs") or {}).get(rid)
            if run:
                return f"[{rid}, carried from an earlier session]\n" + run_text(run)
        return f"[{local}, session {sno}]\n{text}" if text is not None else f"no record {rid}"
    if q.lower().startswith("read:"):
        path = q[5:].strip()
        text = (src.get("reads") or {}).get(path)
        if text is None:
            near = [p for p in src.get("reads") or {} if p.endswith(path) or path.endswith(p)]
            text = src["reads"][near[-1]] if len(near) == 1 else None
        return f"[last read of {path} in this chat]\n{text}" if text is not None \
            else f"no earlier read of {path} in this chat (an earlier chat's reads are not kept; read the file again)"
    m = _TURN.fullmatch(q)
    if m:
        what, s, t = m.group(1).lower(), int(m.group(2) or sno), int(m.group(3))
        label = f"session {s}, turn {t}"
        pool = src.get("words") if what == "user" else src.get("reports")
        hit = [x for lb, x in pool or [] if lb == label]
        if not hit:
            return f"no {'user message' if what == 'user' else 'report'} for {label}"
        return f"[{'the user' if what == 'user' else 'your report'}, {label}]\n" + "\n\n".join(hit)
    return _search(q, src)


def _search(q: str, src: dict) -> str:
    terms = _terms(q)
    pieces = []                                  # (order, label, text); later order = newer
    for n, (lb, x) in enumerate(src.get("words") or []):
        pieces.append(((_pos(lb), 0, n), f"the user, {lb}", x))
    for n, (lb, x) in enumerate(src.get("reports") or []):
        pieces.append(((_pos(lb), 1, n), f"your report, {lb}", x))
    for n, (rid, run) in enumerate((src.get("runs") or {}).items()):
        pieces.append((((int(str(rid)[1:].split("-")[0]) if str(rid)[:1] == "s" and "-" in str(rid) else 0, 0), 2, n),
                       f"run {rid} (carried)", run_text(run)))
    for n, (lb, x) in enumerate(src.get("tools") or []):
        pieces.append(((_pos(lb), 2, n), lb, x))
    phrase = q.lower()
    scored = []
    for order, lb, x in pieces:
        low = x.lower()
        found = [t for t in terms if t in low]
        if not found:
            continue
        exact = phrase in low
        if not exact and len(found) < min(2, len(terms)):   # two words or more: at least two must match
            continue
        at = low.find(phrase) if exact else low.find(found[0])
        scored.append(((exact, len(found), order), lb, x, at))
    if not scored:
        return f"nothing found for {q!r} in this chat or the carried earlier chats"
    scored.sort(key=lambda s: s[0], reverse=True)
    out, used = [], 0
    for _, lb, x, at in scored[:RECALL_HITS]:
        piece = f"[{lb}]\n{x if len(x) <= _PIECE else _excerpt(x, at)}"
        if out and used + len(piece) > RECALL_CHARS:
            break
        out.append(piece)
        used += len(piece) + 2
    more = len(scored) - len(out)
    tail = f"\n\n({more} more matches; use more words or a record id)" if more > 0 else ""
    return "\n\n".join(out) + tail


def _pos(label: str) -> tuple[int, int]:
    m = re.search(r"session (\d+), turn (\d+)", label or "")
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)
