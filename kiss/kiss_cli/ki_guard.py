"""Host-managed active KI baselines and explicit, verified candidate adoption.

This is an integrity boundary at host operations, not an OS filesystem sandbox.
External processes with the user's permissions can write files; their changes
must not become a verified active KI merely because a provider returned success.
"""
from __future__ import annotations

import hashlib
import contextlib
import json
import os
import shutil
import sys
import threading
import time
import uuid
from pathlib import Path

from . import firstrun


class KIIntegrityError(ValueError):
    pass


# Messages for bytes that differ from what this computer accepted. Every other
# integrity refusal means the bytes were never accepted here.
_CHANGED = ("Active KI changed", "Catalogue KI differs from its host baseline")


def integrity_problem(message: str) -> str:
    """Classify a refusal for the library card: 'edited' or 'not_accepted'."""
    return "edited" if str(message).startswith(_CHANGED) else "not_accepted"


def _bundled_fingerprints() -> dict[str, str]:
    """KI content digests the release build recorded for the library it bundled.

    Frozen builds only. The PyInstaller spec generates this module into the
    executable's archive, beside the code rather than the editable KI files, so
    a moved or reinstalled copy of the shipped bytes is recognised in any folder
    while any edited byte still needs KDT acceptance.
    """
    if not getattr(sys, "frozen", False):
        return {}
    try:
        import geoforge_bundled_library as bundled
    except ImportError:
        return {}
    return {str(name): str(digest) for name, digest in bundled.FINGERPRINTS.items()}


_LOCK = threading.RLock()
_WORKERS: dict[str, threading.RLock] = {}
_ACTIVE: dict[str, int] = {}


def _io(path: Path) -> Path:
    """Extended Win32 spelling for host backup I/O, not native model argv."""
    path = Path(path).absolute()
    value = str(path)
    if os.name == "nt" and not value.startswith("\\\\?\\"):
        value = "\\\\?\\UNC\\" + value[2:] if value.startswith("\\\\") else "\\\\?\\" + value
    return Path(value)


def _replace_record(temp: Path, target: Path) -> None:
    """Publish signed bytes atomically, tolerating brief Windows readers.

    A different Desktop process may still have the old record open without
    FILE_SHARE_DELETE. Retry that replacement only; never redo validation or
    signing, and never accept a persistent permission failure as success.
    """
    temp, target = _io(temp), _io(target)
    try:
        for attempt in range(40):
            try:
                temp.replace(target)
                return
            except PermissionError as error:
                if (os.name != "nt" or getattr(error, "winerror", None) not in {5, 32, 33}
                        or attempt == 39):
                    raise
                time.sleep(0.025)
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass  # A cleanup failure must not hide the original replacement error.


@contextlib.contextmanager
def operation(root: Path | None):
    """Serialize short host metadata/copy operations for one KI.

    This does not exclude external applications or other same-user processes.
    """
    if root is None:
        yield
        return
    key = os.path.normcase(str(Path(root).absolute()))
    with _LOCK:
        lock = _WORKERS.setdefault(key, threading.RLock())
    with lock:
        yield


@contextlib.contextmanager
def worker(root: Path | None):
    """Count live host workers without blocking cross-thread tool callbacks."""
    if root is None:
        yield
        return
    key = os.path.normcase(str(Path(root).absolute()))
    with operation(root), _LOCK:
        _ACTIVE[key] = _ACTIVE.get(key, 0) + 1
    try:
        yield
    finally:
        with operation(root), _LOCK:
            _ACTIVE[key] -= 1
            if not _ACTIVE[key]:
                _ACTIVE.pop(key)


def _no_workers(root: Path) -> None:
    key = os.path.normcase(str(Path(root).absolute()))
    if _ACTIVE.get(key, 0):
        raise KIIntegrityError("A host worker still uses this KI; recovery/adoption is deferred")


def _home() -> Path:
    override = os.environ.get("GEOFORGE_KI_GUARD_HOME")
    return Path(override).resolve() if override else firstrun.data_dir() / "ki-guard"


