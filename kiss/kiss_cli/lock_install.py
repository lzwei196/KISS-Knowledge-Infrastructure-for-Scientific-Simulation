"""Install exactly what a lock declares: fetch, verify, stage, build, verify the product.

This is the deterministic acquisition used by the recipe runner when a proven
lock exists. It downloads nothing that is not pinned, extracts nothing that
escapes the prefix, runs only the listed build commands without a shell, and
accepts the product only when its bytes match the lock. Every step reports an
``install.Step`` so the host's existing status, history and handoff records
carry the evidence unchanged.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
from urllib.parse import urlsplit
import uuid
import zipfile

from . import install, tls
from .ki_lock import Artifact, Lock

CHUNK = 1024 * 1024
TOOLCHAIN_DIR = ".toolchain"
CACHE_DIR = "_lock-cache"
MAX_DRAFT_DOWNLOAD = 2 * 1024 * 1024 * 1024   # a draft has no size yet; never exceed this


class ManualInputNeeded(Exception):
    """A manual artifact is missing or was rejected; the user must supply it. Not an installer failure."""

    def __init__(self, artifact, expected_dir, reason: str | None = None):
        self.artifact, self.expected_dir, self.reason = artifact, Path(expected_dir) if expected_dir else None, reason
        super().__init__(reason or f"{artifact.filename} must be supplied by the user")


class LockInstallError(RuntimeError):
    pass


def sha256_of(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with Path(path).open("rb") as stream:
        while chunk := stream.read(CHUNK):
            install.check_cancelled()
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def _download(url: str, destination: Path, env: dict | None, *, limit: int) -> None:
    """Fetch ``url`` into ``destination`` through the configured proxy; never more than ``limit`` bytes."""
    proxy = ((env or {}).get("HTTPS_PROXY") or (env or {}).get("https_proxy") or
             (env or {}).get("HTTP_PROXY") or (env or {}).get("http_proxy") or "")
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": proxy, "https": proxy} if proxy else {}),
        urllib.request.HTTPSHandler(context=tls.context()))
    request = urllib.request.Request(url, headers={"User-Agent": "geoforge-desktop"})
    partial = destination.with_name(destination.name + "." + uuid.uuid4().hex + ".part")
    written = 0
    try:
        with opener.open(request, timeout=1800) as source, partial.open("wb") as out:
            if not str(source.geturl()).startswith("https://"):
                raise LockInstallError("redirected away from https")
            while True:
                install.check_cancelled()
                chunk = source.read(64 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if written > limit:
                    raise LockInstallError(f"download exceeded the locked size of {limit} bytes")
                out.write(chunk)
        partial.replace(destination)
    finally:
        partial.unlink(missing_ok=True)


def url_filename(url: str, fallback: str = "artifact") -> str:
    """The file name an artifact URL denotes: its path's last segment, never the query.

    GitLab's API archive endpoint spells the commit as ``archive.zip?sha=<commit>``;
    a cache or staging file named after the whole URL would be illegal on Windows.
    """
    name = PurePosixPath(urlsplit(url).path).name
    return name or fallback


def fetch(artifact: Artifact, cache: Path, env: dict | None = None) -> Path:
    """Return a cached file whose bytes match the lock, downloading once if needed."""
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / f"{artifact.sha256[:16]}-{url_filename(artifact.url, artifact.name)}"
    if target.is_file():
        digest, size = sha256_of(target)
        if digest == artifact.sha256 and (artifact.size is None or size == artifact.size):
            return target
        target.unlink()
    _download(artifact.url, target, env, limit=artifact.size or MAX_DRAFT_DOWNLOAD)
    digest, size = sha256_of(target)
    if digest != artifact.sha256 or (artifact.size is not None and size != artifact.size):
        target.unlink(missing_ok=True)
        raise LockInstallError(
            f"{artifact.name}: downloaded bytes do not match the lock "
            f"(expected sha256 {artifact.sha256[:16]}… {artifact.size} bytes, got {digest[:16]}… {size} bytes)")
    return target


def supplied_file(artifact: Artifact, supplied: Path | None) -> Path:
    """The one file the user supplied for a manual artifact, or ManualInputNeeded."""
    import fnmatch
    if supplied is None or not Path(supplied).is_dir():
        raise ManualInputNeeded(artifact, supplied)
    pattern = (artifact.filename or "").lower()
    matches = sorted(p for p in Path(supplied).iterdir() if p.is_file() and fnmatch.fnmatchcase(p.name.lower(), pattern))
    if not matches:
        raise ManualInputNeeded(artifact, supplied)
    if len(matches) > 1:
        raise ManualInputNeeded(artifact, supplied, f"several files match {artifact.filename}: "
                                + ", ".join(m.name for m in matches[:5]) + "; keep exactly one")
    return matches[0]


def _contains(path: Path, needles: list[str]) -> list[str]:
    """Needles not found in the file (searched as UTF-8 and UTF-16LE, first 512 MiB)."""
    missing = set(needles)
    encoded = {n: (n.encode("utf-8"), n.encode("utf-16-le")) for n in needles}
    with path.open("rb") as stream:
        carry = b""
        read = 0
        while missing and read < 512 * 1024 * 1024:
            chunk = stream.read(8 * 1024 * 1024)
            if not chunk:
                break
            read += len(chunk)
            window = carry + chunk
            for needle in list(missing):
                if any(form in window for form in encoded[needle]):
                    missing.discard(needle)
            carry = window[-1024:]
    return sorted(missing)


def accept_manual(artifact: Artifact, path: Path) -> str:
    """Verify a supplied file by hash or structure; return how; raise ManualInputNeeded when it is wrong."""
    digest, size = sha256_of(path)
    if artifact.sha256:
        if digest != artifact.sha256 or (artifact.size is not None and size != artifact.size):
            raise ManualInputNeeded(artifact, path.parent,
                                    f"{path.name} is not the expected file: sha256 {digest[:16]}… ({size} bytes), "
                                    f"the lock expects {artifact.sha256[:16]}… ({artifact.size} bytes)")
        return "sha256"
    accept = artifact.accept or {}
    reasons, checks = [], []
    if accept.get("pe"):
        with path.open("rb") as stream:
            head = stream.read(2)
        if head != b"MZ":
            reasons.append(f"{path.name} is not a Windows PE executable (no MZ header)")
        else:
            checks.append("PE header")
    if accept.get("min_size") and size < accept["min_size"]:
        reasons.append(f"{path.name} is {size} bytes, smaller than the expected minimum {accept['min_size']}")
    if accept.get("max_size") and size > accept["max_size"]:
        reasons.append(f"{path.name} is {size} bytes, larger than the expected maximum {accept['max_size']}")
    if accept.get("min_size") or accept.get("max_size"):
        checks.append("size")
    if accept.get("contains"):
        missing = _contains(path, list(accept["contains"]))
        if missing:
            reasons.append(f"{path.name} does not contain the expected text: " + ", ".join(repr(m) for m in missing))
        else:
            checks.append("embedded text " + ", ".join(repr(c) for c in accept["contains"]))
    if reasons:
        raise ManualInputNeeded(artifact, path.parent, "; ".join(reasons))
    return "structure (" + ", ".join(checks) + ")"


def manual_request(need: ManualInputNeeded, workspace: Path, lock: Lock) -> dict:
    """The user request the host writes for a missing or rejected manual artifact."""
    artifact = need.artifact
    how = (f"its SHA-256 must be {artifact.sha256}" if artifact.sha256 else
           "GeoForge checks it by structure: " + ", ".join(
               f"{k}={v}" for k, v in (artifact.accept or {}).items()))
    message = (f"{lock.model} needs {artifact.filename}, which GeoForge cannot download: it is a licence- or "
               f"registration-gated release. Obtain it from the official page, then put it (unrenamed) in the "
               f"user-files folder of this setup workspace or use the upload control here. {how}. GeoForge "
               f"verifies the file itself and installs from the lock {lock.identity}; no agent is involved, and a "
               f"different version or a renamed file is refused.")
    if need.reason:
        message = f"The supplied file was refused: {need.reason}\n\n" + message
    return {"kind": "download", "title": f"Provide {artifact.filename} for {lock.model}", "message": message,
            "url": artifact.url, "expected_path": str(Path(workspace) / "user-files"),
            "resume_hint": f"GeoForge re-checks user-files for {artifact.filename} and continues the lock install."}


def _contained(root: Path, member: str) -> Path:
    relative = PurePosixPath(member.replace("\\", "/"))
    if relative.is_absolute() or ".." in relative.parts or any(p.endswith(":") for p in relative.parts[:1]):
        raise LockInstallError(f"archive member escapes the prefix: {member}")
    return root / Path(*relative.parts)


def _strip(member: str, count: int) -> str | None:
    parts = PurePosixPath(member.replace("\\", "/")).parts
    if len(parts) <= count:
        return None
    return "/".join(parts[count:])


def _selected(name: str, only: tuple) -> bool:
    """Whether a post-strip member name falls under one of the ``only`` paths (all members when empty)."""
    if not only:
        return True
    posix = name.replace("\\", "/")
    return any(posix == root or posix.startswith(root + "/") for root in only)


def extract(archive: Path, into: Path, *, strip_components: int = 0, only: tuple = ()) -> int:
    """Extract a zip or tar archive without links or escapes; return the member count.

    ``only`` keeps just the members below the given post-strip paths: a repository
    archive can carry sample configurations whose paths exceed Windows' limit while
    the model itself lives in one directory.
    """
    into.mkdir(parents=True, exist_ok=True)
    count = 0
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as zf:
            for info in zf.infolist():
                install.check_cancelled()
                name = _strip(info.filename, strip_components)
                # Directory entries may lack the trailing slash (SourceForge
                # and some Windows archivers set only the attribute bits).
                is_dir = (info.is_dir() or bool(info.external_attr & 0x10)
                          or ((info.external_attr >> 16) & 0o170000) == 0o040000)
                if name is None or is_dir or not _selected(name, only):
                    continue
                target = _contained(into, name)
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
                count += 1
        return count
    if tarfile.is_tarfile(archive):
        with tarfile.open(archive) as tf:
            for info in tf:
                install.check_cancelled()
                if info.issym() or info.islnk():
                    raise LockInstallError(f"archive contains a link: {info.name}")
                if not info.isfile():
                    continue
                name = _strip(info.name, strip_components)
                if name is None or not _selected(name, only):
                    continue
                target = _contained(into, name)
                target.parent.mkdir(parents=True, exist_ok=True)
                source = tf.extractfile(info)
                if source is None:
                    continue
                with source, target.open("wb") as dst:
                    shutil.copyfileobj(source, dst)
                if info.mode & 0o111:
                    target.chmod(target.stat().st_mode | 0o111)
                count += 1
        return count
    raise LockInstallError(f"{archive.name} is neither a zip nor a tar archive")


def _place(artifact: Artifact, root: Path) -> list[str]:
    notes = []
    for source, target in artifact.place:
        src = _contained(root, source)
        dst = _contained(root, target)
        if not src.is_file():
            raise LockInstallError(f"{artifact.name}: place source missing: {source}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        notes.append(f"{source} -> {target}")
    return notes


def stage(artifact: Artifact, file: Path, into: Path, python: str, env: dict | None) -> str:
    """Place one verified artifact; return a one-line description."""
    root = into
    if artifact.kind == "manual":
        import dataclasses
        effective = dataclasses.replace(artifact, kind="archive" if artifact.extract else "file",
                                        member=artifact.member or (None if artifact.extract else file.name))
        return "supplied " + stage(effective, file, into, python, env)
    if artifact.kind == "archive":
        target_dir = _contained(into, artifact.into) if artifact.into else into
        if not artifact.extract:
            destination = target_dir / (artifact.member or url_filename(artifact.url, artifact.name))
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(file, destination)
            report = f"{artifact.name}: kept archive as {destination.relative_to(into)}"
        else:
            count = extract(file, target_dir, strip_components=artifact.strip_components, only=artifact.only)
            report = f"{artifact.name}: extracted {count} files" + (f" into {artifact.into}" if artifact.into else "")
        placed = _place(artifact, root)
        return report + (f"; placed {', '.join(placed)}" if placed else "")
    if artifact.kind == "file":
        destination = _contained(into, artifact.member or "")
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(file, destination)
        destination.chmod(destination.stat().st_mode | 0o111)
        placed = _place(artifact, root)
        return f"{artifact.name}: placed {artifact.member}" + (f"; placed {', '.join(placed)}" if placed else "")
    if artifact.kind == "wheel":
        # pip checks the wheel's dist-info against its filename, so the cached
        # hash-prefixed copy is presented under the original name.
        original = url_filename(artifact.url, artifact.name)
        with tempfile.TemporaryDirectory(prefix="geoforge-wheel-") as staging:
            wheel = Path(staging) / original
            shutil.copy2(file, wheel)
            rc, out = install._run([python, "-m", "pip", "install", "--quiet", "--no-deps", "--no-index", str(wheel)], env=env)
        if rc != 0:
            raise LockInstallError(f"{artifact.name}: pip refused the locked wheel: {out.strip()[-400:]}")
        return f"{artifact.name}: installed wheel {original}"
    raise LockInstallError(f"{artifact.name}: unknown artifact kind {artifact.kind}")


def _toolchain_paths(prefix: Path, lock: Lock) -> list[str]:
    paths = []
    for tool in lock.toolchain:
        base = prefix / TOOLCHAIN_DIR / tool.name
        for candidate in (base / "bin", base / "mingw64" / "bin", base / "usr" / "bin", base):
            if not candidate.is_dir():
                continue
            # The tool's own directory counts only once it holds an executable;
            # a kept, not yet unpacked archive is not a toolchain.
            if candidate == base and not any(child.suffix.lower() == ".exe" for child in base.iterdir()
                                             if child.is_file()):
                continue
            paths.append(str(candidate))
            break
    return paths


def _substitute(value: str, prefix: Path, python: str) -> str:
    # $PREFIX_POSIX first: it shares the $PREFIX prefix. Compilers record the
    # forward-slash spelling cmake hands them, so reproducible-build flags
    # such as -ffile-prefix-map need that form.
    return (value.replace("$PREFIX_POSIX", Path(prefix).as_posix())
            .replace("$PREFIX", str(prefix)).replace("$PYTHON", str(python)))


def build(lock: Lock, prefix: Path, env: dict | None, python: str = sys.executable) -> list[str]:
    """Run the locked build steps in order; return their one-line reports.

    ``$PREFIX``, ``$PREFIX_POSIX`` and ``$PYTHON`` in a command or its env
    expand to the absolute install prefix (native and forward-slash spelling)
    and the workspace interpreter; nothing else is substituted and no shell
    is involved.
    """
    reports = []
    base_env = dict(env or {})
    inherited_path = base_env.get("PATH") or os.environ.get("PATH", "")
    for index, step in enumerate(lock.build, 1):
        install.check_cancelled()
        # Recomputed per step: an earlier step may have unpacked a toolchain
        # archive, so its bin directory becomes visible to the next step.
        extra = _toolchain_paths(prefix, lock)
        if extra:
            base_env["PATH"] = os.pathsep.join(extra + [inherited_path])
        cwd = _contained(prefix, step.cwd) if step.cwd else prefix
        cwd.mkdir(parents=True, exist_ok=True)
        command = [_substitute(part, prefix, python) for part in step.command]
        step_env = {key: _substitute(value, prefix, python) for key, value in step.env.items()}
        rc, out = install._run(command, cwd=cwd, timeout=step.timeout, env={**base_env, **step_env})
        if rc != 0:
            raise LockInstallError(f"build step {index} ({step.command[0]}) exited {rc}: {out.strip()[-600:]}")
        reports.append(f"build step {index}: {' '.join(step.command)[:80]} ok")
    return reports


_LFS_POINTER = b"version https://git-lfs.github.com/spec/v1"


def _not_a_real_file(path: Path, label: str) -> str | None:
    """Why ``path`` cannot be the declared binary, or None."""
    try:
        with path.open("rb") as stream:
            head = stream.read(64)
    except OSError as error:
        return f"{label}: unreadable: {error}"
    if head.startswith(_LFS_POINTER):
        return (f"{label} is a Git LFS pointer, not the file: the archive did not contain the binary; "
                "pin the LFS object (media URL) as a file artifact instead")
    if path.suffix.lower() in {".exe", ".dll"} and not head.startswith(b"MZ"):
        return f"{label} is not a Windows PE file (no MZ header)"
    return None


def lock_python(lock: Lock, prefix: Path, python: str) -> str:
    """The interpreter that runs a lock's Python probes: the lock's own, or the workspace one."""
    if lock.python_interpreter:
        return str(_contained(prefix, lock.python_interpreter))
    return str(python)


PROBE_OUTPUT_FILE = ".geoforge-lock-probe.txt"   # full output of the last product python probe


def probe_environment(product, prefix: Path, env: dict | None) -> dict:
    """The environment for product probes: inherited, plus the lock's probe_env with $PREFIX expanded."""
    result = dict(env or {})
    if "PATH" not in result:
        result["PATH"] = os.environ.get("PATH", "")
    def expand(item: str) -> str:
        expanded = _substitute(item, prefix, "")
        return os.path.normpath(expanded) if "$PREFIX" in item and expanded else expanded

    for key, value in product.probe_env.items():
        if key == "PATH":
            result["PATH"] = os.pathsep.join([expand(item) for item in value] + [result["PATH"]])
        else:
            result[key] = expand(value)
    return result


