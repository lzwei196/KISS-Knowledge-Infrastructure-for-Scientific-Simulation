"""Platform honesty for KI installation contracts.

A KI's ``preflight_check.py`` is the contract the host finally judges an
installation by. Most were authored on Linux: they call ``ldd``, expect ELF
binaries or ``.so`` files, assemble ``venv/bin/python`` by hand, or require
``wine``. On Windows these are not installation failures to repair with
another agent attempt; they are contract errors, and the honest answer is
"not available on this platform until the KI contract is fixed".

This module reads the contract and the platform manifest, never runs them,
and classifies one KI for one platform:

* ``unsupported``: at least one blocking finding for that platform.
* ``declared``: a recipe or manual route exists and nothing blocks.
* ``undeclared``: no route is declared for that platform and nothing blocks.

Findings are heuristic text matches with line numbers so a KI author can act
on them. Three things downgrade a static block to a warning, because only a
real run can then decide:

* a platform guard (``sys.platform``, ``os.name``, ``platform.system()``)
  within a few lines of the match;
* a Windows alternative in the same file for the same concern
  (``Scripts/python`` beside ``bin/python``, ``Lib/site-packages`` beside the
  POSIX layout, ``.dll`` beside ``.so``);
* a recorded pass on that platform: the KI's own ``docs/install.<platform>.md``
  records an installed attempt or is a hand-written build record, or its
  platform-specific manifest is marked ``observed`` or ``partial``. Recorded
  evidence outranks a static reading.

Author-local paths (``KISSPATH_HOME``, ``KISSPATH_INTERNAL_NOT_SHIPPED``) are
portability, which doctor's hardcoded-paths gate owns; they are warnings here.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re
import sys

try:
    import yaml
except ImportError:  # pragma: no cover - PyYAML is a hard dependency elsewhere
    yaml = None

# libyaml's C safe loader when PyYAML has it: the same documents as SafeLoader, read several
# times faster (every chat turn reads the status of every KI)
_YAML_LOADER = (getattr(yaml, "CSafeLoader", None) or yaml.SafeLoader) if yaml is not None else None

PLATFORMS = ("windows", "macos", "linux")
BLOCK, WARN, INFO = "block", "warn", "info"
PLATFORM_LABELS = {"windows": "Windows", "macos": "macOS", "linux": "Linux"}
PREFLIGHT = "preflight_check.py"
GUARD_LINES = 12
_GUARD = re.compile(r"sys\.platform|os\.name|platform\.system\(\)|platform\.machine\(\)")
_RECORDED_NOTE = re.compile(r"Latest recorded attempt: \*\*installed\*\*")
_GENERATED_NOTE = re.compile(r"Latest recorded attempt: \*\*[a-z_-]+\*\*")
_RECORDED_VERIFIED = {"observed", "partial"}

# (code, pattern, platforms it blocks, explanation, Windows-alternative marker that downgrades it)
_RULES: tuple[tuple[str, re.Pattern[str], frozenset[str], str, re.Pattern[str] | None], ...] = (
    ("linux-linker-probe", re.compile(r"(?<![\w.])ldd(?![\w])"), frozenset({"windows", "macos"}),
     "runs `ldd`, a Linux-only linker probe", None),
    ("posix-shared-library", re.compile(r"\.so\b(?:\.\d+)*|LD_PRELOAD|LD_LIBRARY_PATH|/lib/x86_64-linux-gnu|/usr/lib/"),
     frozenset({"windows"}), "expects a POSIX shared library or loader path", re.compile(r"\.dll\b")),
    ("linux-shared-library", re.compile(r"LD_PRELOAD|/lib/x86_64-linux-gnu"), frozenset({"macos"}),
     "expects a Linux loader path", None),
    ("posix-interpreter-path", re.compile(r"(?<!KISSPATH_PYTHON_ENV)/bin/(?:python3?|julia|Rscript|octave)\b"),
     frozenset({"windows"}), "assembles a POSIX `bin/` interpreter path instead of the mapped KISSPATH_PYTHON_ENV token",
     re.compile(r"Scripts[/\\\\]+(?:python|julia|Rscript|octave)")),
    ("posix-site-packages", re.compile(r"lib/python3\.\d+/site-packages"), frozenset({"windows"}),
     "hard-codes a POSIX site-packages layout", re.compile(r"Lib[/\\\\]+site-packages")),
    ("elf-expectation", re.compile(r"x7fELF|\bELF\b"), frozenset({"windows", "macos"}),
     "expects an ELF binary", re.compile(r"\bPE32?\b|\bMZ\b")),
    ("wine-required", re.compile(r"(?<![\w])wine(?![\w])"), frozenset({"windows"}),
     "requires `wine` to run a Windows binary on a non-Windows host", None),
    ("proc-filesystem", re.compile(r"/proc/"), frozenset({"windows", "macos"}),
     "reads the Linux /proc filesystem", None),
)
_WARN_RULES: tuple[tuple[str, re.Pattern[str], frozenset[str], str], ...] = (
    ("posix-shell", re.compile(r"\[\s*[\"'](?:bash|sh)[\"']|chmod \+x|\.sh[\"']"), frozenset({"windows"}),
     "invokes a POSIX shell script"),
    ("not-shipped-path", re.compile(r"KISSPATH_INTERNAL_NOT_SHIPPED"), frozenset(PLATFORMS),
     "references a path the KI marks as not shipped; only known _work layouts are remapped"),
    ("author-home-path", re.compile(r"KISSPATH_HOME/"), frozenset(PLATFORMS),
     "references a file under the author's home directory"),
)
_EXTENSIONLESS = re.compile(r"KISSPATH_BINARIES/[^\"'\s]*?/([A-Za-z0-9_-]+)[\"']")


@dataclass(frozen=True)
class Finding:
    code: str
    severity: str
    platform: str
    detail: str
    line: int | None = None

    def to_dict(self) -> dict:
        return {"code": self.code, "severity": self.severity, "platform": self.platform,
                "detail": self.detail, "line": self.line}


@dataclass
class Verdict:
    ki: str
    platform: str
    status: str
    route: str
    manifest: str | None
    findings: list[Finding] = field(default_factory=list)
    recorded_pass: str | None = None

    @property
    def blocking(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == BLOCK]

    @property
    def supported(self) -> bool:
        return self.status != "unsupported"

    def to_dict(self) -> dict:
        return {"ki": self.ki, "platform": self.platform, "status": self.status,
                "route": self.route, "manifest": self.manifest,
                "recorded_pass": self.recorded_pass,
                "blocking": len(self.blocking),
                "findings": [f.to_dict() for f in self.findings]}


def host_platform() -> str:
    return {"win32": "windows", "darwin": "macos"}.get(
        sys.platform, "linux" if sys.platform.startswith("linux") else "")


def platform_manifest_path(ki_root: Path, platform: str) -> Path | None:
    """A manifest written for exactly this platform, or None."""
    ki_root = Path(ki_root)
    architectures = ("x86_64", "arm64") if platform != "macos" else ("arm64", "x86_64")
    for arch in architectures:
        candidate = ki_root / f"kiss.{platform}.{arch}.yaml"
        if candidate.is_file():
            return candidate
    candidate = ki_root / f"kiss.{platform}.yaml"
    return candidate if candidate.is_file() else None


def manifest_path(ki_root: Path, platform: str, *, legacy: Path | None = None) -> Path | None:
    """The manifest the host would use on ``platform``, independent of this host."""
    specific = platform_manifest_path(ki_root, platform)
    if specific is not None:
        return specific
    generic = Path(ki_root) / "kiss.yaml"
    if generic.is_file():
        return generic
    if legacy is not None and Path(legacy).is_file():
        return Path(legacy)
    return None


def _load_yaml(path: Path) -> dict:
    if yaml is None:
        return {}
    try:
        doc = yaml.load(path.read_text(encoding="utf-8", errors="replace"), Loader=_YAML_LOADER)
    except Exception:  # noqa: BLE001 - an unparseable manifest is reported, not raised
        return {}
    return doc if isinstance(doc, dict) else {}


SUPPORT_FILE = ("kiss", "platform_support.yaml")


def support_file(ki_root: Path) -> Path | None:
    """The library's platform declaration file for a KI under ``<library>/models/<KI>``."""
    root = Path(ki_root)
    if root.parent.name != "models":
        return None
    return root.parent.parent.joinpath(*SUPPORT_FILE)