def _entry(root: Path) -> Path:
    identity = os.path.normcase(str(Path(root).absolute()))
    return _home() / hashlib.sha256(identity.encode()).hexdigest()[:12]


def _digest(root: Path) -> str:
    from .ki_verification import content_digest
    value = content_digest(_io(root))
    if not value:
        raise KIIntegrityError(f"Cannot establish a regular, contained KI tree: {root}")
    return value


def _copy(source: Path, target: Path, *, digest: str | None = None,
          check: str = "bytes") -> str:
    """Copy a KI tree and return the source digest the copy was made from.

    ``digest``: the source digest the caller has just taken (enrollment), so the source is
    not hashed again before copying. ki_copy.copytree hashes the source again after the copy
    and refuses unless it still equals it, and checks the copy: by its bytes, or with
    ``check="listing"`` (start-up baseline backups only, the user's choice 2026-12-13) by every
    entry's kind, size and link target. A backup's bytes are checked when it is used
    (recover_drift). A fresh start-up hashed every KI ten times before, now twice."""
    # Preserve exact bytes, including pre-existing caches. Hosted Python calls
    # suppress new bytecode; no source filename is silently excluded.
    from . import ki_copy
    known = digest or _digest(source)
    try:
        ki_copy.copytree(_io(source), _io(target), known_digest=known, check_copy=check)
    except KIIntegrityError:
        raise
    except ValueError as error:
        if "changed while copying" in str(error):
            raise KIIntegrityError("KI changed while copying; nothing was activated") from error
        raise
    return known


def _read(root: Path) -> dict | None:
    from . import flowgate
    receipts = flowgate.load().receipts
    path = _io(_entry(root) / "baseline.json")
    if not path.exists():
        return None
    if _home() == root or root in _home().parents:
        raise KIIntegrityError("KI baseline records must stay outside the KI")
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        valid = (isinstance(doc, dict) and receipts.verify(root, doc)
                 and doc.get("root") == str(root.absolute()))
    except (OSError, ValueError, TypeError) as exc:
        raise KIIntegrityError("Active KI baseline cannot be read") from exc
    if not valid:
        raise KIIntegrityError("Active KI baseline signature is invalid")
    return doc


def _container(root: Path) -> dict | None:
    """The folder holding a KI, as its file system identifies it.

    A folder deleted and created again at the same path is a different
    directory, so a record cannot outlive the installation it protected.
    """
    try:
        info = os.stat(_io(Path(root).absolute().parent))
    except OSError:
        return None
    return {"device": info.st_dev, "inode": info.st_ino} if info.st_ino else None


def _save(root: Path, digest: str, *, origin: str) -> dict:
    from . import flowgate
    receipts = flowgate.load().receipts
    container = _container(root)
    doc = receipts.sign(root, {"schema_version": 1, "root": str(root.absolute()),
                              "digest": digest, "origin": origin,
                              **({"container": container} if container else {})})
    entry = _entry(root)
    _io(entry).mkdir(parents=True, exist_ok=True)
    temp = entry / f"state-{uuid.uuid4().hex}.tmp"
    _io(temp).write_text(json.dumps(doc, indent=2), encoding="utf-8")
    _replace_record(temp, entry / "baseline.json")
    return doc


def is_managed(root: Path) -> bool:
    return _io(_entry(Path(root)) / "baseline.json").exists()


def _legacy_installation_roots() -> list[Path]:
    """The installed app's bootstrap locations, never cwd or a --models argument."""
    package = Path(__file__).resolve().parents[1]
    roots = [package.parent / "models", package / "data_kis",
             firstrun.data_dir() / "models", firstrun.data_dir() / "user_models",
             Path.home() / "kiss" / "models"]
    if getattr(sys, "frozen", False):
        roots.append(Path(sys.executable).resolve().parent / "models")
        bundled = getattr(sys, "_MEIPASS", None)
        if bundled:
            roots.extend([Path(bundled) / "models", Path(bundled) / "data_kis"])
    return list(dict.fromkeys(path.resolve() for path in roots))


