"""kimem 0.4 trial (2026-11-22): KI-driven compression of the note, nothing else changed.

Same records, same state, same cut ladders as 0.3.2 (v3.KITypedV3); only the note TEXT of these sections is written
shorter, by general rules (no model-specific code):
  - Decisions in force: one line says the rules apply to every case, also new ones.
  - Run receipts: every result value stays; the call arguments stay only on the newest run of each tool.
  - Calibration trials: the best ones stay (TRIALS_KEEP), the rest is a count.
  - Fixed failures, files written, files read, searches: one line each.
  - The work folder prefix that many paths share is written once (WS = ...) and shortened elsewhere. The user's
    words, unread words and the agent's reports are never changed.
The kimem-state line is built from the records as before, so a later chat (0.3.2 or 0.4) loads the same state.
"""
from __future__ import annotations

import os
import re

from . import render as rd
from . import v3

TRIALS_KEEP = 2
RULES_APPLY = "(These rules apply to every case, also to new scenarios, runs and seasons not named here.)"
_PATH_SECTIONS = ("### Run receipts", "### Runs from earlier sessions", "### Calibration trials", "### Open failures",
                  "### Fixed failures", "### Files the agent wrote", "### Files read", "### Searches and inspections")
_WHAT = re.compile(r'"(script|tool_path|path)": "([^"]+)"')
_PATH = re.compile(r"/(?:[\w.\-]+/){3,}")


def _sections(lines: list[str]) -> list[tuple[str, list[str]]]:
    out, cur = [], ("", [])
    for ln in lines:
        if ln.startswith("### "):
            out.append(cur)
            cur = (ln, [])
        else:
            cur[1].append(ln)
    out.append(cur)
    return out


def _items(body: list[str]) -> list[str]:
    return [b[2:] for b in body if b.startswith("- ")]


def _runs(body: list[str]) -> list[str]:
    """Keep each run line's values; the args only on the newest line of each tool / script."""
    seen, out = set(), []
    for ln in reversed(body):
        m = re.match(r"- (\S+) turn \d+ (\S+) ", ln)
        if not m or " · args " not in ln:
            out.append(ln)
            continue
        what = _WHAT.search(ln.split(" · args ", 1)[1])
        tool = (m.group(2), what.group(2) if what else None)
        if tool in seen:
            ln = ln.split(" · args ", 1)[0] + (f" · {what.group(1)} {what.group(2)}" if what else "")
        seen.add(tool)
        out.append(ln)
    return out[::-1]


def _trials(head: str, body: list[str]) -> list[str]:
    rows = [b for b in body if b.startswith("- ")]
    if len(rows) <= TRIALS_KEEP:
        return body
    return rows[:TRIALS_KEEP] + [f"- ({len(rows) - TRIALS_KEEP} more listed trials; all are in the run records)"]


def _one_line(body: list[str], sep: str = "; ") -> list[str]:
    it = _items(body)
    return [f"- {sep.join(it)}"] if it else body


def _fixed(body: list[str]) -> list[str]:
    out = []
    for x in _items(body):
        m = re.match(r"(F\d+) \[[^\]]*\] .*?: fixed by (\S+)", x)
        out.append(f"{m.group(1)} by {m.group(2)}" if m else x)
    return [f"- {', '.join(out)}"] if out else body


def _shared_prefix(lines: list[str]) -> str | None:
    """The longest directory prefix shared by at least 3 paths outside the kept-text sections."""
    paths = [p for ln in lines for p in _PATH.findall(ln)]
    if len(paths) < 3:
        return None
    best = None
    for p in set(paths):
        parts = p.strip("/").split("/")
        for k in range(len(parts), 2, -1):
            pre = "/" + "/".join(parts[:k]) + "/"
            n = sum(1 for q in paths if q.startswith(pre))
            if n >= 3 and len(pre) >= 40:
                if best is None or len(pre) * n > len(best[0]) * best[1]:
                    best = (pre, n)
                break
    return best[0] if best else None


def compact(note: str) -> str:
    lines = note.split("\n")
    secs = _sections(lines)
    out_secs = []
    for head, body in secs:
        if head.startswith("### Decisions in force"):
            body = [RULES_APPLY, *body]
        elif head.startswith("### Run receipts"):
            body = _runs(body)
        elif head.startswith("### Calibration trials"):
            body = _trials(head, body)
        elif head.startswith("### Fixed failures"):
            body = _fixed(body)
        elif head.startswith(("### Files the agent wrote", "### Files read", "### Searches and inspections")):
            body = _one_line(body)
        out_secs.append((head, body))
    work = [ln for head, body in out_secs if head.startswith(_PATH_SECTIONS) for ln in body]
    pre = _shared_prefix(work)
    res = []
    for head, body in out_secs:
        if head:
            res.append(head)
        short = pre and head.startswith(_PATH_SECTIONS)
        res += [ln.replace(pre, "WS/") for ln in body] if short else body
    if pre:
        k = next((i + 1 for i, x in enumerate(res) if x.startswith("Model: ")), 1)
        res.insert(k, f"WS = {pre.rstrip('/')} (a shared path; WS/ in the run and file lists below stands for it)")
    return "\n".join(res)


class KITypedV4(v3.KITypedV3):
    """0.3.2 records and state; the note written with the KI-driven compression above."""
    name = "ki_typed_v4"

    def _render_level(self, R, profile, summary, level, **kw) -> str:
        return rd.no_gate_phrase(compact(super()._render_level(R, profile, summary, level, **kw)))


ARMS_V4 = {KITypedV4.name: KITypedV4}
