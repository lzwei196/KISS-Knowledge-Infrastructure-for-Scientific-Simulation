"""The one installation engine: the Setup job, ``kiss init`` and the lock route all run this.

Stage 7 of the stabilisation plan (docs/DESKTOP-INSTALL-STABILITY-ASSESSMENT-2026-11-17.md,
section 3.6). Until this module existed the Desktop (``gui._run_install``) and
the CLI (``cli.cmd_init``) each had their own eight-step installer and drifted.
This is that engine, moved out of ``gui.py`` verbatim and then given what the
plan asks for: one policy, one lock runner, one host verdict, and the runtime
rebinding a lock that provides its own interpreter needs.

Nothing here talks to an AI provider. The agent path reaches software only
through ``run(..., lock=...)`` with a lock the host proved (repair mode).
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import tomllib
from pathlib import Path

from . import (handoff, install, install_locations, install_verdict, ki_guard, ki_updates, ki_verification,
               lock_install, paths, port, runnable, runtime_data, settings, setup as setup_flow, setup_jobs,
               software_verification)
from .manifest import Manifest, document as manifest_document


def _installation_config_after_setup(cfg, *, root: Path | None = None):
    """Read one exact saved binding; never substitute a parent or stale config."""
    root = Path(root if root is not None else cfg.root).expanduser().resolve()
    if Path(cfg.root).expanduser().resolve() != root:
        raise ValueError("setup changed the installation workspace root")
    config_path = root / paths.CONFIG_NAME
    if not config_path.is_file():
        raise FileNotFoundError(f"installation configuration missing: {config_path}")
    text = config_path.read_text(encoding="utf-8")
    try:
        raw = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        # Preserve legacy Windows path compatibility without rewriting the
        # installer's file or reading a second, potentially different binding.
        raw = tomllib.loads(paths._repair_backslash_strings(text))
    values = raw.get("kiss")
    if not isinstance(values, dict):
        raise ValueError("installation configuration requires a [kiss] table")
    for name in ("root", "python"):
        value = values.get(name)
        if not isinstance(value, str) or not value.strip() or "\0" in value:
            raise ValueError(f"installation configuration requires a nonempty kiss.{name} string")
    if Path(values["root"]).expanduser().resolve() != root:
        raise ValueError("setup changed the installation workspace root")
    role_paths = raw.get("paths", {})
    if not isinstance(role_paths, dict):
        raise ValueError("installation configuration [paths] must be a table")
    for name, value in role_paths.items():
        if not isinstance(value, str) or not value.strip() or "\0" in value:
            raise ValueError(f"installation configuration paths.{name} must be a nonempty string")
    current = paths.KissConfig.default(root)
    current.python = values["python"]
    current.relocation = values.get("relocation", current.relocation)
    if current.relocation not in ("none", "sandbox", "port", "symlink"):
        raise ValueError("installation configuration has an unsupported relocation mode")
    current.roles.update({name: Path(value).expanduser() for name, value in role_paths.items()})
    return current


def _runtime_binding_check(cfg, expected: str, *, root: Path) -> install.Step:
    """Do not certify settings saved while a different runtime was checked."""
    try:
        saved = _installation_config_after_setup(cfg, root=root)
        unchanged = (software_verification.runtime_identity(cfg) == expected and
                     software_verification.runtime_identity(saved) == expected)
    except (OSError, ValueError, TypeError) as error:
        return install.Step("runtime-config", False,
                            f"Cannot verify saved installation configuration: {error}")
    return install.Step("runtime-config", unchanged,
                        "Saved runtime bindings match the completed check." if unchanged else
                        "Runtime settings changed during verification. Recheck the saved configuration.")


def _setup_projection_check(ki, live_ki, cfg, *, library_root=None, manifest=None) -> install.Step:
    """Prove that the setup KI and helpers use the saved runtime's paths.

    Re-running an old materialized preflight with a new launcher does not
    update its embedded engine/data/helper paths. Signed projection lineage
    must still match. Legacy copies can be compared with a fresh, disposable
    projection, but this check never replaces, enrolls or adopts active files.
    """
    from . import helper_identity, ki_adaptations
    try:
        live = Path(live_ki.root).absolute()
        expected = Path(cfg.root).resolve() / "ki"
        if live != expected or live.resolve() != expected or live_ki.name != ki.name:
            raise ValueError("Final setup verification requires this installation workspace's exact KI")
        ki_guard.require_intact(live)
        ki_guard.require_intact(ki.root)
        if manifest is None and ki.manifest is None and library_root is not None:
            shipped = Path(library_root) / "kiss" / "manifests" / f"{ki.name}.yaml"
            if shipped.is_file():
                manifest = Manifest.load(shipped)
        repair = ki_adaptations.setup_repair(live, cfg, source=ki.root, model=ki.name,
            library_root=library_root, manifest=manifest)
        if repair is None:
            ki_adaptations.refresh_projection(live, cfg, source=ki.root, model=ki.name,
                library_root=library_root, manifest=manifest)
        lineage = None if repair else ki_adaptations.projection(live, cfg)
        if lineage is not None and lineage["upstream_digest"] != ki_verification.content_digest(ki.root):
            raise ValueError("The active KI projection belongs to a different selected portable source")
        if lineage is not None and ki_adaptations.runtime_path_contract(ki.root, ki.name, manifest) != lineage["context"].get("runtime_paths"):
            raise ValueError("The effective runtime path declaration changed after projection")
        if lineage is None and repair is None:
            if Path(ki.root).resolve() == live:
                raise ValueError("This legacy KI has no portable source proving its saved runtime paths")
            with install.scratch_directory(".setup-binding-", None) as temporary:
                candidate = Path(temporary) / "ki"
                report, _paths = ki_adaptations.project_runtime(
                    ki.root, candidate, cfg, model=ki.name, target_root=live, manifest=manifest)
                if (report.unresolved or report.corrupted or
                        helper_identity.package_files(candidate) != helper_identity.package_files(live)):
                    raise ValueError("The active legacy KI differs from its final saved runtime projection")
        common = cfg.roles.get("ki_tools_common")
        source = Path(library_root) / "ki_tools_common" if library_root is not None else None
        # Admitted stdlib readers may have no helper package. If either side
        # exists, however, the bound helper cannot be omitted from this proof.
        if (common is not None and Path(common).exists()) or (source is not None and source.exists()):
            if common is None or not Path(common).is_dir() or source is None or not source.is_dir():
                raise ValueError("The saved shared helpers or their selected portable source are missing")
            common = Path(common)
            actual = helper_identity.package_files(common)
            if not actual:
                raise ValueError("The saved shared helper package is empty")
            marker = common / helper_identity.MARKER
            pinned = common.parent.name == "ktc" and re.fullmatch(r"[0-9a-f]{12}", common.name)
            if marker.exists() or pinned:
                binding, actual, legacy = helper_identity.checked_marker(common)
                if not legacy:
                    wanted = {"policy": setup_flow.COMMON_MATERIALISATION_POLICY,
                              "source_files": helper_identity.package_files(source),
                              "python": str(cfg.python), "relocation": cfg.relocation,
                              "platform": sys.platform,
                              "roles": {key: str(value) for key, value in cfg.roles.items()
                                        if key != "ki_tools_common"}}
                    if binding != wanted:
                        raise ValueError("The saved shared helpers were projected for different source/runtime paths")
            # Also prove legacy helpers and marker consistency against the
            # selected source; a marker alone is not publisher provenance.
            with install.scratch_directory(".setup-helpers-", None) as temporary:
                candidate = Path(temporary) / "helpers"
                report = port.materialise(source, candidate, cfg)
                if (report.unresolved or report.corrupted or
                        helper_identity.package_files(candidate) != actual):
                    raise ValueError("The saved shared helpers differ from their final runtime projection")
        return install.Step("runtime-projection", True,
                            "Setup KI and shared helpers match the final saved runtime paths.")
    except (OSError, ValueError, TypeError, RuntimeError) as error:
        return install.Step("runtime-projection", False,
            f"Cannot verify the saved runtime projection: {error}. "
            "The active KI and helpers were preserved. Restore their previous saved runtime paths, "
            "or select an unused Model installation workspace in Setup and use Existing installation "
            "to bind the intended engine before running setup again. A fresh project's independently "
            "projected KI can also be checked against the saved runtime; this installation is not verified.")


def _place_selected_existing_install(ki, man, cfg, selected: str) -> dict:
    """Connect one explicit selection; discovering a candidate grants no adoption."""
    from pathlib import PureWindowsPath

    install.check_cancelled()
    selected_path = Path(selected).expanduser()
    if not selected_path.is_absolute() or not selected_path.exists():
        raise ValueError(f"Selected existing installation is missing or not absolute: {selected_path}")
    report = {"schema_version": 1, "state": "not_placed", "model": ki.name,
              "selected_path": str(selected_path), "notes": [], "checked_at": time.time(),
              "verified": False}
    if setup_flow.python_installation(man):
        if str(selected_path.absolute()) != cfg.python:
            report["reason"] = "Selected Python must be validated and bound before preparing the KI workspace."
            return report
        report.update(state="placed", source_binary=cfg.python, managed_binary=None,
                      notes=["Existing Python is bound read-only; model requirements still need verification."])
        return report
    product = getattr(getattr(man, "acquire", None), "produces", None)
    if not product or getattr(man.acquire, "strategy", None) == "pip":
        report["reason"] = "No native executable placement contract; the agent must inspect the selected path."
        return report
    relative = Path(product)
    if (not relative.parts or relative.is_absolute() or relative.drive or
            PureWindowsPath(product).drive or PureWindowsPath(product).root or ".." in relative.parts):
        raise ValueError("The selected installation requires a bounded relative manifest product.")
    variants = [relative]
    if os.name == "nt" and relative.suffix.lower() != ".exe":
        variants.insert(0, relative.with_name(relative.name + ".exe"))
    if selected_path.is_dir():
        candidates = [(selected_path / variant, variant) for variant in variants]
    elif selected_path.is_file():
        candidates = [(selected_path, variant) for variant in variants
                      if tuple(os.path.normcase(p) for p in selected_path.parts[-len(variant.parts):]) ==
                      tuple(os.path.normcase(p) for p in variant.parts)]
    else:
        candidates = []
    matches = [(candidate, variant) for candidate, variant in candidates if candidate.is_file()]
    if not matches:
        report["reason"] = (f"Selected path does not match the exact declared product {product}; "
                            "the agent must inspect this path without a broader search.")
        return report
    binary, native_relative = matches[0]
    distribution = binary
    for _ in native_relative.parts:
        distribution = distribution.parent
    distribution = distribution.resolve()
    if not binary.resolve().is_relative_to(distribution):
        raise ValueError("Selected executable escapes its declared distribution.")
    workspace = Path(cfg.root).resolve()
    if not Path(cfg.roles["binaries"]).resolve().is_relative_to(workspace):
        raise ValueError("Existing software placement must stay inside this setup workspace.")
    prefix = Path(cfg.roles["binaries"]) / install.install_dir_for(ki, man)
    # The compatibility helper preserves existing paths. Detect a conflicting
    # declared checkout before it can silently leave the KI using other bytes.
    expected = []
    for declaration in runnable.declared(ki):
        want = Path(port.unsubstitute(declaration, cfg)[0])
        if not want.is_absolute():
            continue
        tails = [native_relative.parts]
        if os.name == "nt" and native_relative.suffix.lower() == ".exe":
            tails.append(native_relative.with_suffix("").parts)
        if want.parts[-len(native_relative.parts):] not in tails:
            continue
        checkout = want
        for _ in native_relative.parts:
            checkout = checkout.parent
        if not checkout.parent.resolve().is_relative_to(workspace):
            raise ValueError(f"Declared installation path is outside the setup workspace: {checkout}")
        if os.path.lexists(checkout):
            if not any(target.exists() and os.path.samefile(checkout, target)
                       for target in (distribution, prefix)):
                raise ValueError(f"Existing installation conflict at the KI's declared path: {checkout}")
        expected.append((checkout, native_relative))
    managed, notes = install.place_agent_install(man, binary, cfg)
    install.check_cancelled()
    notes.extend(install.place_where_the_ki_expects(ki, managed, cfg, prefix))
    for checkout, product_path in expected:
        if not (checkout / product_path).is_file():
            raise ValueError(f"Could not place the selected installation at {checkout / product_path}")
    install.check_cancelled()
    report.update(state="placed", source_binary=str(binary),
                  managed_binary=str(managed), notes=notes)
    return report



def _start_runtime_verification(root: Path, model: str) -> None:
    """Revoke old readiness before any new verification operation can fail."""
    from . import setup_status
    status_path = root / "status.json"
    current = setup_status.begin(root, setup_status.read(root), model=model, operation="verification")
    current["primary_error"] = {"name": "verification-pending", "detail": "Software verification has not completed."}
    setup_jobs._write(status_path, current)


def _setup_job_cleanup(root: Path, model: str, state: str) -> None:
    """Commit unsuccessful setup without leaving a late verification PASS.

    The job manager calls this while serializing finalization with Stop and
    before releasing the installation lease. Logs and partial files survive.
    """
    if state == "completed":
        return
    status_path = root / "status.json"
    prior = ki_updates._read_json(status_path)
    error = prior.get("primary_error")
    if state in {"cancelled", "interrupted"} or not error or prior.get("ok"):
        error = {"name": "setup-" + state, "detail":
                 f"Setup {state.replace('_', ' ')}; verification did not complete."}
    prior.update(model=model, ok=False, verified_at=None, verification_identity=None,
                 runtime_identity=None, ki_content_digest=None, installation_ready=False,
                 primary_error=error)
    status_path.write_text(json.dumps(prior, indent=2), encoding="utf-8")
    install_locations.invalidate_verification(root)
    probe_path = root / "installation-test.json"
    if probe_path.is_file():
        probe = ki_updates._read_json(probe_path)
        probe.update(usable=False, state=state, summary=error["detail"])
        probe_path.write_text(json.dumps(probe, indent=2), encoding="utf-8")



def run(ki, man: Manifest, root: Path, emit, repo_root: Path,
                *, provider_id: str = "",
                installation_only: bool = False, project=None,
                stop=None, turn_id=None, dependency_check=None,
                installation_mode: str = "new", existing_path: str | None = None,
                lock=None, explicit_python: str | None = None, relocation: str | None = None) -> dict | None:
    """Run installation under the owning chat's cancellation scope.

    Returns the status document the engine wrote (``None`` when it stopped
    before writing one, e.g. an unreadable saved configuration).
    """
    from contextlib import nullcontext
    from . import software_history
    verification_context = software_history.capture()
    context = (nullcontext() if install._CANCELLATION.get() is not None else
               install.cancellation_context(project or root, stop=stop, turn_id=turn_id))
    try:
        with context:
            return _run(ki, man, root, emit, repo_root,
                                provider_id=provider_id, installation_only=installation_only,
                                dependency_check=dependency_check,
                                installation_mode=installation_mode, existing_path=existing_path,
                                verification_context=verification_context, lock=lock,
                                explicit_python=explicit_python, relocation=relocation)
    except install.InstallStopped as exc:
        root.mkdir(parents=True, exist_ok=True)
        status_path = root / "status.json"
        try:
            status = json.loads(status_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            status = {}
        status.update(model=ki.name, ok=False, verified_at=None, verification_identity=None,
                      runtime_identity=None,
                      installation_ready=False, interrupted=True, checked_at=time.time(),
                      primary_error={"name": "interrupted", "detail": str(exc)})
        software_history.record_status(root, ki.name, status,
            verification_context=verification_context,
            check_scope="installation_only" if installation_only else "full_software_verification",
            outcome="cancelled", checks=[{"name": "interrupted", "ok": False, "skipped": False}])
        status_path.write_text(json.dumps(status, indent=2), encoding="utf-8")
        emit(f"\n{ki.name} installation stopped by the user. Partial files were retained.\n")
        return status


def _run(ki, man: Manifest, root: Path, emit, repo_root: Path,
                 *, provider_id: str = "", installation_only: bool = False,
                 dependency_check=None, installation_mode: str = "new",
                 existing_path: str | None = None, verification_context=None,
                 lock=None, explicit_python: str | None = None, relocation: str | None = None) -> dict | None:
    """The same six steps as ``kiss init``, streamed line by line.

    ``lock`` is a proven :class:`ki_lock.Lock` for this host. When present and
    the installation is new, acquisition and Python pins come from the lock
    and nothing is improvised; the manifest still describes the KI's needs.
    """
    from . import software_history
    source_ki = ki
    root.mkdir(parents=True, exist_ok=True)
    # Every KI loses its previous ready verdict when a new attempt starts,
    # including bundled/imported packages without a snapshot identity.
    _start_runtime_verification(root, ki.name)
    verification_identity = software_verification.identity(ki, man, repo_root)
    cfg_file = root / paths.CONFIG_NAME
    if cfg_file.exists():
        try:
            cfg = setup_flow.load_runtime_config(root)
        except (OSError, ValueError, TypeError) as error:
            status = ki_updates._read_json(root / "status.json")
            status["primary_error"] = {"name": "runtime-config", "detail": str(error)}
            ki_updates._atomic_json(root / "status.json", status)
            _setup_job_cleanup(root, ki.name, "failed")
            failed = ki_updates._read_json(root / "status.json")
            failed["checked_at"] = time.time()
            software_history.record_status(root, ki.name, failed,
                verification_context=verification_context,
                check_scope="installation_only" if installation_only else "full_software_verification",
                outcome="failed", checks=[{"name": "runtime-config", "ok": False, "skipped": False}])
            ki_updates._atomic_json(root / "status.json", failed)
            emit(f"Cannot prepare saved runtime configuration: {error}\n")
            return
        emit(f"using {cfg_file}\n")
    else:
        cfg = paths.KissConfig.default(root)
        if explicit_python or relocation:
            # kiss init: the command line's explicit interpreter and relocation
            # choices seed a fresh configuration; a saved one is never rewritten.
            cfg.python = explicit_python or install.runtime_python(sys.executable)
            cfg.relocation = relocation or cfg.relocation
    network_env = (settings.with_provider_proxy(provider_id, {})
                   if provider_id else None)

    if installation_mode not in {"new", "existing"}:
        raise ValueError("Installation mode must be new or existing")
    if installation_mode != "new":
        lock = None
    strategy = ("lock" if lock is not None else "existing" if installation_mode == "existing"
                else man.acquire.strategy if man.acquire else "none")
    readonly_python = installation_mode == "existing" and setup_flow.python_installation(man)
    lock_interpreter = False
    emit(f"\ninitialising {ki.name} (strategy: {strategy})\n\n")
    if lock is not None:
        emit(f"  lock: {lock.identity}; {len(lock.artifacts)} pinned artifact(s), "
             f"{len(lock.toolchain)} toolchain artifact(s), {len(lock.build)} build step(s)\n")
    result = install.InstallResult(model=ki.name)

    def step(label: str, s):
        install.check_cancelled()
        result.add(s)
        emit(f"  {label:<22} {s.mark}\n")
        if not s.ok and s.detail:
            for ln in s.detail.strip().splitlines()[:8]:
                emit(f"      {ln}\n")
        install.check_cancelled()
        return s

    def pause_for_user(need) -> dict:
        # Stage 6: gated software. The host, not an agent, asks the user for
        # the exact file and verifies it; the attempt pauses honestly.
        request = lock_install.manual_request(need, root, lock)
        setup_flow.request_user(root, request)
        step(f"[6/{total}] acquire", install.Step("acquire[lock]", False, request["message"]))
        emit(f"\nWaiting for the user: {request['title']}.\n")
        from . import setup_status
        paused = setup_status.read(root)
        paused.update({
            "model": ki.name, "ok": False, "checked_at": time.time(), "interrupted": False,
            "verified_at": None, "verification_identity": None, "runtime_identity": None,
            "ki_content_digest": None, "installation_only": installation_only,
            "lock": lock.identity, "lock_product": None, "installation_ready": None,
            "software_version": (ki.meta or {}).get("version"),
            "primary_error": {"name": "manual-file", "detail": request["message"][:4000]},
            "steps": [{"name": s.name, "ok": s.ok, "skipped": s.skipped, "detail": s.detail[:4000],
                       "commands": s.commands[:20], "evidence": getattr(s, "evidence", {})} for s in result.steps],
        })
        setup_jobs._write(root / "status.json", paused)
        return paused

    # Stage 7: a lock that provides its own interpreter (a conda environment)
    # is acquired first, and the workspace runtime is bound to that interpreter
    # before the KI is materialised. Everything after runs as for an existing,
    # read-only interpreter: no venv, helpers projected not installed, declared
    # Python dependencies checked by import inside the environment.
    # Where the KI expects its software: the manifest's install_dir, else the
    # directory the KI's own preflight names under KISSPATH_BINARIES.
    install_dir = install.install_dir_for(ki, man)
    interpreter_lock = lock is not None and lock.python_interpreter is not None
    early_acquire = None
    if interpreter_lock:
        prefix = cfg.roles["binaries"] / install_dir
        emit(f"  lock interpreter: {lock.python_interpreter}; acquiring the environment before the runtime is bound\n")
        install.check_cancelled()
        try:
            early_acquire = lock_install.acquire(lock, prefix, cfg.python, env=network_env, emit=emit,
                                                 supplied=root / setup_flow.USER_FILES_DIR)
        except lock_install.ManualInputNeeded as need:
            return pause_for_user(need)
        if early_acquire[0].ok:
            interpreter = (prefix / lock.python_interpreter).resolve()
            env_root = (prefix / Path(lock.python_interpreter).parts[0]).resolve() if len(Path(lock.python_interpreter).parts) > 1 else prefix.resolve()
            cfg.python = str(interpreter)
            cfg.roles["python_env"] = env_root
            setup_flow.save_runtime_config(cfg)
            readonly_python = True
            lock_interpreter = True   # the lock built this environment: the host owns it and may install the helpers into it
            existing_path = str(interpreter)
            emit(f"  runtime bound to the lock's interpreter: {interpreter}\n")
            # The workspace bootstrap projected the shared helpers for the
            # provisional venv interpreter moments ago. They embed that
            # interpreter, so for a workspace that is not yet an active KI they
            # are re-projected for the lock's interpreter instead of being
            # refused as "differing" (CWatM, 2026-11-28).
            import shutil as _shutil
            # The same holds for the KI copy the bootstrap projected: an untouched copy (its
            # bytes still equal its baseline) is set aside so step 3 projects it for the lock's
            # interpreter; an edited copy stays and is reported as such (LISFLOOD, 2026-11-28).
            if ki_guard.is_managed(root / "ki") and ki_guard.release_untouched_projection(root / "ki") is not None:
                emit("  bootstrap KI copy set aside; projected again for the lock's interpreter" + chr(10))
            bootstrap_helpers = root / "ki_tools_common"
            if bootstrap_helpers.is_dir() and not (root / "ki" / "SKILL.md").exists() and not ki_guard.is_managed(root / "ki"):
                _shutil.rmtree(bootstrap_helpers, ignore_errors=True)
                emit("  shared helpers re-projected for the lock's interpreter" + chr(10))

    # Select the final runtime and helper binding before making an immutable
    # working copy. Later switching Python leaves literal paths in that copy
    # pointing at the previous interpreter even when kiss.toml is current.
    total = 7 if installation_only else 8
    live = root / "ki"
    python_step = step(f"[1/{total}] python env",
        setup_flow.prepare_existing_python(cfg, live, existing_path) if readonly_python
        else setup_flow.prepare_python(cfg, live, explicit_python=explicit_python))
    if python_step.ok:
        setup_flow.save_runtime_config(cfg)
    step(f"[2/{total}] ki_tools_common", (
         install.Step("ki-tools-common", False, "not run because Python preparation failed", skipped=True)
         if not python_step.ok else setup_flow.prepare_readonly_helpers(cfg, repo_root)
         if readonly_python and not lock_interpreter else install.install_ki_tools_common(cfg, repo_root)
         if install.needs_shared_tools(ki, man) else
         install.Step("ki_tools_common", True, "Not required: source-bound stdlib data reader", skipped=True)))
    if result.ok:
        setup_flow.save_runtime_config(cfg)
        install.check_cancelled()
        mrep = setup_flow.materialise_active(ki.root, live, cfg, manifest=man, library_root=repo_root)
        ok = not mrep.unresolved and not mrep.corrupted
        step(f"[3/{total}] materialise KI", install.Step(
            "materialise", ok,
            f"{mrep.tokens_replaced} placeholders resolved into {live}" if ok else
            "; ".join(filter(None, [
                f"unresolved: {', '.join(sorted(mrep.unresolved))}" if mrep.unresolved else "",
                f"corrupted by your path values: {'; '.join(mrep.corrupted[:3])}"
                if mrep.corrupted else "",
            ]))))
        if mrep.undeliverable_files:
            emit(f"      note: {mrep.undeliverable_files} files reference the author's "
                 "private tooling; those instructions cannot be followed\n")
        ki = type(ki)(name=ki.name, root=live)
    else:
        step(f"[3/{total}] materialise KI", install.Step(
            "materialise", False, "not run because runtime preparation failed", skipped=True))
    # A lock carries its own pinned toolchain (compilers, 7-Zip, micromamba) and
    # verified products; the manifest's prose system_deps describe how a user
    # would build without one. CRHM's lock-route install stopped here on
    # 2026-11-28 asking for "c++ compiler, boost" the lock already provides.
    step(f"[4/{total}] system deps",
         install.Step("system-deps", True, "provided by the lock's pinned toolchain") if lock is not None
         else install.check_system_deps(man.system_deps))
    preflight_text = ""
    try:
        preflight_text = (Path(ki.root) / "preflight_check.py").read_text(encoding="utf-8", errors="replace")
    except OSError:
        pass
    step(f"[5/{total}] python deps", setup_flow.check_existing_python_dependencies(
            man, cfg, optional=ki_updates.preflight_optional_distributions(preflight_text))
        if readonly_python and python_step.ok else install.install_python_deps(
        lock.python_requirements if lock is not None and lock.python_requirements is not None
        else man.python_deps, cfg.python, env=network_env) if python_step.ok else
        install.Step("python-deps", False, "not run because Python preparation failed", skipped=True))
    prefix = cfg.roles["binaries"] / install_dir
    blocker = next((prior for prior in result.steps if not prior.ok), None)
    if early_acquire is not None:
        s, binary = early_acquire
    elif blocker:
        s, binary = install.Step(
            f"acquire[{strategy}]", False,
            f"not run because {blocker.name} failed: {blocker.detail}", skipped=True,
        ), None
    elif installation_mode == "existing":
        if existing_path:
            placement = _place_selected_existing_install(ki, man, cfg, str(existing_path))
            setup_jobs._write(root / ".geoforge" / "existing-placement.json", placement)
            placed = placement["state"] == "placed"
            detail = ("Selected existing distribution connected; no download or build was run.\n" +
                      "\n".join(placement["notes"]) if placed else placement["reason"])
            s = install.Step("acquire[existing]", placed, detail)
            binary = Path(placement["managed_binary"]) if placed and placement.get("managed_binary") else None
        else:
            s, binary = install.Step("acquire[existing]", False,
                "Choose an existing installation path or let the agent inspect the discovered candidates. "
                "Built-in setup will not download or build software in existing-installation mode."), None
    elif lock is not None:
        install.check_cancelled()
        try:
            s, binary = lock_install.acquire(lock, prefix, cfg.python, env=network_env, emit=emit,
                                             supplied=root / setup_flow.USER_FILES_DIR)
        except lock_install.ManualInputNeeded as need:
            return pause_for_user(need)
    else:
        install.check_cancelled()
        s, binary = install.acquire(man, prefix, cfg.python, env=network_env, ki=ki)
    result.binary = binary
    lock_product = None
    if lock is not None and s.ok and getattr(s, "evidence", None):
        lock_product = {"lock": lock.identity, "prefix": str(prefix), **(s.evidence.get("product") or {}),
                        "closure": list(lock.product.runtime_closure), "verify": lock.product.verify,
                        "supplied": list(s.evidence.get("supplied") or [])}
    install.check_cancelled()
    if result.ok:
        for note in install.place_where_the_ki_expects(ki, binary, cfg, prefix):
            emit(f"      {note}\n")
    step(f"[6/{total}] acquire", s)
    if getattr(man, "runtime_data", None):
        step("required runtime data", runtime_data.prepare(man, cfg, allow_acquire=installation_mode == "new", env=network_env)
             if result.ok else install.Step("runtime-data", False,
                 "not run because runtime preparation or acquisition failed", skipped=True))
    if man.depends_on:
        emit(f"      couples with: {', '.join(man.depends_on)}\n")
    install.check_cancelled()
    checked_runtime = software_verification.runtime_identity(cfg)
    if installation_only:
        verdict = runnable.check(ki, man, cfg, timeout=25, python=cfg.python,
            **({"exact_python": True} if readonly_python else {})) if result.ok else None
        step(f"[7/{total}] runnable", install.Step(
            "runnable", bool(verdict and verdict.usable),
            verdict.summary() if verdict else "not run because runtime preparation or acquisition failed",
            skipped=verdict is None,
        ))
    else:
        step("[7/8] data", install.check_data(man, cfg))
        step("manifest requirements", software_verification.requirements(
            man, cfg, dependency_check=dependency_check))
        if result.ok:
            step("runtime projection", _setup_projection_check(source_ki, ki, cfg, library_root=repo_root, manifest=man))
        blocker = next((prior for prior in result.steps if not prior.ok), None)
        if blocker:
            preflight = install.Step(
                "preflight", False,
                f"not run because {blocker.name} did not complete: {blocker.detail}",
                skipped=True,
            )
        else:
            preflight = install.run_preflight(ki, cfg.python, cfg)
        step("[8/8] preflight", preflight)
        if result.ok:
            step("runtime settings", _runtime_binding_check(cfg, checked_runtime, root=root))
        if result.ok:
            step("runtime projection", _setup_projection_check(source_ki, ki, cfg, library_root=repo_root, manifest=man))
    verdict = None
    if not installation_only and result.ok:
        # Stage 3: the host verdict is a step of its own, after the preflight.
        provisional = {"ok": True, "lock": lock.identity if lock is not None else None,
                       "lock_product": lock_product, "ki_content_digest": ki_verification.content_digest(ki.root),
                       "steps": [{"name": s.name, "ok": s.ok, "detail": s.detail,
                                  "evidence": getattr(s, "evidence", {}) or {}} for s in result.steps]}
        recorded = next((row for row in provisional["steps"] if row["name"] == "preflight"), {})
        verdict = install_verdict.evaluate(provisional, workspace=root, live_root=ki.root, lock=lock,
                                           text=install_verdict.preflight_text(recorded))
        step("host verdict", install.Step("host-verdict", not verdict.blocking,
                                          verdict.blocking_detail or verdict.summary()))
    install.check_cancelled()
    written = handoff.write(ki, result, man, cfg, root,
        preflight_command=setup_flow.runtime_command(Path(repo_root) / "models", ki.name, root,
                                                     action="preflight"))
    emit(f"  {'      agent handoff':<22} ok ({len(written)} files)\n\n")

    # The UI's status chips read this back: the verifier's verdict, per step,
    # persisted where the install happened.
    import json as _json
    checked_at = __import__("time").time()
    primary = next((s for s in result.steps if not s.ok and not s.skipped),
                   next((s for s in result.steps if not s.ok), None))
    install.check_cancelled()
    from . import setup_status
    current_status = setup_status.read(root)
    current_status.update({
        "model": ki.name, "ok": result.ok, "checked_at": checked_at, "interrupted": False,
        "verified_at": checked_at if result.ok and not installation_only else None,
        "verification_identity": verification_identity if result.ok and not installation_only else None,
        "runtime_identity": checked_runtime if result.ok and not installation_only else None,
        "ki_content_digest": (ki_verification.content_digest(ki.root)
                              if result.ok and not installation_only else None),
        "installation_only": installation_only,
        "lock": lock.identity if lock is not None else None,
        "lock_product": lock_product,
        "verdict": verdict.as_dict() if verdict is not None else None,
        "installation_ready": result.ok if installation_only else None,
        "software_version": (ki.meta or {}).get("version"),
        "primary_error": ({"name": primary.name, "detail": primary.detail[:4000]}
                          if primary else None),
        "steps": [{"name": s.name, "ok": s.ok, "skipped": s.skipped,
                   "detail": s.detail[:4000], "commands": s.commands[:20],
                   "evidence": getattr(s, "evidence", {})}
                  for s in result.steps],
    })
    software_history.record_status(root, ki.name, current_status,
        verification_context=verification_context,
        check_scope="installation_only" if installation_only else "full_software_verification")
    setup_jobs._write(root / "status.json", current_status)
    install.check_cancelled()
    install_locations.record(
        ki.name, root, cfg, ki_root=ki.root,
        verified=result.ok and not installation_only,
        **({"installation_mode": "existing", "existing_path": existing_path,
            "resolved_existing_path": cfg.python} if installation_mode == "existing" and readonly_python and python_step.ok else {}))
    install.check_cancelled()

    if result.ok and installation_only:
        emit(f"{ki.name} is installed and responds on this machine. "
             "Scientific KI verification was not run.  {root}\n")
    elif result.ok:
        emit(f"{ki.name} is verified on this machine.  {root}\n")
    else:
        emit(f"{ki.name} is not finished — {len(result.failures)} step(s) need attention.\n")
        emit("Ask the agent in this window to finish it — it has the KI's own "
             "diagnostics.\n")
    return current_status