def _legacy_inventory() -> tuple[dict, bool]:
    """Issue one host-wide migration inventory, not a new allowance per folder.

    An upgrade from the initial guard imports only signed recorded identities.
    A genuinely new install snapshots its known installed/default package roots
    once. Unrecognised --models directories never contribute bootstrap bytes.
    """
    from . import flowgate
    receipts = flowgate.load().receipts
    authority = _home() / "catalogues"
    path = _io(authority / "legacy-inventory.json")
    with operation(authority):
        if path.exists():
            try:
                doc = json.loads(path.read_text(encoding="utf-8"))
                if (not receipts.verify(authority, doc) or doc.get("schema_version") != 1
                        or doc.get("origin") != "one_time_legacy_inventory"):
                    raise KIIntegrityError("Legacy KI inventory signature is invalid")
                return doc, False
            except (OSError, ValueError, TypeError) as error:
                raise KIIntegrityError(f"Cannot read legacy KI inventory: {error}") from error
        records: dict[tuple[str, str], dict] = {}
        excluded: list[dict[str, str]] = []

        def add(root, digest, origin):
            if (not isinstance(root, str) or not isinstance(digest, str)
                    or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest)):
                raise KIIntegrityError("Recorded KI provenance has an invalid content identity")
            records[(root, digest)] = {"root": root, "digest": digest, "origin": origin}

        catalogues = list(_io(authority).glob("*.json")) if _io(authority).is_dir() else []
        for prior_path in catalogues:
            try:
                prior = json.loads(prior_path.read_text(encoding="utf-8"))
                source = Path(prior["root"])
                if (not receipts.verify(source, prior) or
                        prior.get("origin") != "host_catalogue_baseline"):
                    raise KIIntegrityError("Prior catalogue signature is invalid")
                for item in (prior.get("models") or {}).values():
                    add(item["root"], item["digest"], "signed_catalogue")
            except (OSError, KeyError, ValueError, TypeError) as error:
                raise KIIntegrityError(f"Cannot migrate prior catalogue {prior_path.name}: {error}") from error
        # Explicitly enrolled installations/projects are also existing host
        # provenance. Read their recorded hashes, never newly edited bytes.
        for prior_path in _io(_home()).glob("*/baseline.json"):
            try:
                prior = json.loads(prior_path.read_text(encoding="utf-8"))
                source = Path(prior["root"])
                if not receipts.verify(source, prior):
                    raise KIIntegrityError("Prior KI baseline signature is invalid")
                add(prior["root"], prior["digest"], "signed_baseline")
            except (OSError, KeyError, ValueError, TypeError) as error:
                raise KIIntegrityError(f"Cannot migrate prior KI baseline: {error}") from error
        if not catalogues:
            # Gather all known roots at once, so starting with a data-only or
            # alternate catalogue does not consume migration for built-in KIs.
            recorded_roots = {os.path.normcase(str(Path(item["root"]).absolute()))
                              for item in records.values()}
            for installed in _legacy_installation_roots():
                if not installed.is_dir():
                    continue
                for root in installed.iterdir():
                    if root.is_dir() and (root / "SKILL.md").is_file():
                        if os.path.normcase(str(root.absolute())) in recorded_roots:
                            continue  # Recorded original bytes outrank edited disk bytes.
                        try:
                            add(str(root.absolute()), _digest(root), "installed_bootstrap")
                        except (OSError, ValueError, RuntimeError) as error:
                            # One linked/unreadable package must not prevent
                            # valid, unrelated installed KIs from migrating.
                            # No digest is admitted for this root; recording
                            # the rejection in the once-only signed inventory
                            # also prevents a later fix from restarting trust.
                            excluded.append({"root": str(root.absolute()), "reason": str(error)})
        doc = receipts.sign(authority, {
            "schema_version": 1, "origin": "one_time_legacy_inventory",
            "models": sorted(records.values(), key=lambda item: (item["root"], item["digest"])),
            "excluded": sorted(excluded, key=lambda item: item["root"]),
        })
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + f".{uuid.uuid4().hex[:8]}.tmp")
        temp.write_text(json.dumps(doc, indent=2), encoding="utf-8")
        _replace_record(temp, path)
        return doc, True


