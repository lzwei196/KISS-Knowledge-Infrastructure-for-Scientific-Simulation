"""Native extraction at deep Windows paths, without transport or KDT substitutes."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import stat
import zipfile

import pytest

from kiss_cli import ki_guard, ki_tree, ki_updates


def deep_path(root, label, minimum=205):
    path = root / label
    while len(str(path)) < minimum:
        path /= "state_segment_with_spaces"
    return path


def archive(path, entries):
    ki_guard._io(path.parent).mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(ki_guard._io(path), "w") as bundle:
        for name, body, mode in entries:
            item = zipfile.ZipInfo("official-commit/" + name)
            item.create_system = 3
            item.external_attr = mode << 16
            bundle.writestr(item, body)
    return path


@pytest.fixture
def manager(tmp_path, monkeypatch):
    monkeypatch.setenv("GEOFORGE_KI_UPDATE_HOME", str(tmp_path / "control"))
    base = tmp_path / "base"
    base.mkdir()
    return ki_updates.UpdateManager(base, lambda _root: pytest.fail("Extraction cannot activate a library"))


@pytest.mark.parametrize("deep_archive", [False, True])
def test_extract_deep_case_bytes_and_executable_without_rewriting_paths(tmp_path, manager, deep_archive):
    destination = deep_path(tmp_path, "KI 升级")
    relative = ("models/TopoFlow/test_cases/treynor_june_20_67/inputs/Treynor_Iowa_30m/"
                "__No_Infil_June_20_67_Rain/June_20_67_channels_kinematic_wave.cfg")
    payload = b"reference case\r\nKISSPATH_OUTPUTS remains portable\x00\xff"
    source = ((deep_path(tmp_path, "download", 275) / "complete.zip")
              if deep_archive else tmp_path / "complete.zip")
    archive(source, [(relative, payload, stat.S_IFREG | 0o755),
                     ("ki_tools_common/ki_tools_common/__init__.py", b"# original\n", stat.S_IFREG | 0o644),
                     ("kiss/manifests/TopoFlow.yaml", b"model: TopoFlow\n", stat.S_IFREG | 0o644)])
    assert len(str(destination / relative)) > 300
    manager._extract(source, destination)
    assert ki_guard._io(destination / relative).read_bytes() == payload
    assert ki_guard._io(destination / "kiss/manifests/TopoFlow.yaml").read_bytes() == b"model: TopoFlow\n"
    inventory = ki_tree.scan(destination / "models/TopoFlow")
    assert inventory.root == (destination / "models/TopoFlow").absolute()
    assert all(not entry.relative.startswith("\\\\?\\") for entry in inventory.entries)
    files = ki_updates._file_digests(destination)
    assert files[relative] == hashlib.sha256(payload).hexdigest()
    shallow = tmp_path / "short"
    manager._extract(source, shallow)
    assert files == ki_updates._file_digests(shallow)
    initial_hash = ki_updates._snapshot_content_hash(destination)
    assert initial_hash == ki_updates._snapshot_content_hash(shallow)
    ki_guard._io(destination / relative).write_bytes(payload + b"changed")
    assert ki_updates._snapshot_content_hash(destination) != initial_hash
    if os.name != "nt":
        assert ki_guard._io(destination / relative).stat().st_mode & stat.S_IXUSR


def test_extract_deep_contained_directory_alias_stays_relative(tmp_path, manager):
    probe = tmp_path / "link-probe"
    target = tmp_path / "link-target"
    target.mkdir()
    try:
        probe.symlink_to(target.name, target_is_directory=True)
    except OSError as error:
        if os.name == "nt" and getattr(error, "winerror", None) == 1314:
            pytest.skip("Windows symlink creation privilege is unavailable")
        raise
    probe.unlink()
    destination = deep_path(tmp_path, "alias-state", 265)
    source = archive(tmp_path / "links.zip", [
        ("models/Demo/tools/stage/run.py", b"VALUE = 1\n", stat.S_IFREG | 0o644),
        ("models/Demo/tools/current", "stage", stat.S_IFLNK | 0o777),
    ])
    manager._extract(source, destination)
    link = destination / "models/Demo/tools/current"
    assert ki_guard._io(link).is_symlink()
    assert not Path(os.readlink(ki_guard._io(link))).is_absolute()
    assert ki_guard._io(link / "run.py").read_bytes() == b"VALUE = 1\n"
    inventory = ki_tree.scan(destination / "models/Demo")
    assert inventory.root == (destination / "models/Demo").absolute()
    alias = next(entry for entry in inventory.entries if entry.kind == "link")
    assert (alias.relative, alias.target) == ("tools/current", "tools/stage")
    assert ki_updates._file_digests(destination)["models/Demo/tools/current"] == "link:stage"


@pytest.mark.parametrize("target", ["/Users/author/private-tool", "../../../../outside.py"])
def test_deep_extraction_still_rejects_uncontained_alias(tmp_path, manager, target):
    destination = deep_path(tmp_path, "rejected-state", 265)
    source = archive(tmp_path / "unsafe.zip", [
        ("models/Demo/tools/run.py", b"VALUE = 1\n", stat.S_IFREG | 0o644),
        ("models/Demo/tools/unsafe", target, stat.S_IFLNK | 0o777),
    ])
    with pytest.raises(RuntimeError, match="absolute symbolic link|escapes the snapshot"):
        manager._extract(source, destination)
    assert not ki_guard._io(destination / "models/Demo/tools/unsafe").exists()


def test_deep_extraction_still_rejects_member_traversal(tmp_path, manager):
    destination = deep_path(tmp_path, "rejected-state", 265)
    source = archive(tmp_path / "traversal.zip", [
        ("models/../outside.txt", b"not allowed", stat.S_IFREG | 0o644),
    ])
    with pytest.raises(RuntimeError, match="unsafe path"):
        manager._extract(source, destination)
    assert not ki_guard._io(destination / "outside.txt").exists()
