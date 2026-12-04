#!/usr/bin/env python3
"""Print the host's three-status verdict for every installed workspace. Read-only.

Usage:
  host_verdict.py [--workroot ~/kiss] [--library D:/path/to/source] [--platform windows] [--json]

For each <workroot>/<model>/status.json the host re-reads what the saved
preflight accepted and, when a lock product was recorded, re-hashes it. The
output shows software / contract / science per workspace and names any false
pass. Nothing is written; no model, preflight or agent runs.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "kiss"))

from kiss_cli import install_verdict  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(install_verdict.main())