def enroll_catalogue(catalog) -> dict:
    """Bind a catalogue to recorded legacy bytes or current KDT acceptance.

    Later unknown names need a current KDT acceptance. A signed first-use list
    binds legacy source bytes; this migration does not claim KDT verification.
    Individual failures are returned so unrelated KIs remain available.
    """
    from . import flowgate, ki_verification, published_acceptance
    source = Path(catalog.models_dir).absolute()
    authority = _home() / "catalogues"
    key = hashlib.sha256(os.path.normcase(str(source)).encode()).hexdigest()[:12]
    path = _io(authority / f"{key}.json")
    receipts = flowgate.load().receipts
    result = {"enrolled": [], "errors": {}, "legacy_migration": False}
    published = published_acceptance.catalogue_bindings(catalog)
    bundled = _bundled_fingerprints()
    try:
        legacy, migrated = _legacy_inventory()
        legacy_digests = {item["digest"] for item in legacy["models"]}
        result["legacy_migration"] = migrated
    except (OSError, ValueError, RuntimeError) as error:
        return {**result, "errors": {ki.name: str(error) for ki in catalog}}
    with operation(source):
        prior = None
        if path.exists():
            try:
                prior = json.loads(path.read_text(encoding="utf-8"))
                if not receipts.verify(source, prior) or prior.get("root") != str(source):
                    raise KIIntegrityError("Catalogue baseline signature is invalid")
            except (OSError, ValueError, TypeError) as exc:
                return {**result, "errors": {ki.name: str(exc) for ki in catalog}}
        known = dict((prior or {}).get("models") or {})
        for ki in catalog:
            root = Path(ki.root).absolute()
            try:
                digest = _digest(root)
                release = bundled.get(ki.name) == digest
                before = known.get(ki.name)
                if before is not None:
                    if before != {"root": str(root), "digest": digest} and not release:
                        accepted = _read(root)
                        if (before.get("root") != str(root) or accepted is None or
                                accepted.get("origin") != "verified_candidate" or accepted.get("digest") != digest):
                            raise KIIntegrityError("Catalogue KI differs from its host baseline; explicit verified adoption is required")
                elif not release:
                    known_baseline = _read(root)
                    recorded = bool(known_baseline and known_baseline.get("digest") == digest)
                    if not recorded and digest not in legacy_digests:
                        kind = ki_verification.detect_kind(root)
                        if (ki_verification.current_report(root, kind=kind) is None
                                and published.get(ki.name) != digest):
                            raise KIIntegrityError(
                                "New catalogue KI has no current KDT acceptance or exact recorded legacy provenance; "
                                "a new --models directory cannot restart migration")
                # Record source identity even if backing up a legacy tree fails;
                # a later attempt can only retry those same recorded bytes.
                known[ki.name] = {"root": str(root), "digest": digest}
                if release:
                    _adopt_release(root, digest)
                else:
                    enroll(root, digest=digest)
                result["enrolled"].append(ki.name)
            except (OSError, ValueError, RuntimeError) as exc:
                result["errors"][ki.name] = str(exc)
        doc = receipts.sign(source, {"schema_version": 1, "root": str(source),
                                     "origin": "host_catalogue_baseline", "models": known})
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + f".{uuid.uuid4().hex[:8]}.tmp")
        temp.write_text(json.dumps(doc, indent=2), encoding="utf-8")
        _replace_record(temp, path)
    return result


def _adopt_release(root: Path, digest: str) -> dict:
    """Record the exact bytes this release bundled as the root's baseline.

    Replaces an older baseline for the same root, as when an installer upgrade
    rewrites the bundled library in place. The digest is the build's record,
    never a value derived from whatever bytes happen to be on disk.
    """
    root = Path(root).absolute()
    if root.is_symlink():
        raise KIIntegrityError("Cannot enroll a linked KI root")
    if _home() == root or root in _home().parents:
        raise KIIntegrityError("KI baseline records must stay outside the KI")
    with operation(root), _LOCK:
        doc = _read(root)
        if doc is not None and doc.get("digest") == digest:
            return doc
        entry = _entry(root)
        backup = entry / digest[:12]
        _io(entry).mkdir(parents=True, exist_ok=True)
        if not _io(backup).exists():
            # the root is rehashed after copying; the backup's listing is checked, its bytes
            # when it is used (recover_drift)
            _copy(root, backup, digest=digest, check="listing")
        elif _digest(backup) != digest:
            raise KIIntegrityError("KI bytes differ from the release build record")
        return _save(root, digest, origin="bundled_release")


