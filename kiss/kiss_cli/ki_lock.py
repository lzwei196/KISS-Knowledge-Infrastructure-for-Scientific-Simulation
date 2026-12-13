"""Per-platform installation locks: the declared, hash-pinned unit of installation.

A manifest says how software *might* be obtained; a lock says exactly what
was obtained, from where, with which hashes, and what product came out. The
deterministic runner consumes a proven lock without any agent. Locks live
under ``kiss/locks/<MODEL>/<platform>-<architecture>.yaml`` in the library,
beside ``kiss/manifests``, so they never alter integrity-guarded KI bytes.

Lock status:

* ``proven``: every artifact and the product carry a SHA-256 observed on a
  clean install; the runner refuses any byte that differs.
* ``draft``: artifacts are pinned but the product has not been observed yet.
  Only ``tools/lock_prove.py`` consumes a draft, to record what a clean run
  produces. The host never installs from a draft.

Product verification is ``bytes`` by default: the product's SHA-256 must
match. A build lock may declare ``product.verify: probe`` only together with
``build.reproducible: false`` and a ``build.reason``: the toolchain, sources
and steps are still pinned, but the compiler embeds machine-specific bytes
(gfortran writes absolute source paths into runtime strings and ignores the
prefix map for them), so the product is accepted by PE header, closure and
its version probe instead. Such a lock says so explicitly; the forge stage
turns it into a byte-pinned prebuilt download.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath, PureWindowsPath
import platform as host_platform_module
import re
import sys

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

# libyaml's C safe loader when PyYAML has it: the same documents as SafeLoader, read several
# times faster (every chat turn reads the status of every KI)
_YAML_LOADER = (getattr(yaml, "CSafeLoader", None) or yaml.SafeLoader) if yaml is not None else None

LOCK_VERSION = 1
PLATFORMS = ("windows", "macos", "linux")
ARCHITECTURES = ("x86_64", "arm64")
ARTIFACT_KINDS = ("archive", "file", "wheel", "manual")
ACCEPT_KEYS = ("pe", "min_size", "max_size", "contains")
ARCHIVE_SUFFIXES = (".zip", ".7z", ".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz")
STATUSES = ("proven", "draft", "manual")
_SHA = re.compile(r"^[0-9a-f]{64}$")
_MODULE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$")
_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_PIN = re.compile(r"==|@[0-9a-f]{7,40}$|^git\+https://.+@[0-9a-f]{7,40}")


class LockError(ValueError):
    """The lock file is not a usable installation contract."""


@dataclass(frozen=True)
class Artifact:
    name: str
    kind: str
    url: str
    sha256: str
    size: int | None          # None only in a draft; a proven lock records every size
    extract: bool = True
    member: str | None = None      # file kind: destination relative to the prefix
    strip_components: int = 0
    into: str | None = None        # archive kind: extract below this prefix-relative directory
    place: tuple = ()              # (from, to) copies inside the prefix after staging
    filename: str | None = None    # manual kind: the exact name (or glob) the user must supply
    accept: dict = field(default_factory=dict)   # manual kind without sha256: structural checks
    only: tuple = ()               # archive kind: extract only members under these (post-strip) relative paths


@dataclass(frozen=True)
class BuildStep:
    command: list[str]
    cwd: str | None = None
    env: dict = field(default_factory=dict)
    timeout: int = 1800


@dataclass(frozen=True)
class Product:
    path: str
    sha256: str | None
    size: int | None
    version_probe: list[str] | None = None
    expect_output: str | None = None
    runtime_closure: list[str] = field(default_factory=list)
    probe_timeout: int = 25
    verify: str = "bytes"          # bytes | probe | package
    kind: str = "file"             # file | package
    module: str | None = None      # package kind: the importable module
    python_probe: list[str] | None = None      # arguments after the interpreter
    expect_python_output: str | None = None
    probe_env: dict = field(default_factory=dict)   # VAR -> value, PATH -> [dirs]; $PREFIX expands


@dataclass(frozen=True)
class Build:
    steps: list[BuildStep]
    reproducible: bool = True
    reason: str = ""


@dataclass(frozen=True)
class Lock:
    model: str
    platform: str
    architecture: str
    status: str
    generated: str
    provenance: dict
    artifacts: list[Artifact]
    toolchain: list[Artifact]
    build: list[BuildStep]
    product: Product
    python_requirements: list[str] | None
    acceptance: dict | None
    path: Path | None = None
    build_meta: Build = field(default_factory=lambda: Build([]))
    python_interpreter: str | None = None   # prefix-relative interpreter the lock provides
    forge: dict = field(default_factory=dict)   # include: extra prefix-relative paths the forge packages

    @property
    def prebuilt(self) -> bool:
        return bool(self.path) and self.path.name.endswith(".prebuilt.yaml")

    @property
    def proven(self) -> bool:
        if self.status != "proven":
            return False
        return bool(self.product.sha256) if self.product.verify == "bytes" else True

    @property
    def manual_artifacts(self) -> list:
        return [a for a in [*self.toolchain, *self.artifacts] if a.kind == "manual"]

    @property
    def usable(self) -> bool:
        """The host may install from it: proven, or manual (the user supplies a verified file)."""
        return self.proven or (self.status == "manual" and bool(self.manual_artifacts))

    @property
    def host_installable(self) -> bool:
        """Whether the Desktop's built-in route can run this lock.

        Since stage 7 the one installation engine binds the workspace runtime
        to a lock's own interpreter (a conda environment) before the KI is
        materialised, so every usable lock is host-installable.
        """
        return True

    @property
    def byte_pinned(self) -> bool:
        return self.product.verify == "bytes"

    @property
    def identity(self) -> str:
        return f"{self.model} {self.platform}-{self.architecture} lock ({self.status}, {self.generated})"


def host_platform() -> str:
    return {"win32": "windows", "darwin": "macos"}.get(
        sys.platform, "linux" if sys.platform.startswith("linux") else "")


def host_architecture() -> str:
    machine = host_platform_module.machine().lower()
    return {"amd64": "x86_64", "x86_64": "x86_64", "aarch64": "arm64", "arm64": "arm64"}.get(machine, machine)


def locks_dir(library_root: Path) -> Path:
    return Path(library_root) / "kiss" / "locks"


_PLATFORM_LABELS = {"windows": "Windows", "macos": "macOS", "linux": "Linux"}


def platform_label(platform: str | None) -> str:
    return _PLATFORM_LABELS.get(platform or "", platform or "this platform")


def no_lock_label(platform: str | None = None) -> str:
    """Stage 8: a KI without a proven lock is shown as unsupported here, never 'Setup needed'."""
    return f"No installation lock for {platform_label(platform or host_platform())}"


def no_lock_explanation(model: str, platform: str | None = None) -> str:
    label = platform_label(platform or host_platform())
    return (f"{model} has no proven installation lock for {label}, so GeoForge cannot install it "
            f"deterministically here. Nothing is installed without a lock: the agent may author a candidate "
            f"lock in repair mode, which GeoForge proves from an empty prefix and then installs, or a proven "
            f"lock can be added to the library under kiss/locks/{model}/.")


def prebuilt_lock_path(library_root: Path, model: str, platform: str, architecture: str) -> Path | None:
    """The forge's byte-pinned prebuilt lock for this host, if the library ships one."""
    candidate = locks_dir(library_root) / model / f"{platform}-{architecture}.prebuilt.yaml"
    return candidate if candidate.is_file() else None


