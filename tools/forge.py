#!/usr/bin/env python3
"""Forge: build a lock once, package the product tree, emit a byte-pinned prebuilt lock.

Stage 4 of the stabilisation plan (docs/DESKTOP-INSTALL-STABILITY-ASSESSMENT-2026-11-17.md,
section 3.2). A build lock compiles on the user's machine; the forge compiles
once, on a clean runner, and the Desktop then downloads and verifies bytes.

Usage:
  forge.py --model DSSAT --prefix D:/scratch/forge/DSSAT --cache D:/scratch/cache --out forge-out \\
           --tag forge-windows-2026-11-21 [--repository owner/repo] [--python PY]

Steps, all local and deterministic:
  1. run the model's proven lock into the EMPTY prefix (kiss_cli.lock_install.acquire);
  2. package the product, its runtime closure and the lock's `forge.include`
     paths into a deterministic zip (sorted entries, fixed timestamps, no extra
     fields) plus a `forge-manifest.json` describing exactly what was forged;
  3. write `<MODEL>-<platform>-<arch>.zip`, its `.sha256`, and a DRAFT prebuilt
     lock `<MODEL>.<platform>-<arch>.prebuilt.yaml` whose single artifact is the
     release asset URL for `--tag` and whose product is byte-pinned;
  4. self-check: extract the zip into a fresh directory and verify the product
     against the prebuilt lock's bytes, closure and probe.

The prebuilt lock stays a draft until the asset is published and
`tools/lock_prove.py --lock-file <prebuilt> --record` proves it from the
published URL; the CI workflow does that after `gh release upload`. Nothing
here publishes, commits or touches a user workspace.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import platform
import shutil
import sys
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "kiss"))

import yaml  # noqa: E402

from kiss_cli import ki_lock, lock_install  # noqa: E402

DEFAULT_REPOSITORY = "lzwei196/KISS-Knowledge-Infrastructure-for-Scientific-Simulation"
# A fixed, valid zip timestamp (1980-01-01 is the format's epoch); SOURCE_DATE_EPOCH-free determinism.
ZIP_TIME = (1980, 1, 1, 0, 0, 0)
MANIFEST_NAME = "forge-manifest.json"
EXCLUDED_SUFFIXES = {".OUT", ".LST"}


def sha256_of(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def asset_name(lock) -> str:
    return f"{lock.model}-{lock.platform}-{lock.architecture}.zip"


def asset_url(repository: str, tag: str, name: str) -> str:
    return f"https://github.com/{repository}/releases/download/{tag}/{name}"


def _contained(prefix: Path, relative: str) -> Path:
    target = (prefix / relative).resolve()
    if not target.is_relative_to(prefix.resolve()):
        raise ValueError(f"forge path escapes the prefix: {relative}")
    return target


def package_members(lock, prefix: Path) -> list[tuple[str, Path]]:
    """(zip name, file) pairs: product, runtime closure, forge.include paths; sorted, deduplicated."""
    wanted: dict[str, Path] = {}
    if lock.product.kind != "file":
        raise ValueError("the forge packages file products; a package product is installed from its pins")
    for relative in [lock.product.path, *lock.product.runtime_closure, *lock.forge.get("include", [])]:
        target = _contained(prefix, relative)
        if target.is_dir():
            for file in sorted(p for p in target.rglob("*") if p.is_file()):
                if file.suffix.upper() in EXCLUDED_SUFFIXES and relative == lock.product.path:
                    continue
                wanted[file.relative_to(prefix).as_posix()] = file
        elif target.is_file():
            wanted[PurePosixPath(relative).as_posix()] = target
        else:
            raise FileNotFoundError(f"forge include not produced by the lock: {relative}")
    return sorted(wanted.items())


def write_zip(destination: Path, members: list[tuple[str, Path]], manifest: dict) -> tuple[str, int]:
    """A deterministic zip: sorted names, fixed timestamps, fixed attributes, deflate level 9."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, file in members:
            info = zipfile.ZipInfo(name, date_time=ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o100755 if name.lower().endswith((".exe", ".dll")) or
                                  not PurePosixPath(name).suffix else 0o100644) << 16
            info.create_system = 3
            with file.open("rb") as stream:
                archive.writestr(info, stream.read())
        info = zipfile.ZipInfo(MANIFEST_NAME, date_time=ZIP_TIME)
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o100644 << 16
        info.create_system = 3
        archive.writestr(info, json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8"))
    return sha256_of(destination)


def build_manifest(lock, lock_path: Path, members: list[tuple[str, Path]], observed: dict) -> dict:
    lock_sha, lock_size = sha256_of(lock_path)
    files = {name: dict(zip(("sha256", "size"), sha256_of(file))) for name, file in members}
    return {
        "forge": "geoforge-forge-v1",
        "model": lock.model, "platform": lock.platform, "architecture": lock.architecture,
        "forged_from": {"lock": lock.identity, "lock_file": lock_path.name, "lock_sha256": lock_sha,
                        "artifacts": [{"name": a.name, "sha256": a.sha256, "size": a.size} for a in lock.artifacts],
                        "toolchain": [{"name": a.name, "sha256": a.sha256, "size": a.size} for a in lock.toolchain],
                        "build_steps": len(lock.build), "build_reproducible": lock.build_meta.reproducible,
                        "build_reason": lock.build_meta.reason},
        "product": {"path": lock.product.path, "sha256": observed.get("sha256"), "size": observed.get("size"),
                    "runtime_closure": list(lock.product.runtime_closure)},
        "files": files,
    }


def prebuilt_document(lock, *, repository: str, tag: str, zip_sha: str, zip_size: int,
                      observed: dict, manifest: dict, machine: str) -> dict:
    """The derived lock: one archive artifact (the release asset), no build, byte-pinned product."""
    name = asset_name(lock)
    doc = {
        "kiss_lock_version": 1, "model": lock.model, "platform": lock.platform,
        "architecture": lock.architecture, "status": "draft",
        "generated": dt.date.today().isoformat(),
        "provenance": {
            "method": "forged by tools/forge.py from the proven build lock; the product tree was built once "
                      "on a clean prefix and packaged as a deterministic release asset",
            "forged_from": manifest["forged_from"],
            "forge_machine": machine,
            "asset": {"name": name, "tag": tag, "sha256": zip_sha, "size": zip_size,
                      "note": "draft until the asset is published at this URL and lock_prove --record proves it"},
        },
        "artifacts": [{"name": "prebuilt", "kind": "archive", "url": asset_url(repository, tag, name),
                       "sha256": zip_sha, "size": zip_size, "extract": True}],
        "toolchain": [],
        "build": {"steps": []},
        "product": {"path": lock.product.path, "sha256": observed["sha256"], "size": observed["size"],
                    "runtime_closure": list(lock.product.runtime_closure), "verify": "bytes",
                    "probe_timeout": lock.product.probe_timeout},
    }
    if lock.product.version_probe is not None:
        doc["product"]["version_probe"] = list(lock.product.version_probe)
    if lock.product.expect_output:
        doc["product"]["expect_output"] = lock.product.expect_output
    if lock.product.python_probe:
        doc["product"]["python_probe"] = list(lock.product.python_probe)
        doc["product"]["expect_python_output"] = lock.product.expect_python_output
    if lock.product.probe_env:
        doc["product"]["probe_env"] = dict(lock.product.probe_env)
    if lock.python_requirements is not None:
        doc["python"] = {"requirements": list(lock.python_requirements)}
    if lock.python_interpreter:
        doc.setdefault("python", {})["interpreter"] = lock.python_interpreter
    return doc


def self_check(prebuilt_doc: dict, archive: Path, scratch: Path, python: str) -> tuple[bool, str, dict]:
    """Extract the forged zip into a fresh prefix and verify it exactly as the host would."""
    lock, errors = ki_lock.validate({**prebuilt_doc, "status": "proven"})
    if lock is None:
        return False, "prebuilt lock does not validate: " + "; ".join(errors), {}
    scratch.mkdir(parents=True, exist_ok=True)
    count = lock_install.extract(archive, scratch, strip_components=0)
    ok, detail, observed = lock_install.verify_product(lock, scratch, None, python)
    return ok, f"{count} files extracted; {detail}", observed


def forge(lock_path: Path, *, prefix: Path, cache: Path | None, out: Path, tag: str, repository: str,
          python: str, emit=print) -> dict:
    lock = ki_lock.load(lock_path)
    if lock.product.kind != "file":
        raise SystemExit(f"{lock.identity}: the forge packages file products only")
    if prefix.exists() and any(prefix.iterdir()):
        raise SystemExit("forge requires an empty prefix")
    emit(f"forging {lock.identity} into {prefix}")
    step, binary = lock_install.acquire(lock, prefix, python, None, cache=cache,
                                        emit=lambda line: emit("  " + line.rstrip()))
    if not step.ok or binary is None:
        raise SystemExit(f"lock did not produce its product: {step.detail}")
    observed = step.evidence["product"]
    members = package_members(lock, prefix)
    manifest = build_manifest(lock, lock_path, members, observed)
    out.mkdir(parents=True, exist_ok=True)
    archive = out / asset_name(lock)
    zip_sha, zip_size = write_zip(archive, members, manifest)
    (out / (archive.name + ".sha256")).write_text(f"{zip_sha}  {archive.name}\n", encoding="utf-8")
    machine = f"{platform.system()} {platform.release()} {platform.machine()}"
    doc = prebuilt_document(lock, repository=repository, tag=tag, zip_sha=zip_sha, zip_size=zip_size,
                            observed=observed, manifest=manifest, machine=machine)
    prebuilt_path = out / f"{lock.model}.{lock.platform}-{lock.architecture}.prebuilt.yaml"
    prebuilt_path.write_text(yaml.safe_dump(doc, sort_keys=False, width=120), encoding="utf-8", newline="\n")
    ok, detail, checked = self_check(doc, archive, out / f"self-check-{lock.model}", python)
    report = {"ok": ok, "lock": lock.identity, "asset": archive.name, "asset_sha256": zip_sha, "asset_size": zip_size,
              "members": len(members), "product_sha256": observed["sha256"], "product_size": observed["size"],
              "prebuilt_lock": prebuilt_path.name, "self_check": detail, "self_check_observed": checked,
              "machine": machine, "build_step": step.detail[-600:]}
    (out / f"forge-report-{lock.model}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    emit(f"asset {archive.name}: {zip_size} bytes, sha256 {zip_sha}")
    emit(f"self-check: {'ok' if ok else 'FAILED'} - {detail}")
    shutil.rmtree(out / f"self-check-{lock.model}", ignore_errors=True)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", required=True)
    parser.add_argument("--library", type=Path, default=ROOT)
    parser.add_argument("--platform", default=ki_lock.host_platform())
    parser.add_argument("--architecture", default=ki_lock.host_architecture())
    parser.add_argument("--prefix", type=Path, required=True, help="an empty scratch directory for the build")
    parser.add_argument("--cache", type=Path, default=None)
    parser.add_argument("--out", type=Path, required=True, help="where the asset, checksum, prebuilt lock and report go")
    parser.add_argument("--tag", required=True, help="the release tag the asset will be uploaded to")
    parser.add_argument("--repository", default=DEFAULT_REPOSITORY)
    parser.add_argument("--python", default=sys.executable)
    args = parser.parse_args(argv)
    lock_path = ki_lock.lock_path(args.library, args.model, args.platform, args.architecture, prebuilt=False)
    if lock_path is None:
        print(json.dumps({"ok": False, "error": f"no build lock for {args.model} {args.platform}-{args.architecture}"}))
        return 2
    report = forge(lock_path, prefix=args.prefix, cache=args.cache, out=args.out, tag=args.tag,
                   repository=args.repository, python=args.python)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