def enroll(root: Path, *, digest: str | None = None) -> dict:
    """Host creation/explicit legacy migration only; never called on agent exit.

    ``digest``: the root's digest the caller (enroll_catalogue) has just taken, so the root is
    not hashed again: a new backup copy is still checked against it, and so is the root after
    copying; an existing baseline must equal it, as require_intact would check."""
    root = Path(root).absolute()
    if root.is_symlink():
        raise KIIntegrityError("Cannot enroll a linked KI root")
    if _home() == root or root in _home().parents:
        raise KIIntegrityError("KI baseline records must stay outside the KI")
    with operation(root), _LOCK:
        doc = _read(root)
        if doc is not None:
            if digest is None:
                return require_intact(root)
            if not os.path.lexists(_io(root)) or root.is_symlink() or digest != doc["digest"]:
                return require_intact(root)          # the same refusal and message as before
            return doc
        digest = digest or _digest(root)
        entry = _entry(root)
        backup = entry / digest[:12]
        _io(entry).mkdir(parents=True, exist_ok=True)
        if not _io(backup).exists():
            # the root is rehashed after copying; the backup's listing is checked, its bytes
            # when it is used (recover_drift)
            _copy(root, backup, digest=digest, check="listing")
        elif _digest(backup) != digest:
            raise KIIntegrityError("Saved KI baseline content is inconsistent")
        return _save(root, digest, origin="existing_host_baseline")


def retire_removed(root: Path) -> Path | None:
    """Set aside the record of a KI whose whole installation folder was removed.

    Host setup only, before it decides between an active and a fresh KI.
    Removing or moving just the KI tree, or editing status files, never
    qualifies: the folder holding the KI must itself be a different directory
    from the one recorded. Records from before folder identities were kept
    qualify only if that folder was created after the record was written.
    The record and its backup are moved under retired/, never deleted.
    """
    root = Path(root).absolute()
    with operation(root), _LOCK:
        doc = _read(root)
        if doc is None or os.path.lexists(_io(root)):
            return None
        current, recorded = _container(root), doc.get("container")
        if current is None:
            return None
        if recorded is not None:
            removed = recorded != current
        else:
            info = os.stat(_io(root.parent))
            created = getattr(info, "st_birthtime", None)
            if created is None and os.name == "nt":
                created = info.st_ctime  # creation time on Windows before Python 3.12
            written = os.stat(_io(_entry(root) / "baseline.json")).st_mtime
            removed = created is not None and created > written
        if not removed:
            return None
        retired = _home() / "retired" / f"{_entry(root).name}-{uuid.uuid4().hex[:8]}"
        _io(retired.parent).mkdir(parents=True, exist_ok=True)
        _io(_entry(root)).rename(_io(retired))
        return retired


def release_untouched_projection(root: Path) -> Path | None:
    """Set aside a host projection nobody edited, so the host may project the KI again.

    The workspace bootstrap projects the KI for the provisional interpreter; a lock that
    carries its own environment then rebinds the runtime, and the copy embeds the old one
    (LISFLOOD, 2026-11-28). Only a copy whose bytes still equal its own baseline qualifies:
    edited bytes stay where they are and keep their record. The record moves under
    retired/, the tree is renamed beside the workspace; nothing is deleted.
    """
    root = Path(root).absolute()
    with operation(root), _LOCK:
        doc = _read(root)
        if doc is None or not os.path.lexists(_io(root)) or root.is_symlink():
            return None
        if _digest(root) != doc["digest"]:
            return None
        _no_workers(root)
        tag = uuid.uuid4().hex[:8]
        retired = _home() / "retired" / f"{_entry(root).name}-{tag}"
        _io(retired.parent).mkdir(parents=True, exist_ok=True)
        _io(_entry(root)).rename(_io(retired))
        aside = root.parent / f".geoforge-bootstrap-{root.name}-{tag}"
        _io(root).rename(_io(aside))
        return aside


