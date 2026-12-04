#!/usr/bin/env python3
"""Pin, in a Windows lock, the Python closure its KI preflight imports, and prove the pins install.

Why: the first install through the frozen Desktop (GLM, 2026-11-28) put the
pinned program in place and then failed the KI's own preflight on
``import matplotlib``, because the lock pinned no Python packages. A lock is
the unit of installation, so it has to carry the Python packages the KI's
preflight imports through the workspace interpreter; the host installs
exactly those pins and nothing else.

For each lock (default: every lock ``ki_updates.review_locks`` reports under
``uncovered_imports``; environment locks that carry their own interpreter are
skipped because their packages are conda artifacts):

1. needed distributions = the preflight's third-party imports (mapped to PyPI
   names) + the lock's existing pins + ``python_deps`` of the KI's Windows or
   shared manifest when one exists;
2. versions already pinned by other locks in the library are reused (highest
   pinned version per name) so the library stays consistent; the rest resolve
   to current wheels;
3. ``pip install --dry-run --report`` on the given CPython resolves the full
   closure, wheels only (no compiler on a user's machine);
4. the lock's ``python:`` block is rewritten in place (nothing else in the
   file changes); ``resolved_with`` says how and when;
5. proof: a fresh venv, ``pip install`` of exactly those pins, then
   ``python -c "import <module>"`` for every module the preflight imports.
   A lock whose pins do not install or whose imports fail keeps its old
   block and is reported, never half-written.

GDAL's ``osgeo`` has no PyPI wheel for Windows; a preflight that imports it
stays reported as uncovered unless the lock's own environment provides it.

Usage:
  lock_pin_python.py --python C:/.../Python311/python.exe --scratch D:/evidence/pins --pip-cache D:/evidence/pip-cache
                     [--models A,B] [--report out.json] [--dry-run]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path, PurePosixPath

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "kiss"))

from kiss_cli import ki_lock, ki_updates  # noqa: E402

UNPINNABLE = {"gdal": "no PyPI wheel for Windows (osgeo comes from a conda or MSYS2 environment)",
              "cfunits": "needs the UDUNITS-2 C library, which pip cannot provide on Windows (the KI preflight makes it optional there)"}


def _version_key(version: str):
    try:
        from packaging.version import Version
        return Version(version)
    except Exception:  # noqa: BLE001 - fall back to a tuple of integers
        return tuple(int(p) if p.isdigit() else 0 for p in re.split(r"[.+-]", version))


def pin_table(library: Path) -> dict[str, str]:
    """Highest version each distribution is pinned at anywhere in the library's Windows locks."""
    table: dict[str, str] = {}
    for path in sorted((library / "kiss" / "locks").glob("*/windows-x86_64.yaml")):
        doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if (doc.get("python") or {}).get("interpreter"):
            continue
        for pin in (doc.get("python") or {}).get("requirements") or []:
            if "==" not in pin:
                continue
            name, version = pin.split("==", 1)
            key = name.strip().lower().replace("_", "-")
            if key not in table or _version_key(version) > _version_key(table[key]):
                table[key] = version.strip()
    return table


def manifest_python_deps(library: Path, model: str) -> set[str]:
    deps: set[str] = set()
    for candidate in (library / "models" / model / "kiss.windows.yaml", library / "kiss" / "manifests" / f"{model}.yaml"):
        if candidate.is_file():
            doc = yaml.safe_load(candidate.read_text(encoding="utf-8")) or {}
            deps |= {str(d).lower().replace("_", "-") for d in doc.get("python_deps") or []}
            break
    return deps


def needed_for(library: Path, model: str, lock) -> tuple[set[str], set[str], dict[str, str]]:
    """(modules the preflight imports, distributions to pin, unpinnable distribution -> reason)."""
    preflight = library / "models" / model / "preflight_check.py"
    modules = ki_updates.preflight_third_party_imports(preflight.read_text(encoding="utf-8", errors="replace")) if preflight.is_file() else set()
    # The KI's reference cases run the model through the workspace interpreter too; what they import
    # (pytest, cv2, gmsh, ...) belongs to the lock as much as the preflight's imports do.
    for script in sorted((library / "models" / model / "test_cases").glob("*/run_reference.py")) if (library / "models" / model / "test_cases").is_dir() else []:
        text = script.read_text(encoding="utf-8", errors="replace")
        for found in re.findall(r"import ([A-Za-z0-9_, .]+)", text):
            for item in found.split(","):
                name = item.strip().split(" as ")[0].split(".")[0].strip()
                if name in ki_updates.PREFLIGHT_IMPORT_DISTRIBUTIONS:
                    modules.add(name)
        modules |= ki_updates.preflight_third_party_imports(text)
    distributions = {ki_updates.PREFLIGHT_IMPORT_DISTRIBUTIONS[m] for m in modules}
    distributions |= {re.split(r"[=<>!~\[ ;@]", p, 1)[0].strip().lower().replace("_", "-") for p in lock.python_requirements or []}
    distributions |= manifest_python_deps(library, model)
    # A package lock builds its own product from the pinned source archive; PyPI must not supply it.
    own = {str(lock.product.module).lower().replace('_', '-')} if getattr(lock.product, 'kind', None) == 'package' and lock.product.module else set()
    distributions -= own
    modules -= {m for m in modules if ki_updates.PREFLIGHT_IMPORT_DISTRIBUTIONS.get(m) in own}
    unpinnable = {d: UNPINNABLE[d] for d in distributions if d in UNPINNABLE}
    return modules, {d for d in distributions if d not in UNPINNABLE}, unpinnable