def lock_path(library_root: Path, model: str, platform: str, architecture: str,
              *, prebuilt: bool | None = None) -> Path | None:
    """The lock file for this host.

    ``prebuilt=None`` prefers a proven prebuilt lock (downloaded bytes, no
    compilation) over the build lock; ``False`` is the build lock only (what
    the forge consumes); ``True`` is the prebuilt only.
    """
    forged = prebuilt_lock_path(library_root, model, platform, architecture)
    if prebuilt is True:
        return forged
    if prebuilt is None and forged is not None:
        try:
            if load(forged).usable:
                return forged
        except LockError:
            pass
    base = locks_dir(library_root) / model
    for name in (f"{platform}-{architecture}.yaml", f"{platform}.yaml"):
        candidate = base / name
        if candidate.is_file():
            return candidate
    return None


def _relative_inside(value: str) -> bool:
    if not value or "\\" in value:
        return False
    posix = PurePosixPath(value)
    if posix.is_absolute() or PureWindowsPath(value).drive or ".." in posix.parts:
        return False
    return True


def _artifact(raw, label: str, errors: list[str]) -> Artifact | None:
    if not isinstance(raw, dict):
        errors.append(f"{label}: not a mapping")
        return None
    name = str(raw.get("name") or "").strip()
    kind = str(raw.get("kind") or "archive").strip()
    url = str(raw.get("url") or "").strip()
    sha = str(raw.get("sha256") or "").strip().lower()
    size = raw.get("size")
    member = raw.get("member")
    if not name:
        errors.append(f"{label}: missing name")
    if kind not in ARTIFACT_KINDS:
        errors.append(f"{label}: kind must be one of {ARTIFACT_KINDS}")
    if not url.startswith("https://"):
        errors.append(f"{label}: url must be https" + (" (the official download or licence page)" if kind == "manual" else ""))
    filename = raw.get("filename")
    accept_raw = raw.get("accept") or {}
    accept: dict = {}
    if kind == "manual":
        if (not isinstance(filename, str) or not filename.strip() or "/" in filename or "\\" in filename
                or filename in {".", ".."}):
            errors.append(f"{label}: a manual artifact needs filename, the exact name (or glob) the user must supply")
        if sha and not _SHA.match(sha):
            errors.append(f"{label}: sha256 must be 64 lowercase hex characters")
        if not isinstance(accept_raw, dict) or any(key not in ACCEPT_KEYS for key in accept_raw):
            errors.append(f"{label}: accept may only contain {ACCEPT_KEYS}")
        else:
            if "pe" in accept_raw and not isinstance(accept_raw["pe"], bool):
                errors.append(f"{label}: accept.pe must be true or false")
            for key in ("min_size", "max_size"):
                if key in accept_raw and (type(accept_raw[key]) is not int or accept_raw[key] <= 0):
                    errors.append(f"{label}: accept.{key} must be a positive integer")
            contains = accept_raw.get("contains")
            if contains is not None and (not isinstance(contains, list) or not contains
                                         or not all(isinstance(c, str) and c.strip() for c in contains)):
                errors.append(f"{label}: accept.contains must be a non-empty list of strings")
            accept = dict(accept_raw)
        if not sha and not accept:
            errors.append(f"{label}: a manual artifact needs sha256 or accept checks (pe, min_size, max_size, contains)")
    elif not _SHA.match(sha):
        errors.append(f"{label}: sha256 must be 64 lowercase hex characters")
    if size is not None and (type(size) is not int or size <= 0):
        errors.append(f"{label}: size must be a positive integer")
    if member is not None and not _relative_inside(str(member)):
        errors.append(f"{label}: member must be a relative POSIX path inside the prefix")
    if kind == "file" and not member:
        errors.append(f"{label}: a file artifact needs its destination member")
    if kind == "manual" and isinstance(filename, str):
        default_extract = filename.lower().endswith(ARCHIVE_SUFFIXES)
    else:
        default_extract = kind == "archive"
    strip = raw.get("strip_components", 0)
    if type(strip) is not int or strip < 0:
        errors.append(f"{label}: strip_components must be a non-negative integer")
    into = raw.get("into")
    if into is not None and not _relative_inside(str(into)):
        errors.append(f"{label}: into must be a relative POSIX path inside the prefix")
    place_raw = raw.get("place") or []
    place: list[tuple[str, str]] = []
    if not isinstance(place_raw, list):
        errors.append(f"{label}: place must be a list of {{from, to}} mappings")
    else:
        for index, item in enumerate(place_raw):
            if (not isinstance(item, dict) or not _relative_inside(str(item.get("from") or ""))
                    or not _relative_inside(str(item.get("to") or ""))):
                errors.append(f"{label}: place[{index}] needs relative from/to paths inside the prefix")
            else:
                place.append((str(item["from"]), str(item["to"])))
    only_raw = raw.get("only") or []
    only: list[str] = []
    if not isinstance(only_raw, list) or not all(isinstance(item, str) and _relative_inside(item) for item in only_raw):
        errors.append(f"{label}: only must be a list of relative POSIX paths inside the archive")
    else:
        only = [item.strip("/") for item in only_raw if item.strip("/")]
    if errors:
        return None
    return Artifact(name, kind, url, sha, size if isinstance(size, int) else None,
                    bool(raw.get("extract", default_extract)), str(member) if member else None, strip,
                    str(into) if into else None, tuple(place),
                    str(filename).strip() if kind == "manual" and isinstance(filename, str) else None, accept,
                    tuple(only))


