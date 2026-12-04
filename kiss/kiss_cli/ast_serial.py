"""Serialise ``ast.parse`` across threads.

The frozen Desktop runs several setup jobs at once inside one process, and each
of them parses KI sources with :mod:`ast` (preflight scans, path contracts, the
helper projection). On CPython 3.11.0 the AST constructor keeps its recursion
depth counter in interpreter state rather than per thread, so two parses that
overlap can leave it off balance and the next caller dies with
``SystemError: AST constructor recursion depth mismatch`` (seen for COSIPY and
TopoFlow during the 2026-11-28 acceptance runs; CPython fixed the counter in
3.11.1). One process-wide lock around ``ast.parse`` removes the overlap for
every caller in the process; it costs nothing measurable, so it is installed on
every interpreter rather than only the affected one.
"""
from __future__ import annotations

import ast
import threading

_LOCK = threading.RLock()
_ORIGINAL = ast.parse


def parse(*args, **kwargs):
    """``ast.parse`` with every call in this process serialised."""
    with _LOCK:
        return _ORIGINAL(*args, **kwargs)


def install() -> None:
    """Make :func:`ast.parse` the serialised version (idempotent)."""
    if ast.parse is not parse:
        ast.parse = parse


def installed() -> bool:
    return ast.parse is parse
