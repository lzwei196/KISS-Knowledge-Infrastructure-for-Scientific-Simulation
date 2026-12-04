"""Host-owned definition of "installed", in three separate statuses.

Stage 3 of the stabilisation plan (docs/DESKTOP-INSTALL-STABILITY-ASSESSMENT-2026-11-17.md,
section 3.4). A passed preflight, a ``--version`` answer or an interpreter
starting is never "installed". The host decides each status from evidence it
gathered itself:

  software  verified-native | lock-built | probe-only | interpreter-only | stub | failed | not-installed
  contract  passed | failed | unsupported | untested
  science   reproduced | not-reproduced | untested

``verified-native`` needs a product whose bytes match a proven lock, re-hashed
now. ``lock-built`` is a product built here from a lock's pinned inputs whose
build is declared not byte-reproducible (accepted by PE header, closure and
probe). Everything a preflight asserts on its own is at most ``probe-only``.

A preflight that accepted a path which is not a native executable for this
platform (an ELF on Windows, a PDF, a text stub, a Git LFS pointer, an empty
file), or a path it created itself, or a KI path the KI does not ship, is a
false pass. The host rejects it: the final check fails and a saved status that
contains such a pass stops being runnable the next time it is read.

``science`` is ``reproduced`` only when a host-signed acceptance record for the
current KI revision and product exists; no record means ``untested``.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

POLICY = "install-verdict-v1"
ACCEPTANCE_POLICY = "scientific-acceptance-v1"
ACCEPTANCE_FILE = "acceptance.json"

SOFTWARE_STATES = ("verified-native", "lock-built", "user-supplied", "probe-only", "interpreter-only",
                   "stub", "failed", "not-installed")
CONTRACT_STATES = ("passed", "failed", "unsupported", "untested")
# Software states whose product the host recorded and re-hashes on every read.
INSTALLED_STATES = ("verified-native", "lock-built", "user-supplied")
SCIENCE_STATES = ("reproduced", "not-reproduced", "untested")

#: Executable formats that run natively on each platform.
NATIVE = {"windows": {"pe"}, "linux": {"elf"}, "macos": {"macho"}}
#: Binary subjects that are not native products but are not stubs either.
_ACCEPTABLE = {"script", "python-interpreter"}
PLATFORM_NAMES = {"windows": "Windows", "linux": "Linux", "macos": "macOS"}

_LFS_POINTER = b"version https://git-lfs.github.com/spec/v1"
_MACHO = (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xce\xfa\xed\xfe", b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf")
_SCRIPT_SUFFIXES = {".py", ".sh", ".bash", ".bat", ".cmd", ".ps1", ".r", ".jl", ".m", ".pl", ".rb"}
_ARCHIVE_MAGIC = (b"PK\x03\x04", b"\x1f\x8b", b"7z\xbc\xaf\x27\x1c", b"BZh", b"\xfd7zXZ\x00")
_PYTHON_NAME = re.compile(r"python(?:\d(?:\.\d+)?)?w?(?:\.exe)?", re.IGNORECASE)
# A path at line start or after ``at`` / ``:`` / a space; never the slash in a
# relative path such as ``diagnostics/triplets.yaml``.
_ABSOLUTE = re.compile(r"(?<![A-Za-z0-9_.-])(?:[A-Za-z]:[\\/]|/)[^\r\n]+")
_ITEM_SUFFIX = re.compile(r"\s+\((?:\d+\s+\w+|v?[\d.]+[^)]*)\)\s*$", re.IGNORECASE)
_BINARY_WORDS = re.compile(r"binary|binaries|executable|\.exe\b|engine|program|launcher|interpreter|python_env|entry script",
                           re.IGNORECASE)
_IMPORT_WORDS = re.compile(r"\bimport\b|\bmodule\b|\bpackage\b", re.IGNORECASE)
MAX_OUTPUT_BYTES = 4 * 1024 * 1024

LABELS = {
    "installed": "Installed",
    "probe-only": "Preflight passed · software unverified",
    "interpreter-only": "Preflight passed · Python imports only",
    "software-stub": "Not installed · false preflight pass",
    "software-product": "Not installed · product changed",
    "contract-created-path": "Not installed · preflight created its own evidence",
    "contract-unshipped-path": "Not installed · KI path not shipped",
}

_HASH_CACHE: dict[tuple[str, int, int], str] = {}


def host_platform() -> str:
    from . import ki_lock
    return ki_lock.host_platform()


# --------------------------------------------------------------------------- files

def file_kind(path: Path) -> str:
    """What a path really is, by magic bytes first and name second."""
    path = Path(path)
    try:
        info = path.lstat()
    except OSError:
        return "missing"
    if os.path.isdir(path):
        return "directory"
    if _PYTHON_NAME.fullmatch(path.name):
        return "python-interpreter"
    try:
        with path.open("rb") as stream:
            head = stream.read(64)
    except OSError:
        return "unreadable"
    if not head:
        return "empty"
    if head.startswith(b"\x7fELF"):
        return "elf"
    if head.startswith(b"MZ"):
        return "pe"
    if head[:4] in _MACHO:
        return "macho"
    if head.startswith(_LFS_POINTER):
        return "lfs-pointer"
    if head.startswith(b"%PDF"):
        return "pdf"
    if head.startswith(_ARCHIVE_MAGIC):
        return "archive"
    if head.startswith(b"#!"):
        return "script"
    if path.suffix.lower() in _SCRIPT_SUFFIXES:
        return "script"
    if b"\x00" in head:
        return "other-binary"
    try:
        head.decode("utf-8")
    except UnicodeDecodeError:
        return "other-binary"
    return "text"


def describe_kind(kind: str, platform: str) -> str:
    name = PLATFORM_NAMES.get(platform, platform)
    return {
        "elf": f"a Linux ELF binary, not a {name} program",
        "macho": f"a macOS Mach-O binary, not a {name} program",
        "pe": f"a Windows PE program, not a {name} program",
        "pdf": "a PDF document, not a program",
        "text": "a text file, not a program",
        "empty": "an empty file",
        "lfs-pointer": "a Git LFS pointer, not the file it stands for",
        "archive": "an archive, not a program",
        "missing": "missing",
        "directory": "a directory, not a program",
        "unreadable": "unreadable",
        "other-binary": "not a recognised executable format",
        "script": "a script",
        "python-interpreter": "a Python interpreter",
    }.get(kind, kind)


def sha256_of(path: Path) -> tuple[str, int]:
    """Hash a file, remembering the digest by (path, size, mtime) for status polls."""
    path = Path(path)
    info = path.stat()
    key = (str(path), info.st_size, info.st_mtime_ns)
    cached = _HASH_CACHE.get(key)
    if cached is not None:
        return cached, info.st_size
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    if len(_HASH_CACHE) > 256:
        _HASH_CACHE.clear()
    _HASH_CACHE[key] = digest.hexdigest()
    return _HASH_CACHE[key], info.st_size


# ----------------------------------------------------------------- preflight output

def _clean_path(value: str) -> str:
    value = _ITEM_SUFFIX.sub("", value.strip())
    return value.rstrip(".,;:'\"")


def preflight_subjects(text: str) -> list[dict]:
    """What a preflight asserted: the PREFLIGHT_REPORT line, or its OK lines.

    Each subject is ``{"kind", "status", "subject", "source"}``. The structured
    report is preferred; only when a KI prints none are OK lines read, and
    then the check kind is guessed from the line's words.
    """
    report = None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("PREFLIGHT_REPORT="):
            try:
                candidate = json.loads(stripped[len("PREFLIGHT_REPORT="):])
            except ValueError:
                continue
            if isinstance(candidate, dict) and isinstance(candidate.get("checks"), list):
                report = candidate
    subjects: list[dict] = []
    if report is not None:
        for check in report["checks"]:
            if not isinstance(check, dict):
                continue
            subjects.append({"kind": str(check.get("kind") or "run"), "status": str(check.get("status") or ""),
                             "subject": str(check.get("subject") or ""), "critical": bool(check.get("critical")),
                             "source": "report"})
        return subjects
    for line in text.splitlines():
        stripped = line.strip()
        if not (stripped.startswith("OK") or stripped.startswith("[OK]")):
            continue
        body = stripped[4:] if stripped.startswith("[OK]") else stripped[2:]
        if _IMPORT_WORDS.search(body) and not _BINARY_WORDS.search(body):
            subjects.append({"kind": "import", "status": "pass", "subject": body.strip(" :"), "source": "ok-line"})
            continue
        match = _ABSOLUTE.search(body)
        if not match:
            continue
        subject = _clean_path(match.group(0))
        if ":" in subject[2:] and re.search(r"\.exe:[A-Za-z_]", subject):
            # ``python.exe:numpy`` is an import probe, not a path.
            subjects.append({"kind": "import", "status": "pass", "subject": subject, "source": "ok-line"})
            continue
        kind = "binary" if _BINARY_WORDS.search(body[:match.start()] or body) else "data"
        subjects.append({"kind": kind, "status": "pass", "subject": subject, "source": "ok-line"})
    return subjects


def preflight_text(step: dict) -> str:
    """The full retained preflight output when the host kept it, else the detail."""
    evidence = step.get("evidence") if isinstance(step, dict) else None
    output = (evidence or {}).get("output_path")
    if output:
        try:
            path = Path(output)
            if path.is_file() and path.stat().st_size <= MAX_OUTPUT_BYTES:
                return path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
    return str(step.get("detail") or "")


def _under(path: Path, root: Path | None) -> Path | None:
    if root is None:
        return None
    try:
        return Path(os.path.abspath(path)).relative_to(Path(os.path.abspath(root)))
    except ValueError:
        return None


_ANNOTATION = re.compile(r"\s+\([^()]*\)\s*$")


def _strip_annotation(raw: str) -> str:
    """The path part of a subject such as ``C:/ki/tools (20 manifest tools)``."""
    stripped = _ANNOTATION.sub("", raw)
    return stripped if stripped and not Path(raw).exists() and Path(stripped).exists() else raw


def inspect_subjects(subjects: list[dict], *, platform: str, workspace: Path | None,
                     live_root: Path | None, evidence: dict | None) -> list[dict]:
    """Classify every passed path subject against the real files on disk."""
    evidence = evidence or {}
    execution_root = Path(evidence["execution_root"]) if evidence.get("execution_root") else None
    created = set(evidence.get("created_paths") or [])
    rows = []
    for subject in subjects:
        if subject.get("status") != "pass" or subject.get("kind") in {"import", "run"}:
            continue
        raw = subject.get("subject") or ""
        # A KI may annotate a path subject ("<ki>/tools (20 manifest tools)"); the
        # annotation is not part of the path. AquaCrop's lock install was refused
        # as "unshipped" for exactly that on 2026-11-28.
        path = Path(_strip_annotation(raw))
        if not raw or not path.is_absolute():
            rows.append({**subject, "origin": "relative", "file_kind": "unresolved"})
            continue
        row = {**subject, "created": False, "shipped": True}
        relative = _under(path, execution_root)
        if relative is not None:
            # The preflight ran in a retained scratch copy of the live KI.
            posix = relative.as_posix()
            row.update(origin="ki", relative=posix, created=posix in created)
            target = (live_root / relative) if live_root is not None else path
            row["shipped"] = not row["created"] and target.exists()
            row["file_kind"] = file_kind(target if target.exists() else path)
        elif live_root is not None and _under(path, live_root) is not None:
            row.update(origin="ki", relative=_under(path, live_root).as_posix(), file_kind=file_kind(path))
        elif workspace is not None and _under(path, workspace) is not None:
            row.update(origin="workspace", relative=_under(path, workspace).as_posix(), file_kind=file_kind(path))
        else:
            row.update(origin="system", file_kind=file_kind(path))
        rows.append(row)
    return rows


def software_from_rows(rows: list[dict], platform: str) -> tuple[str, str]:
    native = NATIVE.get(platform, set())
    binaries = [r for r in rows if r.get("kind") == "binary"]
    stubs = [r for r in binaries if r["file_kind"] not in native | _ACCEPTABLE]
    if stubs:
        names = "; ".join(f"{r['subject']} is {describe_kind(r['file_kind'], platform)}" for r in stubs[:3])
        return "stub", f"the preflight accepted {names}"
    natives = [r for r in binaries if r["file_kind"] in native]
    if natives:
        return "probe-only", (f"the preflight found {len(natives)} native executable(s) "
                              f"({', '.join(Path(r['subject']).name for r in natives[:3])}) but no lock pins their bytes")
    if binaries:
        return "interpreter-only", ("the preflight only checked scripts or a Python interpreter "
                                    f"({', '.join(Path(r['subject']).name for r in binaries[:3])}); no native product was verified")
    return "probe-only", "the preflight named no executable; nothing beyond its own pass is known"


# ------------------------------------------------------------------ lock products

def lock_product_evidence(status: dict) -> dict | None:
    """The product the lock runner recorded, from the status or its acquire step."""
    product = status.get("lock_product")
    if isinstance(product, dict) and product.get("prefix") and (product.get("path") or product.get("module")):
        return product
    for step in status.get("steps") or []:
        if isinstance(step, dict) and step.get("name") == "acquire[lock]" and step.get("ok"):
            evidence = step.get("evidence") or {}
            observed = evidence.get("product") or {}
            if evidence.get("prefix") and observed.get("path"):
                return {"lock": evidence.get("lock"), "prefix": evidence["prefix"], **observed,
                        "closure": evidence.get("closure") or []}
    return None


def retained_lock_product(previous: dict) -> dict:
    """The lock product a verified status recorded, to carry into a re-verification.

    ``setup_status.begin()`` archives the whole previous document before a new
    verification, so a second Setup over an untouched lock-installed product
    would otherwise reach :func:`evaluate` without ``lock``/``lock_product`` and
    could only call it ``probe-only``. Only a status whose own verdict was an
    installed state carries its product forward; :func:`product_check` re-hashes
    it, so a changed or missing product fails instead of passing as probe-only.
    Returns ``{}`` when there is nothing to retain.
    """
    if not isinstance(previous, dict):
        return {}
    verdict = previous.get("verdict") if isinstance(previous.get("verdict"), dict) else {}
    if verdict.get("software") not in INSTALLED_STATES:
        return {}
    product = lock_product_evidence(previous)
    if product is None:
        return {}
    return {"lock": previous.get("lock") or product.get("lock"), "lock_product": dict(product)}


def product_check(status: dict, lock=None) -> tuple[str | None, str, dict | None]:
    """Re-verify the lock product now. (state, detail, product) or (None, "", None)."""
    product = lock_product_evidence(status)
    if product is None:
        return None, "", None
    identity = product.get("lock") or status.get("lock")
    if product.get("kind") == "package" or product.get("verify") == "package":
        module_file = product.get("module_file")
        interpreter = product.get("interpreter")
        if not module_file or not Path(module_file).is_file():
            return "failed", f"lock package {product.get('module')} is no longer importable from {module_file}", product
        if interpreter and not Path(interpreter).is_file():
            return "failed", f"lock interpreter missing: {interpreter}", product
        digest, _size = sha256_of(Path(module_file))
        if product.get("module_sha256") and digest != product["module_sha256"]:
            return "failed", f"lock package {product.get('module')} changed since the lock install", product
        if lock is not None and lock.identity == identity and not lock.proven:
            return "failed", f"lock {identity} is no longer proven", product
        return "lock-built", (f"package {product.get('module')} installed from the pinned inputs of {identity}; "
                              "import file re-hashed now, bytes of the environment not pinned"), product
    path = Path(product["prefix"]) / product["path"]
    if not path.is_file():
        return "failed", f"lock product missing: {path}", product
    kind = file_kind(path)
    if kind == "lfs-pointer" or (path.suffix.lower() in {".exe", ".dll"} and kind != "pe"):
        return "failed", f"lock product {path.name} is {describe_kind(kind, host_platform())}", product
    missing = [m for m in product.get("closure") or [] if not (Path(product["prefix"]) / m).exists()]
    if missing:
        return "failed", "runtime closure missing: " + ", ".join(missing[:6]), product
    digest, size = sha256_of(path)
    if product.get("sha256") and digest != product.get("sha256"):
        return "failed", (f"lock product {path.name} changed since the lock install: "
                          f"recorded {str(product.get('sha256'))[:16]}…, now {digest[:16]}…"), product
    if product.get("supplied"):
        # The product came from a file the user supplied; the host accepted it by
        # hash or structure, recorded its bytes, and re-hashes them on every read.
        if lock is not None and lock.identity == identity and not getattr(lock, "usable", lock.proven):
            return "failed", f"lock {identity} is no longer usable", product
        how = "; ".join(f"{s.get('filename')} accepted by {s.get('accepted_by')}" for s in product["supplied"][:3])
        return "user-supplied", (f"{path.name} came from a file the user supplied ({how}); "
                                 f"bytes recorded at install and unchanged ({size} bytes)"), product
    if product.get("verify") == "probe":
        if lock is not None and lock.identity == identity and not lock.proven:
            return "failed", f"lock {identity} is no longer proven", product
        return "lock-built", (f"{path.name} was built here from the pinned inputs of {identity}; "
                              "its bytes are not pinned (declared not byte-reproducible)"), product
    if lock is not None and lock.identity == identity:
        if not lock.proven:
            return "failed", f"lock {identity} is no longer proven", product
        if lock.product.sha256 and lock.product.sha256 != digest:
            return "failed", f"lock {identity} now pins different product bytes than the installed {path.name}", product
    return "verified-native", f"{path.name} matches lock {identity} ({size} bytes, re-hashed now)", product


# --------------------------------------------------------------------- science

def _acceptance_authority(workspace: Path) -> Path:
    from . import ki_verification
    return ki_verification._authority(Path(workspace)) / "acceptance"


def record_acceptance(workspace: Path, *, model: str, ki_root: Path, reference_case: str,
                      metrics: dict, ok: bool, product_sha256: str | None = None, summary: str = "") -> dict:
    """Host-internal: write the signed acceptance record of a reference-case run.

    Never exposed as an agent tool. The record binds the KI revision and, when
    a lock product exists, its bytes; either changing makes the record stale.
    """
    from . import ki_verification
    workspace = Path(workspace)
    digest = ki_verification.content_digest(Path(ki_root))
    if not digest:
        raise ValueError("Cannot fingerprint the KI that ran the acceptance case")
    document = {"policy": ACCEPTANCE_POLICY, "scope": "scientific_acceptance", "model": model,
                "workspace": str(workspace), "ki_content_digest": digest, "product_sha256": product_sha256,
                "reference_case": reference_case, "metrics": dict(metrics), "ok": bool(ok),
                "summary": summary, "checked_at": time.time()}
    signed = ki_verification._receipts().sign(_acceptance_authority(workspace), document)
    target = workspace / ACCEPTANCE_FILE
    temporary = target.with_name(target.name + ".tmp")
    temporary.write_text(json.dumps(signed, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, target)
    return signed


def science(workspace: Path | None, *, ki_digest: str | None, product_sha256: str | None) -> tuple[str, str]:
    if workspace is None:
        return "untested", "no acceptance run recorded"
    target = Path(workspace) / ACCEPTANCE_FILE
    try:
        document = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "untested", "no acceptance run recorded"
    try:
        from . import ki_verification
        authentic = isinstance(document, dict) and ki_verification._receipts().verify(
            _acceptance_authority(workspace), document)
    except Exception:  # noqa: BLE001 - an unreadable key store is "not authenticated"
        authentic = False
    if not authentic or document.get("policy") != ACCEPTANCE_POLICY:
        return "untested", "the acceptance record is not authenticated by this host"
    if not ki_digest or document.get("ki_content_digest") != ki_digest:
        return "untested", "the acceptance run predates the current KI revision"
    if product_sha256 and document.get("product_sha256") != product_sha256:
        return "untested", "the acceptance run predates the current product"
    detail = document.get("summary") or f"reference case {document.get('reference_case')}"
    return ("reproduced" if document.get("ok") else "not-reproduced"), detail


# ---------------------------------------------------------------------- verdict

@dataclass
class Verdict:
    software: str
    contract: str
    science: str
    software_detail: str = ""
    contract_detail: str = ""
    science_detail: str = ""
    blocking: str | None = None
    blocking_detail: str = ""
    subjects: list[dict] = field(default_factory=list)
    rows: list[dict] = field(default_factory=list)
    product: dict | None = None
    platform: str = ""

    @property
    def installed(self) -> bool:
        """"Installed" in prose: all three statuses hold."""
        return (self.software in {"verified-native", "lock-built", "user-supplied"} and self.contract == "passed"
                and self.science == "reproduced")

    @property
    def label(self) -> str:
        if self.blocking:
            return LABELS.get(self.blocking, LABELS["software-stub"])
        if self.software in {"verified-native", "lock-built", "user-supplied"} and self.contract == "passed":
            return LABELS["installed"]
        if self.software in {"failed", "not-installed"} or self.contract != "passed":
            return "Verification failed" if self.software == "failed" else "Setup needed"
        if self.software == "interpreter-only":
            return LABELS["interpreter-only"]
        return LABELS["probe-only"]

    def summary(self) -> str:
        return f"software {self.software} · contract {self.contract} · science {self.science}"

    def as_dict(self) -> dict:
        return {"policy": POLICY, "platform": self.platform, "software": self.software,
                "contract": self.contract, "science": self.science,
                "details": {"software": self.software_detail, "contract": self.contract_detail,
                            "science": self.science_detail},
                "blocking": self.blocking, "blocking_detail": self.blocking_detail,
                "label": self.label, "installed": self.installed,
                "subjects": self.subjects[:200], "rows": self.rows[:200], "product": self.product}


def _preflight_step(status: dict) -> dict | None:
    steps = [s for s in status.get("steps") or [] if isinstance(s, dict) and s.get("name") == "preflight"]
    return steps[-1] if steps else None


def evaluate(status: dict, *, workspace: Path | None, live_root: Path | None = None,
             platform: str | None = None, lock=None, platform_support=None,
             text: str | None = None, subjects: list[dict] | None = None) -> Verdict:
    """Decide the three statuses for one saved status document, re-reading disk."""
    platform = platform or host_platform()
    workspace = Path(workspace) if workspace is not None else None
    if live_root is None and workspace is not None:
        live_root = workspace / "ki"
    step = _preflight_step(status)
    if subjects is None:
        subjects = preflight_subjects(text if text is not None else (preflight_text(step) if step else ""))
    rows = inspect_subjects(subjects, platform=platform, workspace=workspace, live_root=live_root,
                            evidence=(step or {}).get("evidence") or {})
    product_state, product_detail, product = product_check(status, lock)
    verdict = Verdict("not-installed", "untested", "untested", subjects=subjects, rows=rows,
                      product=product, platform=platform)
    ok = bool(status.get("ok"))
    if step is None:
        verdict.contract, verdict.contract_detail = "untested", "no preflight was recorded"
        if platform_support is not None and not getattr(platform_support, "supported", True):
            from . import ki_platform_lint
            verdict.contract, verdict.contract_detail = "unsupported", ki_platform_lint.explain(platform_support)
    elif not step.get("ok"):
        verdict.contract, verdict.contract_detail = "failed", str(step.get("detail") or "preflight failed")[:400]
    else:
        created = [r for r in rows if r.get("created")]
        unshipped = [r for r in rows if r.get("origin") == "ki" and not r.get("shipped") and not r.get("created")]
        if created:
            verdict.contract = "failed"
            verdict.contract_detail = ("the preflight created and then accepted " +
                                       ", ".join(r["relative"] for r in created[:3]))
            verdict.blocking, verdict.blocking_detail = "contract-created-path", verdict.contract_detail
        elif unshipped:
            verdict.contract = "failed"
            verdict.contract_detail = ("the preflight accepted KI path(s) the KI does not ship: " +
                                       ", ".join(r["relative"] for r in unshipped[:3]))
            verdict.blocking, verdict.blocking_detail = "contract-unshipped-path", verdict.contract_detail
        else:
            verdict.contract, verdict.contract_detail = "passed", "the KI's own preflight passed from its pristine copy"
    if product_state is not None:
        verdict.software, verdict.software_detail = product_state, product_detail
        if product_state == "failed" and verdict.blocking is None:
            verdict.blocking, verdict.blocking_detail = "software-product", product_detail
    elif not ok and step is None:
        verdict.software, verdict.software_detail = "not-installed", "no verification has been recorded"
    elif not ok:
        verdict.software, verdict.software_detail = "failed", "the last verification did not pass"
    else:
        verdict.software, verdict.software_detail = software_from_rows(rows, platform)
    if verdict.software == "stub":
        verdict.software_detail = "false pass: " + verdict.software_detail
        if verdict.blocking is None:
            verdict.blocking, verdict.blocking_detail = "software-stub", verdict.software_detail
    elif ok and verdict.contract == "passed" and product_state is None:
        # A stub hiding behind a passed preflight is also a stub when the
        # binary subject came from the structured report (checked above);
        # nothing more to do here.
        pass
    verdict.science, verdict.science_detail = science(
        workspace, ki_digest=status.get("ki_content_digest"),
        product_sha256=(product or {}).get("sha256") if verdict.software == "verified-native" else None)
    return verdict


def false_pass(step, *, workspace: Path | None, live_root: Path | None, platform: str | None = None) -> str | None:
    """Why a passing preflight Step is a false pass, or None. For the project gate."""
    if not getattr(step, "ok", False):
        return None
    status = {"ok": True, "steps": [{"name": "preflight", "ok": True, "detail": getattr(step, "detail", ""),
                                     "evidence": dict(getattr(step, "evidence", {}) or {})}]}
    verdict = evaluate(status, workspace=workspace, live_root=live_root, platform=platform)
    return verdict.blocking_detail if verdict.blocking else None


def status_fields(verdict: Verdict) -> dict:
    """Fields a status read adds for the UI, the agent prompt and reports."""
    return {"verdict": verdict.as_dict()}


# -------------------------------------------------------------------------- CLI

def report(workroot: Path, *, library: Path | None = None, platform: str | None = None) -> list[dict]:
    """Read-only: the three statuses of every workspace under ``workroot``."""
    from . import ki_lock
    rows = []
    for child in sorted(Path(workroot).iterdir()):
        status_path = child / "status.json"
        if not child.is_dir() or not status_path.is_file():
            continue
        try:
            status = json.loads(status_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            rows.append({"workspace": child.name, "error": str(error)})
            continue
        model = status.get("model") or child.name
        lock = None
        if library is not None and model:
            try:
                lock = ki_lock.find(Path(library), model)
            except Exception:  # noqa: BLE001 - a broken lock means no lock for this report
                lock = None
        verdict = evaluate(status, workspace=child, platform=platform, lock=lock)
        rows.append({"workspace": child.name, "model": model, "saved_ok": bool(status.get("ok")),
                     "saved_label": "ok" if status.get("ok") else "not ok", **verdict.as_dict()})
    return rows


def main(argv: list[str] | None = None) -> int:
    import argparse
    parser = argparse.ArgumentParser(description="Read-only three-status verdict for installed workspaces.")
    parser.add_argument("--workroot", default=str(Path.home() / "kiss"))
    parser.add_argument("--library", default=None, help="library root holding kiss/locks")
    parser.add_argument("--platform", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    rows = report(Path(args.workroot), library=Path(args.library) if args.library else None, platform=args.platform)
    if args.json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
        return 0
    for row in rows:
        if "error" in row:
            print(f"{row['workspace']:<16} unreadable status: {row['error']}")
            continue
        print(f"{row['model']:<16} saved {row['saved_label']:<6} software {row['software']:<16} "
              f"contract {row['contract']:<11} science {row['science']:<14} {row['label']}")
        if row["blocking"]:
            print(f"{'':<16} {row['blocking']}: {row['blocking_detail']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