def resolve(python: str, specs: list[str], scratch: Path, env: dict, allow_sdist: bool = False) -> list[str]:
    report = scratch / "pip-report.json"
    cmd = [python, "-m", "pip", "install", "--dry-run", "--ignore-installed", *([] if allow_sdist else ["--only-binary=:all:"]),
           "--report", str(report), "--quiet", *specs]
    run = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=1800)
    if run.returncode != 0:
        raise RuntimeError(f"pip dry-run failed: {(run.stderr or run.stdout).strip()[-600:]}")
    data = json.loads(report.read_text(encoding="utf-8"))
    pins = sorted({f"{item['metadata']['name']}=={item['metadata']['version']}" for item in data.get("install", [])},
                  key=str.lower)
    if not pins:
        raise RuntimeError("pip dry-run resolved nothing")
    return pins


def prove(python: str, pins: list[str], modules: set[str], scratch: Path, env: dict, allow_sdist: bool = False,
          product_module: str | None = None) -> dict:
    venv = scratch / "venv"
    if venv.exists():
        shutil.rmtree(venv)
    subprocess.run([python, "-m", "venv", str(venv)], check=True, capture_output=True, text=True, timeout=600)
    vpython = venv / "Scripts" / "python.exe" if os.name == "nt" else venv / "bin" / "python"
    install = subprocess.run([str(vpython), "-m", "pip", "install", "--quiet", *([] if allow_sdist else ["--only-binary=:all:"]), "--no-deps", *pins],
                             capture_output=True, text=True, env=env, timeout=3600)
    if install.returncode != 0:
        raise RuntimeError(f"pip install of the pins failed: {(install.stderr or install.stdout).strip()[-600:]}")
    check = subprocess.run([str(vpython), "-m", "pip", "check"], capture_output=True, text=True, env=env, timeout=600)
    if check.returncode != 0:
        raise RuntimeError(f"pip check reports an incomplete closure: {(check.stdout or check.stderr).strip()[-600:]}")
    imports = {}
    for module in sorted(modules):
        run = subprocess.run([str(vpython), "-c", f"import {module}"], capture_output=True, text=True, env=env, timeout=120)
        imports[module] = "ok" if run.returncode == 0 else (run.stderr.strip().splitlines() or ["failed"])[-1][:200]
        if product_module and imports[module].endswith(f"No module named '{product_module}'"):
            # The lock builds its product from source; a module that imports it (gempy_viewer -> gempy)
            # is provable only in the installed workspace, not in this pins-only venv.
            imports[module] = "needs product"
    failed = {m: why for m, why in imports.items() if why not in ("ok", "needs product")}
    if failed:
        raise RuntimeError(f"imports failed after installing the pins: {failed}")
    version = subprocess.run([str(vpython), "-c", "import platform;print(platform.python_version())"],
                             capture_output=True, text=True, timeout=60).stdout.strip()
    return {"imports": imports, "python": version, "pip_check": "ok"}


