"""File reading, searching and small edits for the API agent's tools (LOCAL PATCH,
VENDOR_PATCHES.md #3, 2026-11-17).

Adapted from two open-source agents:
- DeepSeek Harness (MIT, github.com/deepseek-ai/deepseek-harness @ 39163dd3):
  ``packages/fs/tool-fs/src/read-render.ts`` (line-numbered read window, footers),
  ``packages/fs/tool-fs-search/src/grep.ts`` (ripgrep --json argv, grouped output, caps),
  ``packages/fs/fs-local/src/fsio.ts`` applyLiteralEdit (not found / matched N times).
- Qwen Code (Apache-2.0, github.com/QwenLM/qwen-code @ 6db070d7):
  ``packages/core/src/utils/editHelper.ts`` (forgiving edit match: curly quotes, dashes,
  odd spaces, trailing spaces; indentation always kept),
  ``packages/core/src/tools/priorReadEnforcement.ts`` (read before edit, changed since read).

Pure functions; the tool code in api.py does the path checks and decides the roots.
"""
from __future__ import annotations

import json
import math
import os
import threading
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

READ_LIMIT = 2000            # default and largest `limit` (lines) of one read
READ_MAX_LINE = 2000         # characters kept of one line


class FileToolError(Exception):
    """A message for the model; api.py turns it into a ToolError."""


# --------------------------------------------------------------------------- reads

def _int_arg(value, name: str, default: int) -> int:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        raise FileToolError(f"{name} must be a positive whole number")
    try:
        f = float(value)
    except (TypeError, ValueError):
        raise FileToolError(f"{name} must be a positive whole number") from None
    if not math.isfinite(f) or f < 1 or f != int(f):
        raise FileToolError(f"{name} must be a positive whole number")
    return int(f)


def read_args(args: dict) -> tuple[int, int]:
    """(offset, limit) from the tool arguments; offset is 1-based."""
    offset = _int_arg(args.get("offset"), "offset", 1)
    limit = _int_arg(args.get("limit"), "limit", READ_LIMIT)
    if limit > READ_LIMIT:
        raise FileToolError(f"limit must be {READ_LIMIT} or less; read the rest with offset")
    return offset, limit


def read_window(path: Path, display: str, offset: int, limit: int, max_bytes: int) -> str:
    """Lines ``offset..`` of a text file as ``N: text``, at most ``limit`` lines and ``max_bytes``
    bytes, with a footer saying where it stopped (DSH buildWindow + formatReadOutput). The whole file
    is scanned once so the total line count is exact."""
    lines: list[str] = []
    total = 0
    used = 0
    capped = False
    keep = READ_MAX_LINE * 4 + 8                 # bytes kept of one line (UTF-8 is at most 4 a char)
    with open(path, "rb") as f:
        while True:
            raw = f.readline(1 << 20)
            if not raw:
                break
            if not raw.endswith(b"\n"):         # a long line: keep its start, skip the rest
                head = raw[:keep]
                while raw and not raw.endswith(b"\n"):
                    raw = f.readline(1 << 20)
                raw = head + b"\n"
            total += 1
            if capped or total < offset or len(lines) >= limit:
                continue
            text = raw[:keep].rstrip(b"\n").rstrip(b"\r").decode("utf-8", errors="replace")
            if len(raw) > keep or len(text) > READ_MAX_LINE:
                text = text[:READ_MAX_LINE] + f"... (line truncated to {READ_MAX_LINE} chars)"
            row = f"{total}: {text}"
            size = len(row.encode("utf-8")) + 1
            if used + size > max_bytes and lines:
                capped = True
                continue
            used += size
            lines.append(row)
    if offset > total and not (total == 0 and offset == 1):
        raise FileToolError(f"offset {offset} is past the end of {display} ({total} lines)")
    end = offset + len(lines) - 1 if lines else offset - 1
    if capped:
        foot = f"(Output capped. Showing lines {offset}-{end} of {total}. Use offset={end + 1} to continue.)"
    elif end < total:
        foot = f"(Showing lines {offset}-{end} of {total}. Use offset={end + 1} to continue.)"
    else:
        foot = f"(End of file - total {total} lines)"
    body = "\n".join(lines)
    return f"{display}\n{body}\n\n{foot}" if lines else f"{display}\n{foot}"