def _build_step(raw, label: str, errors: list[str]) -> BuildStep | None:
    if not isinstance(raw, dict):
        errors.append(f"{label}: not a mapping")
        return None
    command = raw.get("command")
    if not isinstance(command, list) or not command or not all(isinstance(c, str) and c for c in command):
        errors.append(f"{label}: command must be a non-empty list of strings (no shell); "
                      "$PREFIX and $PYTHON are the only substitutions")
    cwd = raw.get("cwd")
    if cwd is not None and not _relative_inside(str(cwd)):
        errors.append(f"{label}: cwd must be a relative POSIX path inside the prefix")
    env = raw.get("env") or {}
    if not isinstance(env, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in env.items()):
        errors.append(f"{label}: env must map strings to strings")
    timeout = raw.get("timeout", 1800)
    if type(timeout) is not int or timeout <= 0:
        errors.append(f"{label}: timeout must be a positive integer")
    if errors:
        return None
    return BuildStep(list(command), str(cwd) if cwd else None, dict(env), timeout)


def validate(doc) -> tuple[Lock | None, list[str]]:
    """Return (lock, errors). A lock is returned only when errors is empty."""
    errors: list[str] = []
    if not isinstance(doc, dict):
        return None, ["lock is not a mapping"]
    if doc.get("kiss_lock_version") != LOCK_VERSION:
        errors.append(f"kiss_lock_version must be {LOCK_VERSION}")
    model = str(doc.get("model") or "").strip()
    if not model:
        errors.append("missing model")
    platform = str(doc.get("platform") or "").strip()
    if platform not in PLATFORMS:
        errors.append(f"platform must be one of {PLATFORMS}")
    architecture = str(doc.get("architecture") or "").strip()
    if architecture not in ARCHITECTURES:
        errors.append(f"architecture must be one of {ARCHITECTURES}")
    status = str(doc.get("status") or "").strip()
    if status not in STATUSES:
        errors.append(f"status must be one of {STATUSES}")
    generated = str(doc.get("generated") or "").strip()
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", generated):
        errors.append("generated must be an ISO date")
    provenance = doc.get("provenance")
    if not isinstance(provenance, dict) or not provenance.get("method"):
        errors.append("provenance.method is required")
    artifacts_raw = doc.get("artifacts")
    product_kind = str((doc.get("product") or {}).get("kind") or "file") if isinstance(doc.get("product"), dict) else "file"
    pins_present = isinstance(doc.get("python"), dict) and bool(doc["python"].get("requirements"))
    if not isinstance(artifacts_raw, list) or (not artifacts_raw and not (product_kind == "package" and pins_present)):
        # A package product may come entirely from pinned Python requirements.
        errors.append("artifacts must be a non-empty list")
        artifacts_raw = []
    artifacts = [a for a in (_artifact(raw, f"artifacts[{i}]", errors) for i, raw in enumerate(artifacts_raw)) if a]
    toolchain_raw = doc.get("toolchain") or []
    if not isinstance(toolchain_raw, list):
        errors.append("toolchain must be a list")
        toolchain_raw = []
    toolchain = [a for a in (_artifact(raw, f"toolchain[{i}]", errors) for i, raw in enumerate(toolchain_raw)) if a]
    names = [a.name for a in artifacts + toolchain]
    if len(names) != len(set(names)):
        errors.append("artifact and toolchain names must be unique")
    if status == "proven":
        unsized = [a.name for a in artifacts + toolchain if a.size is None]
        if unsized:
            errors.append("a proven lock must record every artifact size: " + ", ".join(unsized))
    build_doc = doc.get("build") if isinstance(doc.get("build"), dict) else {}
    build_raw = build_doc.get("steps") if isinstance(doc.get("build"), dict) else (doc.get("build") or [])
    if not isinstance(build_raw, list):
        errors.append("build.steps must be a list")
        build_raw = []
    build = [s for s in (_build_step(raw, f"build.steps[{i}]", errors) for i, raw in enumerate(build_raw)) if s]
    reproducible = build_doc.get("reproducible", True)
    if not isinstance(reproducible, bool):
        errors.append("build.reproducible must be true or false")
        reproducible = True
    reason = str(build_doc.get("reason") or "").strip()
    if not reproducible and not reason:
        errors.append("build.reason must say why the build is not reproducible")
    product_raw = doc.get("product")
    product = None
    if not isinstance(product_raw, dict):
        errors.append("product is required")
    else:
        kind = str(product_raw.get("kind") or "file").strip().lower()
        if kind not in {"file", "package"}:
            errors.append("product.kind must be file or package")
        path = str(product_raw.get("path") or "").strip()
        if kind == "file" and not _relative_inside(path):
            errors.append("product.path must be a relative POSIX path inside the prefix")
        module = product_raw.get("module")
        if kind == "package" and not (isinstance(module, str) and _MODULE.match(module)):
            errors.append("product.module must name the importable package for a package product")
        sha = product_raw.get("sha256")
        sha = str(sha).strip().lower() if sha else None
        if sha is not None and not _SHA.match(sha):
            errors.append("product.sha256 must be 64 lowercase hex characters")
        size = product_raw.get("size")
        if size is not None and (type(size) is not int or size <= 0):
            errors.append("product.size must be a positive integer")
        verify = str(product_raw.get("verify") or ("package" if kind == "package" else "bytes")).strip().lower()
        if verify not in {"bytes", "probe", "package"}:
            errors.append("product.verify must be bytes, probe or package")
        if (verify == "package") != (kind == "package"):
            errors.append("product.verify: package is exactly the verification of a package product")
        python_probe = product_raw.get("python_probe")
        if python_probe is not None and (not isinstance(python_probe, list) or not python_probe
                                         or not all(isinstance(p, str) for p in python_probe)):
            errors.append("product.python_probe must be a non-empty list of interpreter arguments")
        expect_python = product_raw.get("expect_python_output")
        if expect_python is not None:
            try:
                re.compile(str(expect_python))
            except re.error as error:
                errors.append(f"product.expect_python_output is not a valid regex: {error}")
        if kind == "package" and (python_probe is None or not expect_python):
            errors.append("a package product requires python_probe and expect_python_output")
        probe_env_raw = product_raw.get("probe_env") or {}
        probe_env: dict = {}
        if not isinstance(probe_env_raw, dict):
            errors.append("product.probe_env must be a mapping")
        else:
            for key, value in probe_env_raw.items():
                if not isinstance(key, str) or not _ENV_NAME.match(key):
                    errors.append(f"product.probe_env has an invalid variable name: {key!r}")
                elif key.upper() == "PATH":
                    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
                        errors.append("product.probe_env.PATH must be a list of directories to prepend")
                    else:
                        probe_env["PATH"] = list(value)
                elif not isinstance(value, str):
                    errors.append(f"product.probe_env.{key} must be a string")
                else:
                    probe_env[key] = value
        manual_inputs = any(a.kind == "manual" for a in [*artifacts, *toolchain])
        if verify == "probe" and not manual_inputs:
            if not build:
                errors.append("product.verify: probe is only for build locks")
            if reproducible:
                errors.append("product.verify: probe requires build.reproducible: false with a reason")
            if product_raw.get("version_probe") is None or not product_raw.get("expect_output"):
                errors.append("product.verify: probe requires version_probe and expect_output")
        if manual_inputs and status == "proven":
            errors.append("a lock with a manual artifact is status: manual (its bytes depend on the supplied file)")
        if status == "manual" and not manual_inputs:
            errors.append("status: manual needs at least one manual artifact")
        if manual_inputs and verify == "bytes" and (sha is None or size is None) and status == "manual" and not (
                all(a.sha256 for a in [*artifacts, *toolchain] if a.kind == "manual")):
            errors.append("a manual lock whose files are not hash-pinned must use product.verify: probe "
                          "(the host records the supplied bytes at install)")
        if status == "proven" and verify == "bytes" and (sha is None or size is None):
            errors.append("a proven lock must record product.sha256 and product.size")
        if kind == "package" and product_raw.get("version_probe") is not None:
            errors.append("a package product has no file to run; use python_probe")
        probe = product_raw.get("version_probe")
        if probe is not None and (not isinstance(probe, list) or not all(isinstance(p, str) for p in probe)):
            errors.append("product.version_probe must be a list of strings")
        expect = product_raw.get("expect_output")
        if expect is not None:
            try:
                re.compile(str(expect))
            except re.error as error:
                errors.append(f"product.expect_output is not a valid regex: {error}")
        closure = product_raw.get("runtime_closure") or []
        if not isinstance(closure, list) or not all(isinstance(c, str) and _relative_inside(c) for c in closure):
            errors.append("product.runtime_closure must list relative POSIX paths")
        probe_timeout = product_raw.get("probe_timeout", 25)
        if type(probe_timeout) is not int or probe_timeout <= 0:
            errors.append("product.probe_timeout must be a positive integer")
        if not errors:
            product = Product(path, sha, size, list(probe) if probe is not None else None,
                              str(expect) if expect is not None else None, list(closure), probe_timeout, verify,
                              kind, str(module) if module else None,
                              list(python_probe) if python_probe is not None else None,
                              str(expect_python) if expect_python is not None else None, probe_env)
    python_raw = doc.get("python")
    python_requirements = None
    python_interpreter = None
    if python_raw is not None:
        if not isinstance(python_raw, dict):
            errors.append("python must be a mapping")
            python_raw = {}
        reqs = python_raw.get("requirements")
        if reqs is not None:
            if not isinstance(reqs, list) or not all(isinstance(r, str) and r.strip() for r in reqs):
                errors.append("python.requirements must be a list of strings")
            else:
                loose = [r for r in reqs if not _PIN.search(r)]
                if loose:
                    errors.append(f"python.requirements must be pinned (==version or @commit): {', '.join(loose[:5])}")
                python_requirements = [r.strip() for r in reqs]
        interpreter = python_raw.get("interpreter")
        if interpreter is not None:
            if not isinstance(interpreter, str) or not _relative_inside(interpreter):
                errors.append("python.interpreter must be a relative POSIX path inside the prefix")
            else:
                python_interpreter = interpreter
    acceptance = doc.get("acceptance")
    if acceptance is not None and not isinstance(acceptance, dict):
        errors.append("acceptance must be a mapping")
    forge_raw = doc.get("forge")
    forge: dict = {}
    if forge_raw is not None:
        if not isinstance(forge_raw, dict):
            errors.append("forge must be a mapping")
        else:
            include = forge_raw.get("include") or []
            if not isinstance(include, list) or not all(isinstance(i, str) and _relative_inside(i) for i in include):
                errors.append("forge.include must list relative POSIX paths inside the prefix")
            else:
                forge = {"include": list(include)}
    if errors:
        return None, errors
    return Lock(model, platform, architecture, status, generated, dict(provenance), artifacts, toolchain,
                build, product, python_requirements, acceptance, None, Build(build, reproducible, reason),
                python_interpreter, forge), []