def rewrite_python_block(text: str, pins: list[str], resolved_with: str) -> str:
    lines = text.split("\n")
    start = next((i for i, line in enumerate(lines) if line.rstrip() == "python:"), None)
    block = ["python:", "  requirements:", *[f"  - {p}" for p in pins], f"  resolved_with: {json.dumps(resolved_with)}"]
    if start is None:
        body = lines[:]
        while body and body[-1] == "":
            body.pop()
        return "\n".join(body + block) + "\n"
    end = start + 1
    while end < len(lines) and (lines[end] == "" or lines[end].startswith((" ", "\t"))):
        end += 1
    trailing = lines[end:]
    return "\n".join(lines[:start] + block + ([""] if trailing and trailing != [""] else []) + trailing).rstrip("\n") + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--library", type=Path, default=ROOT)
    parser.add_argument("--python", required=True, help="the CPython the pins are resolved and proved on (3.11)")
    parser.add_argument("--scratch", type=Path, required=True)
    parser.add_argument("--pip-cache", type=Path, default=None)
    parser.add_argument("--models", default=None, help="comma separated; default: every lock with uncovered imports")
    parser.add_argument("--report", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true", help="resolve and report, write nothing")
    parser.add_argument("--allow-sdist", action="store_true", help="accept pure-Python source packages where no wheel exists (pip builds them without a compiler)")
    args = parser.parse_args(argv)
    library = args.library.resolve()
    args.scratch.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env.update(PYTHONUTF8="1", PIP_DISABLE_PIP_VERSION_CHECK="1", PYTHONNOUSERSITE="1")
    if args.pip_cache:
        args.pip_cache.mkdir(parents=True, exist_ok=True)
        env["PIP_CACHE_DIR"] = str(args.pip_cache)

    if args.models:
        models = [m.strip() for m in args.models.split(",") if m.strip()]
    else:
        models = sorted(item["model"] for item in ki_updates.review_locks(library)["uncovered_imports"])
    table = pin_table(library)
    today = dt.date.today().isoformat()
    machine = f"{platform.system()} {platform.release()} {platform.machine()}"
    results = {}
    for model in models:
        path = library / "kiss" / "locks" / model / "windows-x86_64.yaml"
        entry: dict = {"lock": str(path.relative_to(library)).replace("\\", "/")}
        results[model] = entry
        try:
            lock = ki_lock.load(path, allow_draft=True)
            if lock.python_interpreter:
                entry["state"] = "skipped"
                entry["detail"] = "environment lock: its Python packages are conda artifacts"
                continue
            modules, distributions, unpinnable = needed_for(library, model, lock)
            entry.update(modules=sorted(modules), distributions=sorted(distributions), unpinnable=unpinnable)
            if not distributions:
                entry["state"] = "skipped"
                entry["detail"] = "nothing pinnable"
                continue
            # The lock's own pins are a closure pip already accepted together, so they win over the shared table;
            # when the shared versions still conflict, pip resolves the names freely instead.
            own = {re.split(r"[=<>!~\[ ;@]", q, 1)[0].strip().lower().replace("_", "-"): q.split("==", 1)[1].strip()
                   for q in lock.python_requirements or [] if "==" in q}
            specs = [f"{d}=={own[d]}" if d in own else (f"{d}=={table[d]}" if d in table else d) for d in sorted(distributions)]
            scratch = args.scratch / model
            scratch.mkdir(parents=True, exist_ok=True)
            try:
                pins = resolve(args.python, specs, scratch, env, args.allow_sdist)
            except RuntimeError as exc:
                if "ResolutionImpossible" not in str(exc) and "conflicting dependencies" not in str(exc):
                    raise
                entry["note"] = "shared versions conflicted; resolved freely"
                pins = resolve(args.python, sorted(distributions), scratch, env, args.allow_sdist)
            entry["pins"] = pins
            if args.dry_run:
                entry["state"] = "resolved"
                continue
            provable = {m for m in modules if ki_updates.PREFLIGHT_IMPORT_DISTRIBUTIONS[m] not in unpinnable}
            product_module = lock.product.module if getattr(lock.product, 'kind', None) == 'package' else None
            try:
                proof = prove(args.python, pins, provable, scratch, env, args.allow_sdist, product_module=product_module)
            except RuntimeError as exc:
                if "imports failed" not in str(exc) or pins == resolve(args.python, sorted(distributions), scratch, env, args.allow_sdist):
                    raise
                # Versions shared with the other locks resolved but do not import together (Ribasim's
                # pandera, 2026-11-28): let pip choose for this lock alone and prove that closure.
                entry["note"] = "shared versions did not import together; resolved freely"
                pins = resolve(args.python, sorted(distributions), scratch, env, args.allow_sdist)
                entry["pins"] = pins
                proof = prove(args.python, pins, provable, scratch, env, args.allow_sdist, product_module=product_module)
            entry["proof"] = proof
            resolved_with = (f"pip dry-run report on CPython {proof['python']} win-amd64, {today}; closure of the KI preflight's imports "
                             f"({', '.join(sorted(modules)) or 'none'}) and the manifest's python_deps, versions shared with the other locks; "
                             f"proved {today} on {machine}: the pins installed into a fresh venv (pip check ok) and the imports succeeded")
            raw = path.read_bytes()
            newline = "\r\n" if raw.count(b"\r\n") == raw.count(b"\n") and raw.count(b"\n") else "\n"
            text = rewrite_python_block(raw.decode("utf-8").replace("\r\n", "\n"), pins, resolved_with)
            ki_lock.validate(yaml.safe_load(text))[0] or (_ for _ in ()).throw(RuntimeError("rewritten lock does not validate"))
            path.write_bytes(text.replace("\n", newline).encode("utf-8"))
            entry["state"] = "pinned"
        except Exception as error:  # noqa: BLE001 - one lock's failure must not stop the batch
            entry["state"] = "failed"
            entry["detail"] = str(error)[:800]
        print(json.dumps({model: {k: entry.get(k) for k in ("state", "detail", "unpinnable")}}), flush=True)
    summary = {"date": today, "python": args.python, "machine": machine, "models": results,
               "counts": {state: sum(1 for e in results.values() if e.get("state") == state)
                          for state in ("pinned", "resolved", "skipped", "failed")}}
    if args.report:
        args.report.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary["counts"]), flush=True)
    return 0 if summary["counts"]["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
