"""The install manifest — ``kiss.yaml``, one per KI.

A KI describes how to *operate* a model. It does not describe how to *obtain*
one: ``dag.yaml`` carries ``repo_url``, ``language`` and ``version``, but never
a build recipe. The manifest fills exactly that gap and nothing else.

Manifests are deliberately small and declarative. Anything that cannot be
expressed here is not forced into YAML — it is handed to an agent along with
the KI's own ``diagnostics/triplets.md``, which already encodes the
error/cause/remedy knowledge for that model.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import urlparse
import re

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

MANIFEST_VERSION = 1

#: Acquisition strategies, in rough order of how automatable they are.
STRATEGIES = ("pip", "download", "build", "wine", "bundled", "manual")

#: Hosts whose ``https://host/owner/name`` URLs are repositories ``git clone`` fetches.
GIT_HOSTS = ("github.com", "gitlab.com", "bitbucket.org", "codeberg.org", "gitee.com", "git.sr.ht")
_GIT_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/+-]{0,99}")


def git_repository(url) -> bool:
    """True when ``url`` names a repository ``git clone`` can fetch, not a web page.

    ``dag.yaml`` carries ``repo_url`` for every model, but for registration-gated
    software it is the vendor's download page (RZWQM2: a USDA-ARS page with a
    query string). Reading such a page as a Git remote produces an acquisition
    contract that can only fail, so the inference below refuses to.
    """
    text = str(url or "").strip()
    if not text:
        return False
    parsed = urlparse(text)
    if parsed.scheme not in {"https", "http", "git", "ssh"} or parsed.query or parsed.fragment:
        return False
    path = parsed.path.strip("/")
    if path.endswith(".git"):
        return True
    host = parsed.netloc.lower().rsplit("@", 1)[-1]
    return (host in GIT_HOSTS or host.startswith("git.")) and len(path.split("/")) == 2


def git_ref(version) -> str | None:
    """``version`` when it could name a Git tag, branch or commit; None for prose.

    A descriptive version such as "RZWQM2 (USDA-ARS release 4.2 lineage; Linux
    x86-64 binary main_ryzen)" is documentation, not a ref, and is never pinned.
    """
    text = str(version or "").strip()
    if not text or ".." in text or text.endswith(".lock") or not _GIT_REF.fullmatch(text):
        return None
    return text


@dataclass
class Acquire:
    """How to obtain the model executable."""

    strategy: str
    #: pip
    package: str | None = None
    #: download
    url: str | None = None
    archive_member: str | None = None
    sha256: str | None = None
    #: build
    repo: str | None = None
    ref: str | None = None
    commands: list[str] = field(default_factory=list)
    system_deps: list[str] = field(default_factory=list)
    #: where the executable lands, relative to the install prefix
    produces: str | None = None
    #: wine
    exe: str | None = None

    @classmethod
    def from_dict(cls, d: dict) -> "Acquire":
        strategy = d.get("strategy") or "manual"
        if strategy not in STRATEGIES:
            raise ValueError(f"unknown acquire strategy {strategy!r}; expected one of {STRATEGIES}")
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in d.items() if k in known})


@dataclass
class DataNeed:
    """A dataset the model needs that the repository does not ship."""

    role: str
    name: str
    why: str = ""
    url: str | None = None
    variables: list[str] = field(default_factory=list)
    optional: bool = False
    #: a path, relative to the role's root, whose presence means "satisfied"
    probe: str | None = None

    @classmethod
    def from_dict(cls, d: dict) -> "DataNeed":
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in d.items() if k in known})


#: How much of this recipe was actually observed to work, and by whom.
#:   observed   — the full recipe was executed on a clean machine and succeeded
#:   partial    — the end state was verified, but not the steps that produce it
#:   unverified — written from upstream documentation, never executed here
#:   manual     — deliberately not automatable (licence, registration, hardware)
VERIFICATION = ("observed", "partial", "unverified", "manual")


def validate_runtime_paths(value) -> dict | None:
    """Validate an opt-in projection format, never execution or readiness."""
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"version", "mode"}:
        raise ValueError("runtime_paths must contain exactly version and mode")
    if type(value["version"]) is not int or value["version"] != 1:
        raise ValueError("runtime_paths.version must be the integer 1")
    if not isinstance(value["mode"], str) or value["mode"] != "role_tokens":
        raise ValueError("runtime_paths.mode must be 'role_tokens'")
    return {"version": 1, "mode": "role_tokens"}


@dataclass
class Manifest:
    model: str
    binary_type: str = ""
    r_package: dict | None = None
    native_probe: dict | None = None
    julia_package: dict | None = None
    octave_package: dict | None = None
    python_script: dict | None = None
    verified: str = "unverified"
    #: Directory name under the ``binaries`` root that this KI's hardcoded
    #: paths expect. The authoring machine used its own naming (``modflow6``,
    #: ``VIC-5.1.0``) which rarely matches the KI directory name, so installing
    #: to the wrong one produces a working binary the KI cannot find.
    install_dir: str = ""
    #: Other KI packages that must be installed first. Several models in this
    #: estate are only useful coupled — VIC produces runoff but has no routing,
    #: so its own preflight demands CaMa-Flood. Declaring it lets kiss say which
    #: model is missing instead of reporting an opaque path failure.
    depends_on: list[str] = field(default_factory=list)
    acquire: Acquire | None = None
    python_deps: list[str] = field(default_factory=list)
    system_deps: list[str] = field(default_factory=list)
    data: list[DataNeed] = field(default_factory=list)
    #: Versioned model support tables, distinct from project forcing/observations.
    runtime_data: dict | None = None
    #: command proving the install works, run after preflight
    reference_case: str | None = None
    #: output emitted by the real model early in startup.  Some compiled
    #: solvers have no version flag: they print this banner, then stop because
    #: no project input was supplied.  The runnable probe uses the marker only
    #: to distinguish that model-owned input error from a missing interpreter.
    startup_marker: str = ""
    notes: str = ""
    #: free-text guidance handed to the agent when automation stops short
    agent_hint: str = ""
    #: Explicit portable role-token projection; grants no readiness or execution.
    runtime_paths: dict | None = None

    def __post_init__(self):
        self.runtime_paths = validate_runtime_paths(self.runtime_paths)

    @classmethod
    def load(cls, path: Path) -> "Manifest":
        if yaml is None:
            raise RuntimeError("pyyaml is required to read manifests: pip install pyyaml")
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        ver = raw.get("kiss_manifest_version")
        if ver != MANIFEST_VERSION:
            raise ValueError(
                f"{path}: manifest version {ver!r}, this kiss understands {MANIFEST_VERSION}"
            )
        ver_status = raw.get("verified", "unverified")
        if ver_status not in VERIFICATION:
            raise ValueError(
                f"{path}: verified={ver_status!r}, expected one of {VERIFICATION}"
            )
        from .runtime_data import validate_contract
        runtime_data = validate_contract(raw.get("runtime_data"))
        return cls(
            model=raw["model"],
            binary_type=raw.get("binary_type", ""),
            r_package=raw.get("r_package"),
            native_probe=raw.get("native_probe"),
            julia_package=raw.get("julia_package"),
            octave_package=raw.get("octave_package"),
            python_script=raw.get("python_script"),
            verified=ver_status,
            install_dir=raw.get("install_dir", ""),
            depends_on=list(raw.get("depends_on") or []),
            acquire=Acquire.from_dict(raw["acquire"]) if raw.get("acquire") else None,
            python_deps=list(raw.get("python_deps") or []),
            system_deps=list(raw.get("system_deps") or []),
            data=[DataNeed.from_dict(d) for d in (raw.get("data") or [])],
            runtime_data=runtime_data,
            runtime_paths=raw.get("runtime_paths"),
            reference_case=raw.get("reference_case"),
            startup_marker=raw.get("startup_marker", ""),
            notes=raw.get("notes", ""),
            agent_hint=raw.get("agent_hint", ""),
        )

    @classmethod
    def stub_for(cls, ki) -> "Manifest":
        """Best-effort manifest inferred from dag.yaml when none is written yet.

        This is explicitly a *starting point*, not a working recipe — it knows
        the repository and language but not how to build. ``kiss init`` will say
        so rather than pretending the install is automatic.
        """
        meta = ki.meta
        lang = (meta.get("language") or "").lower()
        repo_url = meta.get("repo_url") or None
        ref = git_ref(meta.get("version"))
        if lang == "python":
            acquire = Acquire(strategy="pip", repo=repo_url, ref=ref)
            reason = "no verified build recipe exists for this model yet."
        elif repo_url and git_repository(repo_url):
            acquire = Acquire(strategy="build", repo=repo_url, ref=ref)
            reason = "no verified build recipe exists for this model yet" + (
                "." if ref else "; its version is descriptive, not a Git ref, so none is pinned.")
        else:
            # A download page, a registration form or no source at all is not a
            # Git remote: no build/ref contract is invented for it. The model is
            # obtained by hand from that page, and the recipe says so.
            acquire = Acquire(strategy="manual", url=repo_url)
            reason = (f"{repo_url} is a web page, not a Git repository, so no build recipe can be "
                      "inferred; the model is obtained by hand from that page." if repo_url
                      else "dag.yaml names no source repository, so the model is obtained by hand.")
        return cls(
            model=ki.name,
            verified="unverified",
            acquire=acquire,
            notes=f"Inferred from dag.yaml — {reason}",
            agent_hint=(
                f"No hand-verified kiss.yaml exists for {ki.name}. Read SKILL.md and "
                f"dag.yaml in this KI, obtain the model from {meta.get('repo_url') or 'its home page'}, "
                "then make preflight_check.py pass. Record what worked as kiss.yaml."
            ),
        )

    @property
    def trustworthy(self) -> bool:
        """True only when the full recipe was executed and observed to succeed."""
        return self.verified == "observed"


def document(manifest: Manifest) -> dict:
    """Canonical effective recipe; absent opt-in fields preserve legacy identities."""
    runtime_paths = validate_runtime_paths(manifest.runtime_paths)
    value = asdict(manifest)
    if value.get("runtime_data") is None:
        value.pop("runtime_data", None)
    if runtime_paths is None:
        value.pop("runtime_paths", None)
    else:
        value["runtime_paths"] = runtime_paths
    return value
