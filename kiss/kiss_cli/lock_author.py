"""The agent in repair mode: it may author a candidate lock; the host proves and installs it.

Stage 5 of the stabilisation plan (docs/DESKTOP-INSTALL-STABILITY-ASSESSMENT-2026-11-17.md).
The LLM's value is research and authoring: finding the official release, the
exact URL, the right build steps. Its failure mode is improvising on the
user's machine and declaring success. In repair mode the agent cannot
install anything. It submits a candidate lock document; the host

  1. validates it against the lock schema (``ki_lock.validate``),
  2. lints it for what an agent must not smuggle in (unpinned inputs, shell
     tools from PATH, host paths, its own interpreter, a product without a probe),
  3. proves it from an empty scratch prefix with the same runner the Desktop
     uses (``lock_install.prove``), downloading only the pinned artifacts,
  4. records the proven lock in the workspace with a host signature, and
  5. installs from that lock through the ordinary deterministic route.

Nothing the agent writes is ever trusted as proven: a workspace lock counts
only while its host receipt verifies and matches the file's bytes.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
import uuid
from pathlib import Path

from . import ki_lock, lock_install

CANDIDATE_FILE = ".geoforge/candidate-lock.yaml"
LOCKS_DIR = ".geoforge/locks"
PROOF_DIR = ".geoforge/lock-proof"
CACHE_DIR = "binaries/" + lock_install.CACHE_DIR   # shared with the real install prefix's cache
MAX_INSPECT_BYTES = 1024 * 1024 * 1024
RECEIPT_SCOPE = "agent_lock_proved_by_host"
MAX_CANDIDATE_BYTES = 256 * 1024

_HOST_PATH = re.compile(r"(?<![A-Za-z0-9])(?:[A-Za-z]:[\\/]|/home/|/Users/|\\\\Users\\\\)")
_ALLOWED_COMMAND_HEADS = ("$PYTHON", "$PREFIX/.toolchain/")


class CandidateError(ValueError):
    """The candidate is not acceptable; the message says exactly why."""


# ------------------------------------------------------------------------- lint

def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def lint(doc: dict, *, model: str, platform: str, architecture: str) -> list[str]:
    """Why an agent's candidate lock is not acceptable; empty when it is."""
    problems: list[str] = []
    if not isinstance(doc, dict):
        return ["the candidate must be a YAML mapping"]
    doc = dict(doc)
    manual_candidate = any(isinstance(raw, dict) and raw.get("kind") == "manual" for raw in doc.get("artifacts") or [])
    declared_status = doc.get("status")
    doc["status"] = "manual" if manual_candidate else "draft"
    lock, errors = ki_lock.validate(doc)
    problems.extend(errors)
    if doc.get("model") != model:
        problems.append(f"model must be {model!r}, not {doc.get('model')!r}")
    if doc.get("platform") != platform or doc.get("architecture") != architecture:
        problems.append(f"the lock must target this host: platform {platform}, architecture {architecture}")
    for group in ("artifacts", "toolchain"):
        for index, raw in enumerate(doc.get(group) or []):
            if isinstance(raw, dict) and raw.get("size") is None and raw.get("kind") != "manual":
                problems.append(f"{group}[{index}] ({raw.get('name')}): size is required; "
                                "read it from the download you verified")
            if isinstance(raw, dict) and isinstance(raw.get("url"), str):
                url = raw["url"]
                if not url.startswith("https://"):
                    problems.append(f"{group}[{index}]: only https URLs are accepted")
                if re.search(r"/(latest|master|main|HEAD)(/|$|\.)", url):
                    problems.append(f"{group}[{index}]: {url} is not a versioned URL; pin a release or a commit")
    build = doc.get("build")
    steps = build.get("steps") if isinstance(build, dict) else (build or [])
    for index, step in enumerate(steps or []):
        command = step.get("command") if isinstance(step, dict) else None
        head = command[0] if isinstance(command, list) and command and isinstance(command[0], str) else ""
        if head and not head.startswith(_ALLOWED_COMMAND_HEADS):
            problems.append(f"build.steps[{index}]: commands must run $PYTHON or a pinned toolchain under "
                            f"$PREFIX/.toolchain/, not {head!r} from PATH")
        if isinstance(command, list) and any(isinstance(part, str) and re.search(r"[|&;><`]", part) for part in command):
            problems.append(f"build.steps[{index}]: shell operators are not interpreted; give one argv")
    python = doc.get("python")
    if isinstance(python, dict) and python.get("interpreter"):
        problems.append("python.interpreter is not accepted from an agent; the host binds the workspace interpreter")
    product = doc.get("product") if isinstance(doc.get("product"), dict) else {}
    manual = any(isinstance(raw, dict) and raw.get("kind") == "manual" for raw in doc.get("artifacts") or [])
    if (product.get("kind", "file") == "file" and product.get("version_probe") is None
            and product.get("python_probe") is None and not manual):
        problems.append("product needs a version_probe (arguments the product answers) or a python_probe, "
                        "so the proof means more than a file existing")
    if manual and declared_status not in {"manual", "draft", None}:
        problems.append("a lock with a manual artifact must have status: manual")
    if product.get("sha256") or product.get("size"):
        problems.append("do not pre-fill product.sha256/size; the host records what the proof observes")
    if product.get("observed_example") or product.get("observed_probe_output"):
        problems.append("do not pre-fill observed_* fields; the host records them")
    for text in _strings(doc):
        if _HOST_PATH.search(text):
            problems.append(f"host path in the candidate: {text[:80]!r}; use $PREFIX, $PREFIX_POSIX and $PYTHON")
            break
    provenance = doc.get("provenance") if isinstance(doc.get("provenance"), dict) else {}
    if not str(provenance.get("method") or "").strip() or not str(provenance.get("source") or provenance.get("upstream") or "").strip():
        problems.append("provenance.method and provenance.source (the official page or repository) are required")
    return sorted(set(problems))