def require_intact(root: Path, *, required: bool = True) -> dict | None:
    """Never enroll or accept changed bytes as a new baseline."""
    root = Path(root).absolute()
    with operation(root), _LOCK:
        doc = _read(root)
        if doc is None:
            if not required:
                return None
            raise KIIntegrityError(f"KI has no host baseline: {root}")
        if not os.path.lexists(_io(root)):
            raise KIIntegrityError(
                f"Active KI was removed: {root}. Restore it, or install into a new empty folder.")
        if root.is_symlink() or _digest(root) != doc["digest"]:
            raise KIIntegrityError(
                f"Active KI changed: {root}. Keep edits in a KI draft and verify "
                "the exact candidate through KDT before adoption; this KI cannot run or be marked ready.")
        return doc


#: Status reads only: KI root -> (baseline digest, fingerprint of the file listing it was verified with)
_STATUS_VERIFIED: dict[str, tuple[str, bytes]] = {}


def _listing_fingerprint(root: Path) -> bytes | None:
    """Names, kinds, sizes, modification times and link targets of every entry (not the bytes)."""
    from . import ki_tree
    try:
        rows = ki_tree.scan(root).entries
    except (ki_tree.TreeError, OSError, ValueError):
        return None
    listing = [(row.relative, row.kind, row.size,
                0 if row.kind == "directory" else row.mtime_ns, row.target) for row in rows]
    return hashlib.sha256(repr(listing).encode("utf-8", "surrogatepass")).digest()


def require_intact_for_status(root: Path, *, required: bool = True) -> dict | None:
    """require_intact for status displays (the catalogue every chat turn shows the agent, the
    library view). The full hash is reused while the KI's baseline and file listing are unchanged,
    so an edit that keeps every size and modification time shows only when the KI is next
    checked by require_intact, which every run, setup and adoption still calls."""
    root = Path(root).absolute()
    key = os.path.normcase(str(root))
    with operation(root), _LOCK:
        doc = _read(root)
        if doc is None:
            _STATUS_VERIFIED.pop(key, None)
            if not required:
                return None
            raise KIIntegrityError(f"KI has no host baseline: {root}")
        if not os.path.lexists(_io(root)):
            _STATUS_VERIFIED.pop(key, None)
            raise KIIntegrityError(
                f"Active KI was removed: {root}. Restore it, or install into a new empty folder.")
        before = None if root.is_symlink() else _listing_fingerprint(root)
        if before is not None and _STATUS_VERIFIED.get(key) == (doc["digest"], before):
            return doc
        _STATUS_VERIFIED.pop(key, None)
        if root.is_symlink() or _digest(root) != doc["digest"]:
            raise KIIntegrityError(
                f"Active KI changed: {root}. Keep edits in a KI draft and verify "
                "the exact candidate through KDT before adoption; this KI cannot run or be marked ready.")
        # remember the listing only if nothing moved while the bytes were hashed
        if before is not None and _listing_fingerprint(root) == before:
            _STATUS_VERIFIED[key] = (doc["digest"], before)
        return doc


def reject_write(root: Path, path: Path) -> None:
    root, path = Path(root).resolve(), Path(path).resolve()
    if is_managed(root) and (path == root or root in path.parents):
        raise KIIntegrityError(
            "Active KI files are read-only to setup/project tools. Create a KI draft; "
            "only an exact candidate passing the host KDT gate may be adopted.")


def preserve_drift(root: Path) -> Path | None:
    """Copy changed bytes for review; never alter a possibly still-used tree."""
    root = Path(root).absolute()
    with operation(root), _LOCK:
        doc = _read(root)
        if doc is None or _digest(root) == doc["digest"]:
            return None
        draft = root.parent / f"ki-draft-{uuid.uuid4().hex[:12]}"
        _copy(root, draft)
        return draft