def declared_unsupported(ki_root: Path, platform: str, name: str | None = None) -> str | None:
    """Stage 8: the library's reason this KI is unsupported on ``platform`` by declaration, or None.

    `kiss/platform_support.yaml` lists models whose upstream has no build for a
    platform at all; declaring that is more honest than repairing a preflight
    so that it stops mentioning Linux.
    """
    path = support_file(ki_root)
    if path is None or not path.is_file():
        return None
    doc = _load_yaml(path)
    entries = ((doc.get("unsupported") or {}).get(platform) or {}) if isinstance(doc, dict) else {}
    entry = entries.get(name or Path(ki_root).name) if isinstance(entries, dict) else None
    if entry is None:
        return None
    reason = entry.get("reason") if isinstance(entry, dict) else entry
    return str(reason or "declared unsupported by the library")


def recorded_pass(ki_root: Path, platform: str) -> str | None:
    """Why a recorded installation on ``platform`` exists, or None."""
    ki_root = Path(ki_root)
    note = ki_root / "docs" / f"install.{platform}.md"
    try:
        text = note.read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    if _RECORDED_NOTE.search(text):
        return f"docs/install.{platform}.md records an installed attempt"
    if text.strip() and not _GENERATED_NOTE.search(text):
        # A hand-written note documents an observed build (gui._recorded_platform_install
        # reads it the same way); a generated note with another outcome is not a pass.
        return f"docs/install.{platform}.md documents an installation by hand"
    specific = platform_manifest_path(ki_root, platform)
    if specific is not None:
        verified = str(_load_yaml(specific).get("verified") or "").strip().lower()
        if verified in _RECORDED_VERIFIED:
            return f"{specific.name} is marked verified: {verified}"
    return None


