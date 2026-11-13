"""Resolve SWAT+ inputs and software without writing into the KI package."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import stat


KI_ROOT = Path(__file__).resolve().parent
BINARIES = Path("KISSPATH_BINARIES")
MODEL_HOME = Path("KISSPATH_KI_ROOT/SWAT_Plus")


def swatplus_binary(explicit=None):
    """Explicit selection, installed software, then historical server locations.

    An explicit missing path is returned unchanged so callers fail on that
    selection instead of silently running another executable. Discovery does
    not establish that revision 62 is compatible with the revision 59.3 cases.
    """
    chosen = explicit or os.environ.get("SWATPLUS_BIN")
    if chosen:
        return Path(shutil.which(str(chosen)) or str(chosen)).expanduser()
    installed = BINARIES / "swatplus"
    names = ("swatplus.exe", "swatplus") if os.name == "nt" else ("swatplus", "swatplus.exe")
    candidates = [installed / name for name in names]
    candidates.extend((MODEL_HOME / "bin" / "swatplus_rev59",
                       MODEL_HOME / "test_rev59" / "swatplus_rev59",
                       Path("KISSPATH_OUTPUTS/chaohe_2000_2010_025deg/swatplus_cn2_test/swatplus_rev59")))
    return next((p for p in candidates if p.is_file()), candidates[0])


def xixian_inputs():
    """The shipped Xixian reference inputs, or the original server inputs."""
    case = KI_ROOT / "test_cases" / "xixian_50225601" / "inputs"
    deck = case / "TxtInOut"
    obs = case / "obs" / "xixian_50225601.txt"
    if not (deck / "file.cio").is_file():
        deck = Path("KISSPATH_OUTPUTS/swatplus_xixian_multista/TxtInOut")
    if not obs.is_file():
        obs = Path("KISSPATH_DATA/china_water_level/淮河txt/息县.txt")
    return deck, obs


def require_external(path, *readonly_roots):
    """Keep writable state out of the KI and any explicitly supplied input deck."""
    resolved = Path(path).resolve()
    for root in (KI_ROOT, *readonly_roots):
        if resolved.is_relative_to(Path(root).resolve()):
            raise ValueError(f"write destination is inside read-only inputs: {path}")
    return resolved


def copy_writable_deck(source, destination, ignore=None):
    """Copy input bytes while keeping read-only source modes off the run copy."""
    require_external(destination, source)
    shutil.copytree(source, destination, ignore=ignore, copy_function=shutil.copyfile)
    # copytree preserves directory modes even when copyfile is used for files.
    for directory, _, _ in os.walk(destination):
        os.chmod(directory, os.stat(directory).st_mode | stat.S_IRWXU)
