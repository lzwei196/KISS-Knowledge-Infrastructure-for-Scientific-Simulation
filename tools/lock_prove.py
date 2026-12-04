#!/usr/bin/env python3
"""Prove an installation lock on this machine, and record what a clean run observed.

Usage:
  lock_prove.py --model HYPE --prefix D:/evidence/prove/HYPE/run-01 [--cache D:/evidence/cache] [--record]

The lock under kiss/locks/<MODEL>/<platform>-<architecture>.yaml is run into
the EMPTY prefix through kiss_cli.lock_install: every pinned artifact is
downloaded (or reused from the cache when its bytes match), verified, staged,
the build steps run, and the product is checked. The report is printed as
JSON. With --record, a draft lock is rewritten as proven with the observed
product sha256/size, the artifact sizes and the probe output; a proven lock is
only compared, never changed, so a second run proves reproducibility.

Nothing here touches a user workspace, status.json or the KI library's models;
the prefix is a scratch directory the caller chooses.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "kiss"))

import yaml  # noqa: E402

from kiss_cli import ki_lock, lock_install, settings  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", default=None)
    parser.add_argument("--lock-file", type=Path, default=None,
                        help="prove this lock file instead of the library's lock for --model "
                             "(the forge's prebuilt lock before it is committed)")
    parser.add_argument("--library", type=Path, default=ROOT)
    parser.add_argument("--platform", default=ki_lock.host_platform())
    parser.add_argument("--architecture", default=ki_lock.host_architecture())
    parser.add_argument("--prefix", type=Path, required=True, help="an empty scratch directory for this run")
    parser.add_argument("--cache", type=Path, default=None, help="artifact cache shared between runs")
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--record", action="store_true", help="write observed hashes into a draft lock")
    parser.add_argument("--install-python-requirements", action="store_true",
                        help="pip-install the lock's pinned Python requirements into --python first "
                             "(the host's python-deps step does this before acquisition)")
    parser.add_argument("--report", type=Path, default=None, help="also write the JSON report here")
    parser.add_argument("--supplied", type=Path, default=None,
                        help="directory holding the files a manual lock asks the user for")
    args = parser.parse_args(argv)

    if args.lock_file is None and not args.model:
        parser.error("--model or --lock-file is required")
    path = args.lock_file if args.lock_file is not None else ki_lock.lock_path(
        args.library, args.model, args.platform, args.architecture, prebuilt=False)
    if path is None or not path.is_file():
        print(json.dumps({"ok": False, "error": f"no lock for {args.model} {args.platform}-{args.architecture}"}))
        return 2
    lock = ki_lock.load(path, allow_draft=True)
    env = settings.with_provider_proxy(settings.GITHUB_PROXY_TARGET, dict(os.environ))
    lines: list[str] = []
    try:
        if args.install_python_requirements and lock.python_requirements:
            from kiss_cli import install as _install
            pinned = _install.install_python_deps(lock.python_requirements, args.python, env=env)
            lines.append(f"python requirements: {pinned.mark} {pinned.detail}\n")
            if not pinned.ok:
                raise lock_install.LockInstallError(f"pinned Python requirements failed: {pinned.detail}")
        report = lock_install.prove(lock, args.prefix, args.python, env, cache=args.cache, emit=lines.append,
                                    supplied=args.supplied)
    except lock_install.LockInstallError as error:
        report = {"ok": False, "step": str(error), "verify": "", "observed": {}, "artifact_sizes": {}, "binary": None}
    report.update(lock=path.name, model=lock.model, status_before=lock.status, log="".join(lines),
                  machine=f"{platform.system()} {platform.release()} {platform.machine()}")
    recorded = False
    if args.record and report["ok"] and not lock.proven:
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        observed = report["observed"]
        doc["status"] = "proven"

        def redact(text: str) -> str:
            # A lock is shared; it never carries this machine's paths.
            home = str(Path(args.python).resolve().parent.parent)
            for raw, token in ((str(args.prefix.resolve()), "$PREFIX"), (str(args.prefix), "$PREFIX"),
                               (str(args.prefix).replace("/", "\\"), "$PREFIX"), (home, "$PYTHON_HOME"),
                               (home.replace("\\", "/"), "$PYTHON_HOME")):
                text = text.replace(raw, token)
            return text

        if doc["product"].get("kind") == "package":
            # The environment's bytes are not pinned; keep what this machine imported as an audit example.
            doc["product"]["observed_example"] = {"module_file": redact(str(observed.get("module_file") or "")),
                                                  "module_sha256": observed.get("module_sha256"),
                                                  "module_size": observed.get("module_size")}
        elif doc["product"].get("verify") == "probe":
            # Not asserted by the host; kept as an audit example of this machine's bytes.
            doc["product"]["observed_example"] = {"sha256": observed["sha256"], "size": observed["size"]}
        else:
            doc["product"]["sha256"] = observed["sha256"]
            doc["product"]["size"] = observed["size"]
        if "probe_output" in observed:
            doc["product"]["observed_probe_output"] = redact(observed["probe_output"])[:400]
        if "python_probe_output" in observed:
            doc["product"]["observed_python_probe_output"] = redact(observed["python_probe_output"])[:400]
        for group in ("artifacts", "toolchain"):
            for artifact in doc.get(group) or []:
                size = report["artifact_sizes"].get(artifact["name"])
                if size is not None:
                    artifact["size"] = size
        doc.setdefault("provenance", {})["proved"] = {
            "date": dt.date.today().isoformat(), "machine": report["machine"],
            "method": "tools/lock_prove.py clean prefix run"}
        path.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), encoding="utf-8", newline="\n")
        ki_lock.load(path)   # must now validate as proven
        recorded = True
    report["recorded"] = recorded
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