PROBE_RETRY_DELAY = 20   # seconds; a probe right after extraction can meet files the virus scanner still holds


def _python_probe(lock: Lock, prefix: Path, env: dict | None, python: str, observed: dict) -> str | None:
    """Run the product's Python probe with the lock interpreter; return a failure reason or None.

    A failed probe is run once more after a pause: HEC-HMS's Java engine failed to load its GDAL
    binding in the seconds after 650 files were extracted, and passed every time afterwards
    (2026-11-28). The pause is for the host's virus scanner and indexer, not for the engine.
    """
    problem = _python_probe_once(lock, prefix, env, python, observed)
    if problem is None or lock.product.python_probe is None:
        return problem
    import time
    time.sleep(PROBE_RETRY_DELAY)
    observed["python_probe_first_attempt"] = problem
    return _python_probe_once(lock, prefix, env, python, observed)


def _python_probe_once(lock: Lock, prefix: Path, env: dict | None, python: str, observed: dict) -> str | None:
    product = lock.product
    if product.python_probe is None:
        return None
    interpreter = lock_python(lock, prefix, python)
    if not Path(interpreter).is_file():
        return f"lock interpreter missing: {interpreter}"
    rc, out = install._run([interpreter, "-I", *product.python_probe], cwd=prefix,
                           timeout=product.probe_timeout, env=probe_environment(product, prefix, env))
    observed.update(python_probe_returncode=rc, python_probe_output=out.strip()[-800:], interpreter=interpreter)
    try:   # the verdict quotes a tail; the whole capture stays readable beside the product (HEC-HMS, 2026-11-28)
        (Path(prefix) / PROBE_OUTPUT_FILE).write_text(
            "$ " + interpreter + " -I " + " ".join(product.python_probe) + chr(10) + f"exit {rc}" + chr(10) + out,
            encoding='utf-8', errors='replace')
    except OSError:
        pass
    if product.expect_python_output and not re.search(product.expect_python_output, out):
        return (f"python probe output did not match /{product.expect_python_output}/: "
                f"{out.strip()[-300:] or '(no output)'}")
    if rc != 0:
        return f"python probe exited {rc}: {out.strip()[-300:]}"
    return None