# --------------------------------------------------------------------------- search

GREP_MAX_MATCHES = 200       # matches shown in one answer
GREP_MAX_LINE = 400          # characters shown of one matched line
GREP_PER_FILE = 50           # matches taken from one file (rg --max-count)
GREP_TIMEOUT = 20            # seconds
GREP_RAW_CAP = 20_000_000    # bytes of rg output read at most
_SKIP_GLOBS = ("!__pycache__", "!*.pyc", "!*.pyo", "!*.bak*", "!*.orig*", "!*.backup*", "!*~")


#: where the server keeps its own ripgrep (static build, copied at install); then PATH, then the
#: copy that ships with the Kimi CLI
RG_PLACES: tuple[str, ...] = ()


def ripgrep() -> str | None:
    exe = "rg.exe" if os.name == "nt" else "rg"
    bundled = str(Path(__file__).resolve().parents[2] / "tools" / "ripgrep" / exe)
    # the frozen Desktop ships the pinned rg.exe in its _internal folder (GeoForgeDesktopWindows.spec)
    frozen = (str(Path(sys._MEIPASS) / "tools" / "ripgrep" / exe)
              if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS") else None)
    for c in (os.environ.get("GEOFORGE_RG"), frozen, bundled, *RG_PLACES, shutil.which("rg"),
              str(Path.home() / ".kimi-code" / "bin" / exe)):
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


#: ripgrep is a console program: without this a windowed Desktop flashes a console per search
_NO_WINDOW: dict = ({"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
                    if os.name == "nt" else {})


#: set while warm_ripgrep's first start is still running; a search waits for it (see search)
_WARMING = threading.Event()
WARM_WAIT = 120              # seconds a search waits for that first start at most


def warm_ripgrep() -> None:
    """Start ripgrep once, off the request path (Desktop calls this in a thread at start-up).
    Some security tools hold a newly installed program on its first start until a reputation
    check answers (360 Total Security: about 40 s, every executable at a new path); paid here it
    stays out of the agent's first search_files call, which would otherwise run into its time
    limit and come back cut short. A search made while this start is still held waits for it
    rather than starting a second held copy."""
    rg = ripgrep()
    if rg is None:
        return
    _WARMING.set()
    try:
        subprocess.run([rg, "--version"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=300,
                       env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")}, **_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        pass
    finally:
        _WARMING.clear()


def _wait_for_warm_up() -> None:
    """Let a held first start finish before the search's own time limit starts counting."""
    deadline = time.monotonic() + WARM_WAIT
    while _WARMING.is_set() and time.monotonic() < deadline:
        time.sleep(0.1)


def check_include(include: str) -> str:
    """One positive glob (DSH validateInclude): no "!x", no "a,b" list outside {..}."""
    include = (include or "").strip()
    if not include:
        return ""
    if include.startswith("!"):
        raise FileToolError("include must be one file-name filter like '*.yaml'; '!' (leave out) is not supported")
    depth = 0
    for ch in include:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
        elif ch == "," and depth == 0:
            raise FileToolError("include must be one filter, not a list: use '*.{yaml,txt}' instead of '*.yaml,*.txt'")
    return include


def search(pattern: str, base: Path, root: Path, *, include: str = "",
           skip_names: tuple[str, ...] = (), literal: bool = False,
           skip_globs: tuple[str, ...] = ()) -> str:
    """Search text files under ``base`` (inside ``root``) for ``pattern``; paths in the answer are
    relative to ``root``. Hidden, cache and backup files are left out (also below an explicitly
    named ``base``), and every folder named in ``skip_names``. Case is ignored."""
    if not pattern:
        raise FileToolError("pattern is empty; e.g. pattern='TIME_STEP' or pattern='def run'")
    include = check_include(include)
    if "\0" in pattern or "\0" in include:
        raise FileToolError("pattern and include cannot contain a NUL character")
    rg = ripgrep()
    if rg is None:
        raise FileToolError("text search is not available on this machine (ripgrep missing)")
    argv = [rg, "--json", "--ignore-case", "--no-ignore", "--max-filesize=5M",
            f"--max-count={GREP_PER_FILE}", "--no-config"]
    if literal:
        argv.append("--fixed-strings")
    if include:
        argv.append(f"--glob={include}")        # first: in ripgrep a later --glob wins, so the
    argv += [f"--glob={g}" for g in _SKIP_GLOBS]  # exclusions below always beat include
    argv.append("--glob=!.*")
    argv += [f"--glob=!{t}/" for t in skip_names]
    argv += [f"--glob=!{g}" for g in skip_globs]   # files a host keeps from the agent (by name)
    argv += [f"--regexp={pattern}", "--", "."]
    if base != root:
        argv[-1] = base.relative_to(root).as_posix()
    _wait_for_warm_up()
    try:
        proc = subprocess.Popen(argv, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                stdin=subprocess.DEVNULL, env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")},
                                **_NO_WINDOW)
    except OSError as e:
        raise FileToolError(f"text search could not start: {e.strerror or e}") from None
    out = bytearray()
    errbuf = bytearray()
    full = threading.Event()

    def pump_out():
        while True:
            chunk = proc.stdout.read(65536)
            if not chunk:
                return
            if not full.is_set():
                out.extend(chunk)
                if len(out) > GREP_RAW_CAP:
                    full.set()
                    proc.kill()

    def pump_err():                              # keep draining; keep only the tail
        while True:
            chunk = proc.stderr.read(65536)
            if not chunk:
                return
            errbuf.extend(chunk)
            del errbuf[:-8192]

    readers = [threading.Thread(target=pump_out, daemon=True), threading.Thread(target=pump_err, daemon=True)]
    for t in readers:
        t.start()
    cut = False
    try:
        proc.wait(timeout=GREP_TIMEOUT)
    except subprocess.TimeoutExpired:
        cut = True
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    for t in readers:
        t.join(timeout=5)
    cut = cut or full.is_set()
    err = bytes(errbuf)
    if proc.returncode == 2 and not out:
        msg = err.decode("utf-8", "replace").strip().splitlines()
        bad = next((m for m in msg if "regex" in m.lower() or "error" in m.lower()), msg[-1] if msg else "")
        if "regex" in bad.lower() and not literal:
            return search(pattern, base, root, include=include, skip_names=skip_names, literal=True,
                          skip_globs=skip_globs) + \
                "\n(pattern was not a valid regular expression, so it was searched as plain text)"
        raise FileToolError(f"search failed: {bad[:300]}")

    by_file: dict[str, list[str]] = {}
    per_file: dict[str, int] = {}
    seen = 0
    text = bytes(out[:GREP_RAW_CAP]).decode("utf-8", "replace")
    lines = text.split("\n")
    if cut and lines:
        lines = lines[:-1]                       # the last line may be half written
    for line in lines:
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if rec.get("type") != "match":
            continue
        data = rec.get("data") or {}
        path = ((data.get("path") or {}).get("text"))
        num = data.get("line_number")
        if not isinstance(path, str) or not isinstance(num, int):
            continue
        seen += 1
        if seen > GREP_MAX_MATCHES:
            continue
        lt = (data.get("lines") or {}).get("text")
        lt = "(line is not valid UTF-8)" if lt is None else lt.rstrip("\n").rstrip("\r")
        if len(lt) > GREP_MAX_LINE:
            lt = lt[:GREP_MAX_LINE] + " ..."
        if os.name == "nt":                      # ripgrep on Windows prints .\dirile
            path = path.replace(chr(92), "/")
        rel = path[2:] if path.startswith("./") else path
        per_file[rel] = per_file.get(rel, 0) + 1
        by_file.setdefault(rel, []).append(f"Line {num}: {lt.strip()}")
    where = "" if base == root else f" in {base.relative_to(root).as_posix()}" + ("/" if base.is_dir() else "")
    if seen == 0:
        msg = (f"No matches for {pattern!r}{where}" + (f" (files: {include})" if include else "")
               + ". (Files over 5 MB, hidden files and backups are not searched.)")
        if cut:
            msg += " (the search stopped early: it ran too long; narrow path or include)"
        return msg
    shown = min(seen, GREP_MAX_MATCHES)
    noun = "match" if seen == 1 else "matches"
    head = (f"Found {seen} {noun}" if seen == shown else f"Found {seen} {noun}, showing the first {shown}")
    head += f" in {len(by_file)} file{'s' if len(by_file) != 1 else ''}{where}:"
    body = "\n\n".join(f"{p}\n" + "\n".join(rows) for p, rows in by_file.items())
    notes = []
    if seen > shown:
        notes.append("narrow pattern, path or include to see the rest")
    if cut:
        notes.append("the search stopped early (too long or too much output), so there may be more")
    if any(n >= GREP_PER_FILE for n in per_file.values()):
        notes.append(f"at most {GREP_PER_FILE} matches are taken from one file; read it with offset/limit for more")
    tail = ("\n\n(" + "; ".join(notes) + ")") if notes else ""
    return f"{head}\n\n{body}{tail}"


# --------------------------------------------------------------------------- edits

_SAME_CHAR = {
    "‐": "-", "‑": "-", "‒": "-", "–": "-", "—": "-", "―": "-",
    "−": "-", "‘": "'", "’": "'", "‚": "'", "‛": "'", "“": '"',
    "”": '"', "„": '"', "‟": '"', " ": " ", " ": " ", " ": " ",
    " ": " ", " ": " ", " ": " ", " ": " ", " ": " ", " ": " ",
    " ": " ", " ": " ", " ": " ", "　": " ",
}
_SAME_TABLE = str.maketrans(_SAME_CHAR)


def _plain(s: str) -> str:
    """One character for one character, so positions stay the same (Qwen normalizeBasicCharacters)."""
    return s.translate(_SAME_TABLE)


def _starts(text: str, needle: str) -> list[int]:
    out, i = [], text.find(needle)
    while i != -1:
        out.append(i)
        i = text.find(needle, i + len(needle))
    return out


def _line_matches(content: str, needle: str) -> list[tuple[int, int]]:
    """(start, end) of every run of whole lines equal to ``needle``'s lines when trailing spaces
    and curly quotes / dashes / odd spaces are ignored; indentation must match (Qwen
    findLineBasedMatch)."""
    pat = needle.split("\n")
    ends_nl = needle.endswith("\n")
    if ends_nl:
        pat = pat[:-1]
    if not pat:
        return []
    lines = content.split("\n")
    starts, pos = [], 0
    for ln in lines:
        starts.append(pos)
        pos += len(ln) + 1
    want = [_plain(p).rstrip() for p in pat]
    if not any(want):                            # only spaces / empty lines: exact matches only
        return []
    have = [_plain(ln).rstrip() for ln in lines]
    out = []
    m = len(pat)
    i = 0
    while i <= len(lines) - m:
        if have[i] == want[0] and have[i:i + m] == want:
            last = i + m - 1
            end = starts[last] + len(lines[last])
            if ends_nl and end < len(content):
                end += 1                         # the line end (with its "\r", if any)
            elif lines[last].endswith("\r"):
                end -= 1                         # the line keeps its own "\r"
            out.append((starts[i], end))
            i += m
        else:
            i += 1
    return out


def find_edit(content: str, old: str) -> tuple[list[tuple[int, int]], str]:
    """Where ``old`` is in ``content``: exact first, then the forgiving passes. Returns the spans
    and how it was found ("exact", "quotes", "lines")."""
    hits = _starts(content, old)
    if hits:
        return [(i, i + len(old)) for i in hits], "exact"
    if not old.strip():                          # only spaces / line ends: exact matches only
        return [], ""
    hits = _starts(_plain(content), _plain(old))
    if hits:
        return [(i, i + len(old)) for i in hits], "quotes"
    spans = _line_matches(content, old)
    return spans, ("lines" if spans else "")


def _lines_of(content: str, positions) -> list[int]:
    """Line numbers of increasing positions, counted in one pass."""
    out, line, prev = [], 1, 0
    for pos in positions:
        line += content.count("\n", prev, pos)
        prev = pos
        out.append(line)
    return out


EDIT_MAX_CHARS = 1_000_000     # the edited file may not grow past this (write_project_file's 1 MB)


def apply_edit(content: str, old: str, new: str, replace_all: bool, display: str) -> tuple[str, int, list[int]]:
    """(new content, replacements, first lines of the changes). Raises FileToolError with what the
    model should do next when the text is not there or is there more than once."""
    if old == "":
        raise FileToolError("old_string is empty: copy the exact lines to change from read_project_file")
    if old == new:
        raise FileToolError("old_string and new_string are the same: nothing to change")
    old_lf, new_lf = old.replace("\r\n", "\n"), new.replace("\r\n", "\n")
    tries = [(old, new), (old_lf, new_lf)] if "\r\n" in content else [(old_lf, new_lf)]
    if "\r\n" in content:                       # a model writes "\n"; the file may have "\r\n"
        tries.append((old_lf.replace("\n", "\r\n"), new_lf.replace("\n", "\r\n")))
    spans, how, new_n = [], "", new
    for o, n_ in tries:
        spans, how = find_edit(content, o)
        if spans:
            new_n = n_
            break
    if not spans:
        raise FileToolError(
            f"old_string was not found in {display}. No change made. Copy the text exactly as it is "
            f"in the file (same indentation, without the 'N: ' line numbers that read_project_file "
            f"shows); read the file again to check.")
    if len(spans) > 1 and not replace_all:
        where = ", ".join(str(n) for n in _lines_of(content, [s for s, _e in spans[:10]]))
        raise FileToolError(
            f"old_string matched {len(spans)} times in {display} (lines {where}). No change made. "
            f"Add a few lines around it so it matches once, or set replace_all=true.")
    grow = len(new_n.replace("\n", "\r\n") if "\r\n" in content else new_n) * len(spans) - sum(e - s for s, e in spans)
    if len(content) + grow > EDIT_MAX_CHARS:     # checked before the new text is built
        raise FileToolError(f"the edited {display} would be over 1 MB. No change made.")
    out, last = [], 0
    firsts = []
    shift = 0
    for (s, e), line in zip(spans, _lines_of(content, [s for s, _e in spans])):
        rep = new_n
        if "\r\n" not in rep and "\n" in rep and ("\r\n" in content[s:e] or content.startswith("\r\n", e)):
            rep = rep.replace("\n", "\r\n")       # only the replaced lines follow the file's line ends
        out.append(content[last:s])
        firsts.append(line + shift)
        out.append(rep)
        shift += rep.count("\n") - content.count("\n", s, e)
        last = e
    out.append(content[last:])
    return "".join(out), len(spans), firsts


def edit_snippet(content: str, first_line: int, new: str, around: int = 3, cap: int = 40) -> str:
    """The changed lines plus a few around them, numbered like read_project_file."""
    lines = content.replace("\r\n", "\n").split("\n")
    n_new = max(1, new.replace("\r\n", "\n").count("\n") + 1)
    a = max(1, first_line - around)
    b = min(len(lines), first_line + n_new - 1 + around, a + cap - 1)
    return "\n".join(f"{i}: {lines[i - 1]}" for i in range(a, b + 1))


# ----------------------------------------------------------------- read before edit

#: path -> (mtime_ns, size) at the last read or write in this process (one agent turn).
_SEEN: dict[str, tuple[int, int]] = {}


def stamp(path: Path) -> None:
    try:
        st = path.stat()
    except OSError:
        return
    _SEEN[str(path)] = (st.st_mtime_ns, st.st_size)


def check_seen(path: Path, display: str) -> None:
    """Qwen priorReadEnforcement / DSH FS_NOT_OBSERVED + FS_STALE_VERSION."""
    was = _SEEN.get(str(path))
    if was is None:
        raise FileToolError(f"read {display} with read_project_file first, then edit it")
    st = path.stat()
    if (st.st_mtime_ns, st.st_size) != was:
        raise FileToolError(f"{display} changed since you last read it; read it again, then edit")


# ------------------------------------------------------------------- long output
# DeepSeek Harness packages/spill/spill-policy (index.ts, retention.ts, notice.ts) and
# spill-local/store.ts: a long tool result is saved whole to a private per-turn folder (not the
# project); the model sees the start, the end, and a "_tool_output/<name>" path that only this
# turn's read and search tools map to that folder.

SPILL_DIR = "_tool_output"
SPILL_OVER = 20_000          # characters; a longer result is saved and shortened
SPILL_HEAD = 6_000
SPILL_TAIL = 12_000
SPILL_FILE_MAX = 4_000_000   # characters saved at most per file (and 4,500,000 bytes: ripgrep reads <= 5 MB)
SPILL_FILE_BYTES = 4_500_000
SPILL_READ_BYTES = 40_000    # one read of a saved file (the project read gives 120,000)
SPILL_FILES_MAX = 40         # saved files per turn
SPILL_ROOT_NAME = "geoforge-spill"   # one parent in the temp folder, owned by us, mode 0700
#: tools that already page their own output (DSH skips its `read` tool the same way)
SPILL_SKIP = frozenset({
    "read_ki_file", "read_project_file", "read_work_file", "search_files",
    "list_ki_files", "list_project_files", "list_work_files", "read_conversation",
})
_SPILL_TURN = re.compile(r"(\d+)-[0-9a-f]{8}")   # <pid>-<random>: one folder per turn


def keep_ends(text: str, limit: int, head_share: float = 0.2) -> str:
    """About ``limit`` characters: the start and the end, with a line saying what was cut."""
    if len(text) <= limit:
        return text
    if limit <= 0:
        return f"[... {len(text):,} characters cut here ...]"
    head = int(limit * head_share)
    tail = limit - head
    return (text[:head] + f"\n[... {len(text) - head - tail:,} characters cut here ...]\n"
            + text[-tail:])


def _readable_copy(text: str) -> tuple[str, bool]:
    """Lone "\r" (progress bars) -> "\n"; lines over READ_MAX_LINE split so every part can be read."""
    text = re.sub(r"\r(?!\n)", "\n", text)
    if not any(len(ln) > READ_MAX_LINE for ln in text.split("\n")):
        return text, False
    out = []
    for ln in text.split("\n"):
        while len(ln) > READ_MAX_LINE:
            out.append(ln[:READ_MAX_LINE])
            ln = ln[READ_MAX_LINE:]
        out.append(ln)
    return "\n".join(out), True


def _pid_alive(pid: int) -> bool:
    if pid == os.getpid():
        return True
    if os.name == "nt":
        return _pid_alive_nt(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except (PermissionError, OSError):
        return True                   # exists (or cannot tell): keep it
    return True


def _pid_alive_nt(pid: int) -> bool:
    """Windows: OpenProcess + GetExitCodeProcess (os.kill(pid, 0) would end the process there).
    Unsure (access denied, any API failure) counts as alive, so a folder is kept, never wrongly removed."""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    k32.GetExitCodeProcess.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = k32.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ctypes.get_last_error() != 87              # ERROR_INVALID_PARAMETER: no such process
    try:
        code = wintypes.DWORD()
        if not k32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return True
        return code.value == 259                          # STILL_ACTIVE
    finally:
        k32.CloseHandle(handle)


_FOLDERID_PROFILE = "5E6C858F-0E22-4760-9AFE-EA3317B67173"
_FOLDERID_LOCAL_APP_DATA = "F1B32785-6FBA-4FCF-9D55-7B8E7F157091"


def _profile_nt(folder_id: str = _FOLDERID_PROFILE) -> Path | None:
    """A known folder of the user from Windows (default: the profile), not from HOME/USERPROFILE/
    LOCALAPPDATA, which any parent process can point elsewhere."""
    import ctypes
    import uuid
    from ctypes import wintypes

    class _GUID(ctypes.Structure):
        _fields_ = [("d1", wintypes.DWORD), ("d2", wintypes.WORD), ("d3", wintypes.WORD),
                    ("d4", ctypes.c_ubyte * 8)]

    u = uuid.UUID(folder_id)
    guid = _GUID(u.fields[0], u.fields[1], u.fields[2], (ctypes.c_ubyte * 8)(*u.bytes[8:]))
    out = ctypes.c_void_p()
    try:
        shell32 = ctypes.WinDLL("shell32")
        ole32 = ctypes.WinDLL("ole32")
        shell32.SHGetKnownFolderPath.argtypes = (ctypes.POINTER(_GUID), wintypes.DWORD, wintypes.HANDLE,
                                                 ctypes.POINTER(ctypes.c_void_p))
        shell32.SHGetKnownFolderPath.restype = ctypes.c_long
        ole32.CoTaskMemFree.argtypes = (ctypes.c_void_p,)
        if shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(out)) != 0 or not out.value:
            return None
        try:
            return Path(ctypes.wstring_at(out.value))
        finally:
            ole32.CoTaskMemFree(out)
    except (OSError, AttributeError):
        return None


def _private_nt(d: Path) -> bool:
    """Windows has no 0700 mode bits. A folder counts as private when it is a real directory (not a
    junction or link) that resolves inside the user's own profile, whose default ACL admits only the
    user, SYSTEM and Administrators. A temp folder outside the profile (a shared one, a service's
    TEMP) fails closed: long results are then left as they are."""
    import stat as _stat
    profile = _profile_nt()
    if profile is None:
        return False
    try:
        st = os.lstat(d)
        home = profile.resolve(strict=True)
        real = d.resolve(strict=True)
    except (OSError, RuntimeError):
        return False
    if not _stat.S_ISDIR(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:   # REPARSE_POINT
        return False
    return real.is_relative_to(home)


def _spill_parent(tmp: Path) -> Path | None:
    """``<tmp>/geoforge-spill``: a real folder, ours, closed to others; else None (fail closed)."""
    d = tmp / SPILL_ROOT_NAME
    try:
        d.mkdir(mode=0o700, exist_ok=True)
        st = os.lstat(d)
    except OSError:
        return None
    import stat as _stat
    if os.name == "nt":
        return d if _private_nt(d) else None
    if not _stat.S_ISDIR(st.st_mode) or (st.st_mode & 0o077):
        return None
    if hasattr(os, "getuid") and st.st_uid != os.getuid():
        return None
    return d


def _sweep_dead(parent: Path) -> None:
    """Delete folders of turns whose process is gone (killed before it could clean up)."""
    try:
        entries = list(os.scandir(parent))
    except OSError:
        return
    for e in entries:
        m = _SPILL_TURN.fullmatch(e.name)
        if m and e.is_dir(follow_symlinks=False) and not _pid_alive(int(m.group(1))):
            shutil.rmtree(e.path, ignore_errors=True)


class Spill:
    """One turn's saved outputs. ``shorten`` per tool result; ``resolve`` for the read and search
    tools; ``close`` when the turn ends. ``reader`` is the tool that reads the file back
    (None: results are left as they are), ``where`` the search_files value for it."""

    def __init__(self, reader: str | None, where: str | None = None, *, search: bool = True,
                 tmp: Path | None = None, page_args: str = "offset, limit"):
        # Windows (review s3): _private_nt replaces the 0700 check and _pid_alive_nt the os.kill probe
        self.reader, self.where, self.search = reader, where, search
        self.page_args = page_args               # how the reader names a line range (desktop: start_line, line_count)
        self.tmp = tmp
        self.tag = os.urandom(3).hex()           # in every shown name: an old turn's name never matches
        self.base: Path | None = None            # <private tmp>/ ; files in base/_tool_output/
        self.saved: dict[str, Path] = {}
        self.count = 0

    def _folder(self) -> Path | None:
        if self.base is None:
            import tempfile
            parent = _spill_parent(Path(self.tmp or tempfile.gettempdir()))
            if parent is None and self.tmp is None and os.name == "nt":
                # TEMP points outside the profile (a launcher's own folder, a shared drive): use the
                # user's own local temp folder, as Windows reports it
                local = _profile_nt(_FOLDERID_LOCAL_APP_DATA)
                if local is not None and (local / "Temp").is_dir():
                    parent = _spill_parent(local / "Temp")
            if parent is None:
                return None
            _sweep_dead(parent)
            base = parent / f"{os.getpid()}-{os.urandom(4).hex()}"
            try:
                base.mkdir(mode=0o700)
                self.base = base
                (base / SPILL_DIR).mkdir(mode=0o700)
            except OSError:
                return None
        d = self.base / SPILL_DIR
        return d if d.is_dir() and not d.is_symlink() else None

    def close(self) -> None:
        if self.base is not None:
            shutil.rmtree(self.base, ignore_errors=True)
        self.saved.clear()

    def resolve(self, rel: str) -> Path | None:
        """The private file or folder for "_tool_output[/<name>]" of THIS turn, else None."""
        r = str(rel or "").replace("\\", "/").strip().strip("/")
        if r != SPILL_DIR and not r.startswith(SPILL_DIR + "/"):
            return None
        if r == SPILL_DIR:
            return self.base / SPILL_DIR if self.base is not None else None
        return self.saved.get(r[len(SPILL_DIR) + 1:])

    def _save(self, tool: str, text: str) -> tuple[str | None, str]:
        """Write the text; return (path shown to the model, note) or (None, reason)."""
        if len(self.saved) >= SPILL_FILES_MAX:
            return None, f"This turn already saved {SPILL_FILES_MAX} long outputs, so this one was not saved."
        d = self._folder()
        if d is None:
            return None, "The full text could not be saved."
        self.count += 1
        safe = re.sub(r"[^a-z0-9_]", "_", tool.lower())[:40] or "tool"
        name = f"{self.tag}-{self.count:03d}-{safe}.txt"
        kept = keep_ends(text, SPILL_FILE_MAX)
        lone_cr = re.search(r"\r(?!\n)", kept) is not None
        body, split = _readable_copy(kept)
        cut = len(text) > SPILL_FILE_MAX
        while len(body.encode("utf-8", "replace")) > SPILL_FILE_BYTES:     # wide characters
            body, cut = keep_ends(body, int(len(body) * 0.9)), True
        flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
                 | getattr(os, "O_BINARY", 0))
        try:
            fd = os.open(d / name, flags, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8", errors="replace", newline="") as f:
                f.write(body)
        except OSError:
            return None, "The full text could not be saved."
        self.saved[name] = d / name
        self.lines = body.count("\n") + (not body.endswith("\n"))
        notes = []
        if lone_cr:
            notes.append("lone carriage returns (progress lines) are line breaks")
        if cut:
            notes.append(f"the middle was cut to keep {len(body):,} characters")
        if split:
            notes.append(f"lines longer than {READ_MAX_LINE:,} characters are split into parts")
        return f"{SPILL_DIR}/{name}", ("In the saved copy " + " and ".join(notes)
                                       + f"; it has {self.lines:,} lines. ") if notes else ""

    def shorten(self, tool: str, text: str) -> str:
        if (self.reader is None or not isinstance(text, str) or len(text) <= SPILL_OVER
                or tool in SPILL_SKIP):
            return text
        head = text[:SPILL_HEAD]
        cut = head.rfind("\n")
        if cut >= SPILL_HEAD - 1000:
            head = head[:cut + 1]
        tail = text[-SPILL_TAIL:]
        cut = tail.find("\n")
        if 0 <= cut < 1000:
            tail = tail[cut + 1:]
        left = len(text) - len(head) - len(tail)
        lines = text.count("\n") + (not text.endswith("\n"))
        rel, note = self._save(tool, text)
        if rel is None:
            where = note + " Ask for less output (a narrower command or a smaller range) if you need the middle."
        else:
            find = (f" or find lines with search_files (where=\"{self.where}\", path=\"{rel}\", "
                    "pattern=...)") if self.search else ""
            where = (f"The text is saved as {rel}. {note}Read parts with {self.reader} "
                     f"(path=\"{rel}\", {self.page_args}){find}. It is deleted when this turn ends.")
        return (f"{head}\n[... {left:,} characters left out here ...]\n{tail}\n\n"
                f"(This result is {len(text):,} characters, {lines:,} lines; only the start and the end "
                f"are shown. {where})")
