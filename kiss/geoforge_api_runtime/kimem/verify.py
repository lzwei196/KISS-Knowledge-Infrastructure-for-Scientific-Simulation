"""Number check for the note (HANDOFF section 5.4, "verify").

Every number in the note must be one the history really holds: a record value, the user's own
words, or a tool's output. The agent's own text does not count (a fabricated number would be found
there). Code-built sections pass by construction; the check matters for the LLM summary, whose
sentences with an unknown number are removed.
"""

from __future__ import annotations

import json
import re

from . import events as ev
from . import taxonomy as tx

_NUM = re.compile(r"(?<![\w.-])(?:\d{4}-\d{2}-\d{2}|-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)(?![\w])")


def numbers(text: str) -> set[str]:
    return {_norm(m.group(0)) for m in _NUM.finditer(text)}


def _norm(n: str) -> str:
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", n):
        return n
    try:
        f = float(n)
    except ValueError:
        return n
    return f"{f:.6g}"


def known_numbers(R: dict, messages: list[dict]) -> set[str]:
    """Numbers the note may use: records + user words + tool outputs + the arguments of tools that RAN
    (operators, checks, reads). The contents the agent writes itself (plans, files, its own adapters)
    do not count: a number made up there would otherwise pass."""
    known = set()
    # record VALUES only (not ids, turn numbers, character counts or message positions)
    for d in R["decisions"]:
        known |= numbers(" ".join(str(d.get(k)) for k in ("value", "computed", "factor", "add") if d.get(k) is not None))
        known |= numbers(" ".join(d.get("was") or []))
    for f in R.get("found") or []:
        known |= numbers(" ".join(str(x) for x in [f.get("value"), *(f.get("parts") or [])]))
    for r in R["receipts"]:
        known |= numbers(json.dumps(r.get("values"), ensure_ascii=False)) | numbers(r.get("args_full") or "")
    for t in R["trials"]:
        known |= numbers(json.dumps([t.get("metrics"), t.get("params")], ensure_ascii=False, default=str))
    for r in R.get("earlier_runs") or []:
        known |= numbers(json.dumps(r, ensure_ascii=False, default=str))
    for c in R["conflicts"]:
        known |= numbers(f"{c.get('value')} {c.get('limit')}")
    for n in R.get("unit_numbers") or []:       # 0.3: numbers of checked unit spans, attachments, computed values
        known |= numbers(str(n))
    for m in messages:
        if m.get("role") == "tool":
            known |= numbers(ev.text_of(m))
        elif ev.is_real_user(m):
            known |= numbers(ev.user_words(m))
        elif m.get("role") == "assistant":
            for c in m.get("tool_calls") or []:
                name = (c.get("function") or {}).get("name") or ""
                if tx.tool_type(name) not in (tx.CODE, tx.DECISION):
                    known |= numbers(str((c.get("function") or {}).get("arguments")))
    return known


def unknown_numbers(text: str, known: set[str]) -> list[str]:
    return sorted(n for n in numbers(text) if n not in known)


def structural_numbers(R: dict) -> set[str]:
    """Numbers the CODE writes into the note's own layout: turn numbers, counts, list sizes. They are
    allowed in the code-built note, never as support for an LLM summary sentence."""
    n = max(int(R["status"].get("turns") or 0), len(R["receipts"]), len(R["trials"]), len(R["decisions"])) + 1
    out = {f"{i:.6g}" for i in range(n)}
    for f in R["failures"]:
        out.add(f"{len(f['attempts']):.6g}")
    return out


def check_note(note: str, known: set[str], R: dict | None = None) -> list[str]:
    """Numbers in the note that no source holds ([] = the note passes). With R, the code's own
    layout numbers (turns, counts) are allowed too."""
    return unknown_numbers(note, known | (structural_numbers(R) if R is not None else set()))


def clean_summary(summary: str, known: set[str]) -> tuple[str, list[str]]:
    """Drop every sentence of an LLM summary that carries an unknown number. Returns the kept text and
    the dropped sentences."""
    kept, dropped = [], []
    for sent in re.split(r"(?<=[.!?])\s+|\n+", summary):
        if not sent.strip():
            continue
        (dropped if unknown_numbers(sent, known) else kept).append(sent.strip())
    return " ".join(kept), dropped