def _module_file(interpreter: str, module: str, env: dict | None) -> tuple[str | None, str]:
    code = ("import importlib, sys\nm = importlib.import_module(sys.argv[1])\n"
            "print('GEOFORGE_MODULE_FILE=' + str(getattr(m, '__file__', '') or ''))")
    # -X utf8: the import must not depend on the console code page (isolated mode ignores PYTHONUTF8);
    # pymt's plugin loading reads YAML files without an encoding and failed under GBK (2026-11-29).
    rc, out = install._run([interpreter, "-I", "-X", "utf8", "-c", code, module], timeout=60, env=env)
    for line in out.splitlines():
        if line.startswith("GEOFORGE_MODULE_FILE="):
            return line.split("=", 1)[1].strip() or None, out
    return None, out


def verify_product(lock: Lock, prefix: Path, env: dict | None = None, python: str = sys.executable) -> tuple[bool, str, dict]:
    """Check the product bytes, closure and probes. Returns (ok, detail, observed)."""
    product = lock.product
    observed: dict = {"path": product.path, "kind": product.kind}
    if product.kind == "package":
        observed["verify"] = "package"
        problem = _python_probe(lock, prefix, env, python, observed)
        if problem:
            return False, problem, observed
        interpreter = lock_python(lock, prefix, python)
        module_file, out = _module_file(interpreter, product.module, probe_environment(product, prefix, env))
        if not module_file or not Path(module_file).is_file():
            return False, f"package {product.module} did not report an importable file: {out.strip()[-200:]}", observed
        digest, size = sha256_of(Path(module_file))
        observed.update(module=product.module, module_file=module_file, module_sha256=digest, module_size=size)
        return True, (f"package {product.module} imports from {module_file} with the lock interpreter; "
                      "pinned inputs, bytes not pinned"), observed
    path = _contained(prefix, product.path)
    if not path.is_file():
        return False, f"product missing: {product.path}", observed
    digest, size = sha256_of(path)
    observed.update(sha256=digest, size=size)
    problem = _not_a_real_file(path, f"product {product.path}")
    if problem:
        return False, problem, observed
    if product.verify == "probe":
        observed["verify"] = "probe"
    for member in product.runtime_closure:
        candidate = _contained(prefix, member)
        if candidate.is_file():
            problem = _not_a_real_file(candidate, f"runtime closure {member}")
            if problem:
                return False, problem, observed
    if product.verify == "bytes" and product.sha256 and (
            digest != product.sha256 or (product.size is not None and size != product.size)):
        return False, (f"product bytes differ from the lock: expected {product.sha256[:16]}… "
                       f"({product.size} bytes), got {digest[:16]}… ({size} bytes)"), observed
    missing = [c for c in product.runtime_closure if not _contained(prefix, c).exists()]
    if missing:
        return False, "runtime closure missing: " + ", ".join(missing[:6]), observed
    if product.version_probe is not None:
        rc, out = install._run([str(path), *product.version_probe], cwd=path.parent,
                               timeout=product.probe_timeout, env=probe_environment(product, prefix, env))
        observed.update(probe_returncode=rc, probe_output=out.strip()[-800:])
        if product.expect_output and not re.search(product.expect_output, out):
            return False, (f"version probe output did not match /{product.expect_output}/: "
                           f"{out.strip()[-300:] or '(no output)'}"), observed
    problem = _python_probe(lock, prefix, env, python, observed)
    if problem:
        return False, problem, observed
    if product.verify == "probe":
        return True, (f"product {product.path} accepted by PE header, closure and probe ({size} bytes; "
                      f"build declared not byte-reproducible: {lock.build_meta.reason})"), observed
    return True, f"product {product.path} matches the lock ({size} bytes)", observed