def _guarded(lines: list[str], index: int) -> bool:
    start = max(0, index - GUARD_LINES)
    return any(_GUARD.search(line) for line in lines[start:index + 1])


def _scan_preflight(text: str, platform: str) -> list[Finding]:
    lines = text.splitlines()
    findings: list[Finding] = []
    seen: set[tuple[str, int]] = set()
    has_exe = ".exe" in text
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        for code, pattern, blocked_on, why, alternative in _RULES:
            if platform not in blocked_on or not pattern.search(line):
                continue
            key = (code, index + 1)
            if key in seen:
                continue
            seen.add(key)
            if _guarded(lines, index):
                severity, note = WARN, " (platform-guarded nearby; a real run decides)"
            elif alternative is not None and alternative.search(text):
                severity, note = WARN, " (a Windows alternative exists in the same file)"
            else:
                severity, note = BLOCK, ""
            findings.append(Finding(code, severity, platform, f"{why}{note}: {stripped[:120]}", index + 1))
        for code, pattern, applies, why in _WARN_RULES:
            if platform in applies and pattern.search(line) and (code, index + 1) not in seen:
                seen.add((code, index + 1))
                findings.append(Finding(code, WARN, platform, f"{why}: {stripped[:120]}", index + 1))
        if platform == "windows" and not has_exe:
            match = _EXTENSIONLESS.search(line)
            if match and "." not in match.group(1) and ("extensionless-executable", index + 1) not in seen:
                seen.add(("extensionless-executable", index + 1))
                findings.append(Finding(
                    "extensionless-executable", WARN, platform,
                    f"expects an extensionless executable and never mentions `.exe`: {stripped[:120]}",
                    index + 1))
    return findings


def _scan_manifest(doc: dict, platform: str) -> list[Finding]:
    findings: list[Finding] = []
    binary_type = str(doc.get("binary_type") or "").strip().lower()
    if platform == "windows" and binary_type.startswith(("elf", "mach-o")):
        findings.append(Finding("manifest-binary-type", BLOCK, platform,
                                f"manifest `binary_type: {doc.get('binary_type')}` cannot run on Windows"))
    elif platform == "macos" and binary_type == "elf":
        findings.append(Finding("manifest-binary-type", BLOCK, platform,
                                f"manifest `binary_type: {doc.get('binary_type')}` cannot run on macOS"))
    acquire = doc.get("acquire") if isinstance(doc.get("acquire"), dict) else {}
    url = str(acquire.get("url") or "")
    if platform == "windows" and re.search(r"linux", url, re.IGNORECASE):
        findings.append(Finding("manifest-linux-archive", BLOCK, platform,
                                f"manifest downloads a Linux archive: {url[:120]}"))
    verified = str(doc.get("verified") or "").strip().lower()
    notes = str(doc.get("notes") or "")
    if verified and verified != "observed" and re.search(r"\bOBSERVED\b", notes):
        findings.append(Finding("verified-notes-disagree", INFO, platform,
                                f"`verified: {verified}` while the notes claim an OBSERVED installation"))
    return findings


def _route(doc: dict | None, meta: dict | None) -> str:
    if doc is not None:
        acquire = doc.get("acquire") if isinstance(doc.get("acquire"), dict) else {}
        strategy = str(acquire.get("strategy") or "manual").lower()
        return "manual" if strategy == "manual" else "recipe"
    meta = meta or {}
    if meta.get("repo_url") or str(meta.get("language") or "").lower() == "python":
        return "stub"
    return "none"


_CACHE: dict[tuple, Verdict] = {}