def load(path: Path, *, allow_draft: bool = False) -> Lock:
    """Load and validate one lock file; raise LockError with every problem."""
    path = Path(path)
    if yaml is None:
        raise LockError("PyYAML is required to read locks")
    try:
        doc = yaml.load(path.read_text(encoding="utf-8"), Loader=_YAML_LOADER)
    except (OSError, yaml.YAMLError) as error:
        raise LockError(f"{path.name}: {error}") from error
    lock, errors = validate(doc)
    if lock is None:
        raise LockError(f"{path.name}: " + "; ".join(errors))
    if not lock.usable and not allow_draft:
        raise LockError(f"{path.name}: lock is a draft; the host installs only from proven or manual locks")
    return Lock(**{**lock.__dict__, "path": path})


def find(library_root: Path, model: str, platform: str | None = None,
         architecture: str | None = None) -> Lock | None:
    """A proven lock for this model and platform, or None. Never raises."""
    platform = platform or host_platform()
    architecture = architecture or host_architecture()
    if not platform:
        return None
    path = lock_path(library_root, model, platform, architecture)
    if path is None:
        return None
    try:
        return load(path)
    except LockError:
        return None


def describe(library_root: Path, model: str, platform: str | None = None,
             architecture: str | None = None) -> dict:
    """Diagnostic view: which file was found and why it is or is not usable."""
    platform = platform or host_platform()
    architecture = architecture or host_architecture()
    path = lock_path(library_root, model, platform, architecture) if platform else None
    if path is None:
        return {"present": False, "usable": False, "path": None, "errors": []}
    try:
        lock = load(path, allow_draft=True)
    except LockError as error:
        return {"present": True, "usable": False, "path": path.name, "errors": [str(error)]}
    errors = [] if lock.usable else ["draft lock: product not yet observed"]
    return {"present": True, "usable": lock.usable and lock.host_installable, "path": path.name,
            "manual": [a.filename for a in lock.manual_artifacts],
            "prebuilt": lock.prebuilt,
            "status": lock.status, "errors": errors, "identity": lock.identity,
            "artifacts": len(lock.artifacts), "toolchain": len(lock.toolchain), "build_steps": len(lock.build),
            "python_pins": len(lock.python_requirements or []), "product_kind": lock.product.kind,
            "verify": lock.product.verify}