def acquire(lock: Lock, prefix: Path, python: str, env: dict | None = None, *,
            cache: Path | None = None, emit=None, supplied: Path | None = None) -> tuple[install.Step, Path | None]:
    """The lock-driven replacement for ``install.acquire``.

    ``supplied`` is the directory where the user puts manual artifacts; a
    missing or rejected one raises ManualInputNeeded (the caller asks the user).
    """
    say = emit or (lambda _line: None)
    prefix = Path(prefix)
    prefix.mkdir(parents=True, exist_ok=True)
    cache = Path(cache) if cache is not None else prefix.parent / CACHE_DIR
    notes: list[str] = []
    supplied_notes: list[dict] = []

    def obtain(artifact: Artifact) -> Path:
        if artifact.kind != "manual":
            return fetch(artifact, cache, env)
        file = supplied_file(artifact, supplied)
        how = accept_manual(artifact, file)
        digest, size = sha256_of(file)
        supplied_notes.append({"name": artifact.name, "filename": file.name, "sha256": digest, "size": size,
                               "accepted_by": how})
        say(f"      {artifact.name}: {file.name} supplied by the user, accepted by {how} ({size} bytes)\n")
        return file

    try:
        for artifact in lock.toolchain:
            install.check_cancelled()
            file = obtain(artifact)
            notes.append(stage(artifact, file, prefix / TOOLCHAIN_DIR / artifact.name, python, env))
            say(f"      {notes[-1]}\n")
        for artifact in lock.artifacts:
            install.check_cancelled()
            file = obtain(artifact)
            notes.append(stage(artifact, file, prefix, python, env))
            say(f"      {notes[-1]}\n")
        for report in build(lock, prefix, env, python):
            notes.append(report)
            say(f"      {report}\n")
        ok, detail, observed = verify_product(lock, prefix, env, python)
    except install.InstallStopped:
        raise
    except LockInstallError as error:
        return install.Step("acquire[lock]", False, f"{lock.identity}: {error}"), None
    except (OSError, ValueError, urllib.error.URLError) as error:
        return install.Step("acquire[lock]", False, f"{lock.identity}: {error}"), None
    if not ok:
        return install.Step("acquire[lock]", False, f"{lock.identity}: {detail}"), None
    binary = None
    if lock.product.kind == "file":
        binary = _contained(prefix, lock.product.path)
        try:
            binary.chmod(binary.stat().st_mode | 0o111)
        except OSError:
            pass
    summary = "; ".join(notes + [detail])
    # Host observations of the product, kept with the status so a later read
    # can re-hash the file against what the lock runner saw.
    evidence = {"lock": lock.identity, "prefix": str(prefix), "product": observed,
                "closure": list(lock.product.runtime_closure), "verify": lock.product.verify,
                "kind": lock.product.kind, "supplied": supplied_notes}
    return install.Step("acquire[lock]", True, f"{lock.identity}: {summary}", evidence=evidence), binary


def prove(lock: Lock, prefix: Path, python: str, env: dict | None = None, *,
          cache: Path | None = None, emit=None, supplied: Path | None = None) -> dict:
    """Run a draft or proven lock into a clean prefix and report what was observed.

    Used by ``tools/lock_prove.py``. The host never calls this.
    """
    if prefix.exists() and any(prefix.iterdir()):
        raise LockInstallError("prove requires an empty prefix")
    step, binary = acquire(lock, prefix, python, env, cache=cache, emit=emit, supplied=supplied)
    ok, detail, observed = verify_product(lock, prefix, env, python) if step.ok else (False, step.detail, {})
    sizes = {}
    for artifact in lock.toolchain + lock.artifacts:
        cached = next((cache or prefix.parent / CACHE_DIR).glob(f"{artifact.sha256[:16]}-*"), None)
        if cached is not None:
            sizes[artifact.name] = cached.stat().st_size
    return {"ok": step.ok and ok, "step": step.detail, "verify": detail, "observed": observed,
            "artifact_sizes": sizes, "binary": str(binary) if binary else None}