def _stamp(path: Path | None) -> tuple:
    if path is None:
        return (None,)
    try:
        stat = path.stat()
    except OSError:
        return (str(path), None)
    return (str(path), stat.st_mtime_ns, stat.st_size)


def verdict(ki_root: Path, platform: str, *, name: str | None = None, meta: dict | None = None,
            legacy_manifest: Path | None = None) -> Verdict:
    """Classify one KI directory for one platform, from its files alone."""
    ki_root = Path(ki_root)
    name = name or ki_root.name
    if platform not in PLATFORMS:
        raise ValueError(f"unknown platform {platform!r}")
    preflight = ki_root / PREFLIGHT
    manifest = manifest_path(ki_root, platform, legacy=legacy_manifest)
    note = ki_root / "docs" / f"install.{platform}.md"
    declaration = support_file(ki_root)
    key = (str(ki_root), platform, _stamp(preflight), _stamp(manifest), _stamp(note),
           _stamp(platform_manifest_path(ki_root, platform)), _stamp(declaration),
           bool((meta or {}).get("repo_url")), str((meta or {}).get("language") or "").lower())
    cached = _CACHE.get(key)
    if cached is not None:
        return cached
    findings: list[Finding] = []
    doc = _load_yaml(manifest) if manifest is not None else None
    if preflight.is_file():
        try:
            findings.extend(_scan_preflight(preflight.read_text(encoding="utf-8", errors="replace"), platform))
        except OSError as error:
            findings.append(Finding("preflight-unreadable", WARN, platform, str(error)))
    else:
        findings.append(Finding("preflight-missing", WARN, platform, "no preflight_check.py to judge the contract"))
    if doc is not None:
        findings.extend(_scan_manifest(doc, platform))
    recorded = recorded_pass(ki_root, platform)
    if recorded:
        findings = [Finding(f.code, WARN, f.platform, f"{f.detail} (static reading; {recorded})", f.line)
                    if f.severity == BLOCK else f for f in findings]
    declared = declared_unsupported(ki_root, platform, name)
    if declared:
        # A declaration outranks recorded passes and static readings alike.
        findings.append(Finding("declared-unsupported", BLOCK, platform,
                                f"declared unsupported on {PLATFORM_LABELS[platform]} by the library: {declared}"))
    route = _route(doc, meta)
    if route in {"stub", "none"}:
        findings.append(Finding("route-undeclared", INFO, platform,
                                f"no {PLATFORM_LABELS[platform]} recipe; the host would infer a {route} manifest"))
    if any(f.severity == BLOCK for f in findings):
        status = "unsupported"
    elif route in {"recipe", "manual"}:
        status = "declared"
    else:
        status = "undeclared"
    if manifest is None:
        shown = None
    elif manifest.is_relative_to(ki_root):
        shown = str(manifest.relative_to(ki_root))
    else:
        shown = manifest.name
    result = Verdict(name, platform, status, route, shown, findings, recorded)
    if len(_CACHE) > 2048:
        _CACHE.clear()
    _CACHE[key] = result
    return result


def host_verdict(ki, *, legacy_manifest: Path | None = None) -> Verdict | None:
    """The verdict for the running host, or None where no platform is known."""
    platform = host_platform()
    if not platform:
        return None
    return verdict(Path(ki.root), platform, name=getattr(ki, "name", None),
                   meta=getattr(ki, "meta", None) or {}, legacy_manifest=legacy_manifest)


def explain(v: Verdict) -> str:
    """One paragraph a user can act on; no host paths."""
    label = PLATFORM_LABELS.get(v.platform, v.platform)
    if v.supported:
        return f"{v.ki} declares no blocking contract problem on {label}."
    declared = next((f for f in v.blocking if f.code == "declared-unsupported"), None)
    if declared is not None:
        return (f"{v.ki} is {declared.detail}. Setup will not start an agent for it on {label}; "
                f"remove the entry from kiss/platform_support.yaml only once upstream ships a {label} build.")
    reasons = "; ".join(f"line {f.line}: {f.detail}" if f.line else f.detail for f in v.blocking[:4])
    more = f" (+{len(v.blocking) - 4} more)" if len(v.blocking) > 4 else ""
    return (f"{v.ki} is not available on {label}: its installation contract (preflight_check.py or "
            f"manifest) is written for another platform and no {label} installation is recorded. "
            f"{reasons}{more}. Setup will not start an agent against a contract that cannot pass; "
            f"repair the KI contract for {label} first.")


def unavailable_label(platform: str) -> str:
    return f"Not available on {PLATFORM_LABELS.get(platform, platform)}"