def parse(text: str) -> dict:
    import yaml
    if not isinstance(text, str) or not text.strip():
        raise CandidateError("the candidate lock is empty")
    if len(text.encode("utf-8")) > MAX_CANDIDATE_BYTES:
        raise CandidateError("the candidate lock is too large")
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise CandidateError(f"the candidate is not valid YAML: {error}") from None
    if not isinstance(doc, dict):
        raise CandidateError("the candidate must be a YAML mapping")
    return doc


# ------------------------------------------------------------------------ proof

def _receipts():
    from . import ki_verification
    return ki_verification._receipts()


def _authority(workspace: Path) -> Path:
    from . import ki_verification
    return ki_verification._authority(Path(workspace)) / "agent-locks"


def lock_file(workspace: Path, model: str, platform: str, architecture: str) -> Path:
    return Path(workspace) / LOCKS_DIR / model / f"{platform}-{architecture}.yaml"


def receipt_file(path: Path) -> Path:
    return path.with_name(path.name + ".receipt.json")


def prove(doc: dict, *, workspace: Path, model: str, platform: str, architecture: str, python: str,
          env: dict | None, provider: str, emit=None, install_pins=True) -> dict:
    """Validate, lint, prove from an empty prefix, record with a host receipt.

    Returns the report. ``report["lock"]`` is the recorded workspace lock path
    when the proof passed. Raises CandidateError for a rejected candidate.
    """
    import yaml
    from . import install
    say = emit or (lambda _line: None)
    workspace = Path(workspace)
    problems = lint(doc, model=model, platform=platform, architecture=architecture)
    if problems:
        raise CandidateError("candidate lock rejected:\n- " + "\n- ".join(problems))
    candidate = dict(doc)
    manual_candidate = any(isinstance(raw, dict) and raw.get("kind") == "manual" for raw in candidate.get("artifacts") or [])
    candidate["status"] = "manual" if manual_candidate else "draft"
    lock, errors = ki_lock.validate(candidate)
    if lock is None:
        raise CandidateError("candidate lock rejected:\n- " + "\n- ".join(errors))
    if manual_candidate:
        # Gated software: the host cannot download it. The candidate is recorded as a
        # manual lock; the install route asks the user for the file and verifies it.
        candidate["provenance"] = {**candidate.get("provenance", {}), "authored_by": f"setup agent ({provider})",
                                   "proved": {"date": time.strftime("%Y-%m-%d"),
                                              "method": "schema and lint only; a manual lock is verified when the user supplies the file"}}
        path = record(workspace, candidate, model=model, platform=platform, architecture=architecture)
        say(f"Manual lock recorded as {path.relative_to(workspace).as_posix()}; GeoForge will ask for the file.\n")
        return {"ok": True, "manual": True, "lock": str(path), "identity": ki_lock.load(path).identity,
                "step": "manual lock recorded", "verify": "", "observed": {}, "artifact_sizes": {}, "attempt": None}
    attempt = workspace / PROOF_DIR / uuid.uuid4().hex[:12]
    attempt.mkdir(parents=True, exist_ok=False)
    prefix = attempt / "prefix"
    cache = workspace / CACHE_DIR
    (attempt / "candidate.yaml").write_text(yaml.safe_dump(candidate, sort_keys=False, width=120), encoding="utf-8")
    say(f"Proving the candidate lock from an empty prefix: {attempt.name}\n")
    if install_pins and lock.python_requirements:
        pinned = install.install_python_deps(lock.python_requirements, python, env=env)
        say(f"  pinned Python requirements: {pinned.mark} {pinned.detail}\n")
        if not pinned.ok:
            raise CandidateError(f"pinned Python requirements did not install: {pinned.detail}")
    report = lock_install.prove(lock, prefix, python, env, cache=cache, emit=lambda line: say("  " + line.rstrip() + "\n"))
    report.update(attempt=str(attempt), candidate=str(attempt / "candidate.yaml"))
    (attempt / "report.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    if not report["ok"]:
        raise CandidateError("the candidate did not prove: " + str(report.get("verify") or report.get("step"))[:1500])
    observed = report["observed"]
    proven = dict(candidate)
    proven["status"] = "proven"
    product = dict(proven["product"])
    if lock.product.kind == "package":
        product["observed_example"] = {"module_sha256": observed.get("module_sha256"), "module_size": observed.get("module_size")}
    elif lock.product.verify == "probe":
        product["observed_example"] = {"sha256": observed["sha256"], "size": observed["size"]}
    else:
        product["sha256"], product["size"] = observed["sha256"], observed["size"]
    for key in ("probe_output", "python_probe_output"):
        if observed.get(key):
            product[f"observed_{key}"] = str(observed[key]).replace(str(prefix), "$PREFIX")[:400]
    proven["product"] = product
    for group in ("artifacts", "toolchain"):
        for raw in proven.get(group) or []:
            size = report["artifact_sizes"].get(raw.get("name"))
            if size is not None:
                raw["size"] = size
    proven["provenance"] = {**proven.get("provenance", {}),
                            "authored_by": f"setup agent ({provider})",
                            "proved": {"date": time.strftime("%Y-%m-%d"), "method": "host lock_install.prove, empty prefix",
                                       "scope": "proof of acquisition and product in a scratch prefix; not an installation, "
                                                "not scientific acceptance"}}
    path = record(workspace, proven, model=model, platform=platform, architecture=architecture)
    report["lock"] = str(path)
    report["identity"] = ki_lock.load(path).identity
    say(f"Candidate proved; recorded as {path.relative_to(workspace).as_posix()} with a host receipt.\n")
    return report


def record(workspace: Path, proven: dict, *, model: str, platform: str, architecture: str) -> Path:
    """Write the proven lock and its host receipt; host-internal, never an agent tool."""
    import yaml
    path = lock_file(workspace, model, platform, architecture)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump(proven, sort_keys=False, width=120)
    path.write_text(text, encoding="utf-8", newline="\n")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    receipt = _receipts().sign(_authority(workspace), {
        "scope": RECEIPT_SCOPE, "model": model, "platform": platform, "architecture": architecture,
        "lock_sha256": digest, "recorded_at": time.time()})
    receipt_file(path).write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    return path


def find(workspace: Path, model: str, platform: str | None = None, architecture: str | None = None):
    """The workspace's host-proved agent lock, or None. Never raises; never trusts an unsigned file."""
    platform = platform or ki_lock.host_platform()
    architecture = architecture or ki_lock.host_architecture()
    path = lock_file(workspace, model, platform, architecture)
    try:
        if not path.is_file():
            return None
        receipt = json.loads(receipt_file(path).read_text(encoding="utf-8"))
        if (not _receipts().verify(_authority(workspace), receipt) or receipt.get("scope") != RECEIPT_SCOPE
                or receipt.get("model") != model
                or receipt.get("lock_sha256") != hashlib.sha256(path.read_bytes()).hexdigest()):
            return None
        lock = ki_lock.load(path)
        return lock if lock.host_installable else None
    except Exception:  # noqa: BLE001 - any doubt means "no lock"
        return None


def describe(workspace: Path, model: str, platform: str | None = None, architecture: str | None = None) -> dict | None:
    lock = find(workspace, model, platform, architecture)
    if lock is None:
        return None
    return {"present": True, "usable": True, "source": "workspace", "path": lock.path.name, "status": lock.status,
            "identity": lock.identity, "artifacts": len(lock.artifacts), "toolchain": len(lock.toolchain),
            "build_steps": len(lock.build), "python_pins": len(lock.python_requirements or []),
            "product_kind": lock.product.kind, "verify": lock.product.verify, "errors": [],
            "authored_by": lock.provenance.get("authored_by")}


# ------------------------------------------------------------------ research aid

def inspect(url: str, *, workspace: Path, env: dict | None) -> dict:
    """Download a candidate artifact once, host-side, and report what the agent needs to pin it.

    The file lands in the workspace lock cache under the name the proof will
    look for, so a proof that pins these bytes does not download again.
    """
    import tarfile
    import zipfile
    from urllib.parse import urlsplit
    if not isinstance(url, str) or not url.startswith("https://") or len(url) > 2000:
        raise CandidateError("inspect_download accepts one https URL")
    cache = Path(workspace) / CACHE_DIR
    cache.mkdir(parents=True, exist_ok=True)
    name = Path(urlsplit(url).path).name or "download"
    temporary = cache / f"inspect-{uuid.uuid4().hex[:8]}-{name}"
    try:
        lock_install._download(url, temporary, env, limit=MAX_INSPECT_BYTES)
        digest, size = lock_install.sha256_of(temporary)
        target = cache / f"{digest[:16]}-{name}"
        if target.exists():
            temporary.unlink()
        else:
            os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    head = target.read_bytes()[:8] if size else b""
    kind = ("pe" if head.startswith(b"MZ") else "elf" if head.startswith(b"\x7fELF") else
            "lfs-pointer" if head.startswith(lock_install._LFS_POINTER[:8]) else "other")
    members: list[str] = []
    if zipfile.is_zipfile(target):
        kind = "zip"
        with zipfile.ZipFile(target) as zf:
            members = [i.filename for i in zf.infolist()][:200]
    elif tarfile.is_tarfile(target):
        kind = "tar"
        with tarfile.open(target) as tf:
            members = [m.name for m in tf][:200]
    return {"url": url, "sha256": digest, "size": size, "kind": kind, "members": members,
            "cached_as": target.name,
            "note": "pin exactly these sha256 and size; product.path must match the archive layout"}


# --------------------------------------------------------------------- guidance

EXAMPLE = """kiss_lock_version: 1
model: MODEL
platform: PLATFORM
architecture: ARCH
status: draft
generated: 'YYYY-MM-DD'
provenance:
  method: how you found and verified these inputs
  source: https://the-official-page-or-repository
artifacts:
- name: release
  kind: archive            # archive | file | wheel
  url: https://.../versioned/download.zip
  sha256: <64 hex of the file you downloaded and inspected>
  size: <bytes>
  extract: true
  strip_components: 0      # optional; into: subdir  (optional)
toolchain: []              # same shape; staged under $PREFIX/.toolchain/<name>
build:
  steps: []                # each: {command: [$PREFIX/.toolchain/x/tool.exe, ...] or [$PYTHON, -m, ...], cwd, env, timeout}
product:
  path: bin/model.exe      # relative to the install prefix (the archive's layout)
  version_probe: ['--version']
  expect_output: 'Model 1\\.2'
  runtime_closure: []      # DLLs and data the product needs, relative paths
python:
  requirements: []         # pinned name==version only, when the KI needs Python packages
"""


def guidance(*, model: str, platform: str, architecture: str, cli: bool, candidate_path: str) -> str:
    example = EXAMPLE.replace("MODEL", model).replace("PLATFORM", platform).replace("ARCH", architecture)
    text = (
        "\n\n[REPAIR MODE: AUTHOR A LOCK, DO NOT INSTALL]\n"
        "In this mode you do not install, build, download or place software, and you do not edit "
        "the KI. Your task is research and authoring: find the official, versioned download (or "
        "source commit) of the software this KI needs for this exact host, verify its bytes, and "
        "write a complete installation lock. GeoForge then proves your lock from an EMPTY prefix "
        "with its own deterministic runner, records the proof, and installs from it. If the proof "
        "fails you get the exact reason; fix the lock and submit again.\n"
        "Rules the host enforces: https URLs that name a version or commit (never latest/master); "
        "sha256 and size for every artifact; build commands only through $PYTHON or a toolchain you "
        "pin under $PREFIX/.toolchain/ (nothing from PATH, no shell); no absolute paths; no "
        "python.interpreter; a product with a version_probe (or python_probe) whose expect_output "
        "you observed; pinned Python requirements (==version). Leave product.sha256/size empty: "
        "the host records what the proof observes.\n"
        "Lock document shape:\n" + example +
        "A denied install command is a boundary, not a request to disguise it.\n")
    if cli:
        return text + (f"Write the lock to {candidate_path} (inside the setup workspace) and end your turn. "
                       "GeoForge reads, validates, proves and installs it after your tools stop.\n")
    return text + 'Submit it with propose_lock({"lock_yaml": "<the YAML document>"}); the result says proven or exactly why not.\n'