def recover_drift(root: Path, *, quiescent: bool = False) -> Path | None:
    """Preserve changed bytes and restore known source only after workers stop.

    Both trees are renamed locally; the rejected tree is never deleted. If any
    verification or rename fails, fail closed instead of claiming restoration.
    """
    root = Path(root).absolute()
    with operation(root), _LOCK:
        doc = _read(root)
        if doc is None:
            return None
        try:
            if _digest(root) == doc["digest"]:
                return None
        except KIIntegrityError:
            pass
        if not quiescent:
            raise KIIntegrityError("KI drift detected; stop active workers before preserving/restoring the KI")
        _no_workers(root)
        if root.is_symlink() or not root.is_dir():
            raise KIIntegrityError("KI root was replaced or removed; manual recovery is required")
        backup = _entry(root) / doc["digest"][:12]
        if _digest(backup) != doc["digest"]:
            raise KIIntegrityError("Known KI backup failed its content check; restoration refused")
        restored = root.parent / f".ki-restore-{uuid.uuid4().hex[:12]}"
        draft = root.parent / f"ki-draft-{uuid.uuid4().hex[:12]}"
        _copy(backup, restored)
        _io(root).rename(_io(draft))
        try:
            _io(restored).rename(_io(root))
        except OSError:
            _io(draft).rename(_io(root))
            raise
        require_intact(root)
        return draft


def activate(root: Path, draft: Path, report: dict, *, quiescent: bool = False) -> dict:
    """Explicit host adoption; callers own user review and project invalidation."""
    from .ki_verification import require_current, detect_kind
    return _activate_checked(root, draft,
        validate=lambda candidate: require_current(candidate, report, kind=detect_kind(candidate)),
        origin="verified_candidate", quiescent=quiescent)


def activate_maintenance(root: Path, draft: Path, report: dict, *, source: dict | None = None,
                         quiescent: bool = False) -> dict:
    """Adopt only an exact bounded maintenance revision of this active KI.

    The separate receipt never satisfies the ordinary authoring/import gate.
    The investigation caller still owns three reviews and project invalidation.
    """
    from . import ki_maintenance_registry as ki_maintenance_dispatch
    root = Path(root).resolve()

    def validate(candidate):
        accepted = ki_maintenance_dispatch.require_current(candidate, report, source=source)
        provenance = accepted["source"]
        if (Path(provenance["original_root"]).resolve() != root
                or _digest(root) != provenance["base_digest"]):
            raise KIIntegrityError("Maintenance evidence belongs to another active KI revision")
        return accepted

    return _activate_checked(root, draft, validate=validate,
        origin="verified_maintenance_candidate", quiescent=quiescent)


def _activate_checked(root: Path, draft: Path, *, validate, origin: str,
                      quiescent: bool) -> dict:
    """Shared replacement mechanics; each public entry owns its exact gate."""
    if not quiescent:
        raise KIIntegrityError("Stop active workers before adopting a KI revision")
    root, draft = Path(root).resolve(), Path(draft).resolve()
    if root == draft or root in draft.parents or draft in root.parents:
        raise KIIntegrityError("Candidate and active KI must be separate trees")
    with operation(root), _LOCK:
        _no_workers(root)
        require_intact(root)
        validate(draft)
        digest = _digest(draft)
        replacement = root.parent / f".ki-adopt-{uuid.uuid4().hex[:12]}"
        _copy(draft, replacement)
        validate(draft)
        if _digest(replacement) != digest:
            raise KIIntegrityError("Candidate copy does not match the verified bytes")
        backup = _entry(root) / digest[:12]
        if not _io(backup).exists():
            _copy(replacement, backup)
        if _digest(backup) != digest:
            raise KIIntegrityError("Candidate backup failed its content check")
        require_intact(root)
        previous = root.parent / f"ki-previous-{uuid.uuid4().hex[:12]}"
        _io(root).rename(_io(previous))
        try:
            _io(replacement).rename(_io(root))
            return _save(root, digest, origin=origin)
        except (OSError, ValueError):
            # Preserve both revisions; a failed state update must not activate.
            if root.exists():
                _io(root).rename(_io(replacement))
            _io(previous).rename(_io(root))
            raise
