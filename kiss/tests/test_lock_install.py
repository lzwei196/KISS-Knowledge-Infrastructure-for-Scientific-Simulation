"""The lock runner installs exactly the locked bytes or reports exactly why not."""
import hashlib
import io
import os
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

from kiss_cli import install, ki_lock, lock_install

PROBE_SCRIPT = ("@echo off\r\necho Demo 1.0\r\n" if os.name == "nt" else "#!/bin/sh\necho Demo 1.0\n")
PRODUCT_NAME = "demo.cmd" if os.name == "nt" else "demo.sh"


def make_zip(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return buffer.getvalue()


def make_tar(members: dict[str, bytes], *, link: str | None = None) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tf:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o755
            tf.addfile(info, io.BytesIO(data))
        if link:
            info = tarfile.TarInfo(link)
            info.type = tarfile.SYMTYPE
            info.linkname = "/etc/passwd"
            tf.addfile(info)
    return buffer.getvalue()


@pytest.fixture
def offline(monkeypatch, tmp_path):
    """Serve artifacts from local files instead of the network."""
    files: dict[str, bytes] = {}

    def download(url, destination, env, *, limit):
        if url not in files:
            raise lock_install.LockInstallError(f"offline fixture has no {url}")
        data = files[url]
        if len(data) > limit:
            raise lock_install.LockInstallError(f"download exceeded the locked size of {limit} bytes")
        Path(destination).write_bytes(data)

    monkeypatch.setattr(lock_install, "_download", download)
    return files


def artifact(name, url, data, **extra):
    return {"name": name, "kind": extra.pop("kind", "archive"), "url": url,
            "sha256": hashlib.sha256(data).hexdigest(), "size": len(data), **extra}


def lock_doc(**overrides):
    doc = {"kiss_lock_version": 1, "model": "Demo", "platform": ki_lock.host_platform() or "linux",
           "architecture": "x86_64", "status": "draft", "generated": "2026-11-17",
           "provenance": {"method": "fixture"}, "artifacts": [], "toolchain": [], "build": {"steps": []},
           "product": {"path": f"bin/{PRODUCT_NAME}", "version_probe": [], "expect_output": r"Demo 1\.0"}}
    doc.update(overrides)
    return doc


def build_lock(doc):
    lock, errors = ki_lock.validate(doc)
    assert lock is not None, errors
    return lock


def test_archive_artifact_is_fetched_verified_extracted_and_probed(offline, tmp_path):
    data = make_zip({f"bin/{PRODUCT_NAME}": PROBE_SCRIPT.encode(), "bin/libdemo.dll": b"MZdll"})
    offline["https://example.invalid/demo.zip"] = data
    product_bytes = PROBE_SCRIPT.encode()
    doc = lock_doc(status="proven", artifacts=[artifact("release", "https://example.invalid/demo.zip", data)])
    doc["product"].update(sha256=hashlib.sha256(product_bytes).hexdigest(), size=len(product_bytes),
                          runtime_closure=["bin/libdemo.dll"])
    lock = build_lock(doc)
    prefix = tmp_path / "prefix"
    lines = []
    step, binary = lock_install.acquire(lock, prefix, sys.executable, {}, emit=lines.append)
    assert step.ok, step.detail
    assert binary == prefix / "bin" / PRODUCT_NAME and binary.is_file()
    assert "extracted 2 files" in step.detail and "matches the lock" in step.detail
    assert any("extracted" in line for line in lines)
    # The cache now holds the verified archive and is reused without a download.
    cache = tmp_path / lock_install.CACHE_DIR
    assert any(p.name.endswith("demo.zip") for p in cache.iterdir())
    offline.clear()
    step2, _ = lock_install.acquire(lock, tmp_path / "prefix2", sys.executable, {})
    assert step2.ok, step2.detail


def test_artifact_bytes_that_differ_from_the_lock_are_refused(offline, tmp_path):
    data = make_zip({"bin/demo": b"x"})
    offline["https://example.invalid/demo.zip"] = data
    wrong = artifact("release", "https://example.invalid/demo.zip", data)
    wrong["sha256"] = "0" * 64
    lock = build_lock(lock_doc(artifacts=[wrong]))
    step, binary = lock_install.acquire(lock, tmp_path / "prefix", sys.executable, {})
    assert not step.ok and binary is None
    assert "do not match the lock" in step.detail
    assert not list((tmp_path / lock_install.CACHE_DIR).glob("*demo.zip"))


def test_oversized_download_is_cut_off(offline, tmp_path):
    data = make_zip({"bin/demo": b"x" * 100})
    offline["https://example.invalid/demo.zip"] = data
    short = artifact("release", "https://example.invalid/demo.zip", data)
    short["size"] = 10
    lock = build_lock(lock_doc(artifacts=[short]))
    step, _ = lock_install.acquire(lock, tmp_path / "prefix", sys.executable, {})
    assert not step.ok and "exceeded the locked size" in step.detail


def test_product_bytes_that_differ_from_a_proven_lock_are_refused(offline, tmp_path):
    data = make_zip({f"bin/{PRODUCT_NAME}": PROBE_SCRIPT.encode()})
    offline["https://example.invalid/demo.zip"] = data
    doc = lock_doc(status="proven", artifacts=[artifact("release", "https://example.invalid/demo.zip", data)])
    doc["product"].update(sha256="1" * 64, size=len(PROBE_SCRIPT))
    lock = build_lock(doc)
    step, binary = lock_install.acquire(lock, tmp_path / "prefix", sys.executable, {})
    assert not step.ok and binary is None and "product bytes differ" in step.detail


def test_archive_members_cannot_escape_or_link_outside(offline, tmp_path):
    escaping = make_zip({"../escape.txt": b"x"})
    offline["https://example.invalid/escape.zip"] = escaping
    lock = build_lock(lock_doc(artifacts=[artifact("release", "https://example.invalid/escape.zip", escaping)]))
    step, _ = lock_install.acquire(lock, tmp_path / "prefix", sys.executable, {})
    assert not step.ok and "escapes the prefix" in step.detail
    assert not (tmp_path / "escape.txt").exists()
    linked = make_tar({"bin/demo": b"x"}, link="bin/evil")
    offline["https://example.invalid/link.tgz"] = linked
    lock = build_lock(lock_doc(artifacts=[artifact("release", "https://example.invalid/link.tgz", linked)]))
    step, _ = lock_install.acquire(lock, tmp_path / "prefix2", sys.executable, {})
    assert not step.ok and "contains a link" in step.detail


def test_build_steps_run_without_a_shell_with_toolchain_on_path(offline, tmp_path):
    tool = make_zip({"bin/marker.txt": b"tool"})
    source = make_tar({"src/README": b"source"})
    offline["https://example.invalid/tool.zip"] = tool
    offline["https://example.invalid/src.tgz"] = source
    script = ("import os, pathlib, sys\n"
              "pathlib.Path('bin').mkdir(exist_ok=True)\n"
              f"pathlib.Path('bin/{PRODUCT_NAME}').write_text({PROBE_SCRIPT!r})\n"
              "pathlib.Path('env.txt').write_text(os.environ['PATH'].split(os.pathsep)[0] + '|' + os.environ.get('CC', ''))\n")
    doc = lock_doc(
        toolchain=[artifact("gcc", "https://example.invalid/tool.zip", tool)],
        artifacts=[artifact("source", "https://example.invalid/src.tgz", source)],
        build={"steps": [{"command": [sys.executable, "-c", script], "env": {"CC": "gcc"}}]})
    lock = build_lock(doc)
    prefix = tmp_path / "prefix"
    step, binary = lock_install.acquire(lock, prefix, sys.executable, {"PATH": os.environ.get("PATH", "")})
    assert step.ok, step.detail
    assert binary.is_file() and (prefix / "src" / "README").read_text() == "source"
    first_path, cc = (prefix / "env.txt").read_text().split("|")
    assert Path(first_path) == prefix / lock_install.TOOLCHAIN_DIR / "gcc" / "bin" and cc == "gcc"
    assert "build step 1" in step.detail


def test_failing_build_step_reports_its_tail(offline, tmp_path):
    source = make_tar({"src/README": b"source"})
    offline["https://example.invalid/src.tgz"] = source
    doc = lock_doc(artifacts=[artifact("source", "https://example.invalid/src.tgz", source)],
                   build={"steps": [{"command": [sys.executable, "-c", "import sys; print('boom'); sys.exit(3)"]}]})
    step, binary = lock_install.acquire(build_lock(doc), tmp_path / "prefix", sys.executable, {})
    assert not step.ok and binary is None and "exited 3" in step.detail and "boom" in step.detail


def test_version_probe_must_match_and_missing_closure_is_named(offline, tmp_path):
    data = make_zip({f"bin/{PRODUCT_NAME}": PROBE_SCRIPT.encode()})
    offline["https://example.invalid/demo.zip"] = data
    doc = lock_doc(artifacts=[artifact("release", "https://example.invalid/demo.zip", data)])
    doc["product"]["expect_output"] = r"Other 9\.9"
    step, _ = lock_install.acquire(build_lock(doc), tmp_path / "p1", sys.executable, {})
    assert not step.ok and "did not match" in step.detail
    doc["product"]["expect_output"] = r"Demo 1\.0"
    doc["product"]["runtime_closure"] = ["bin/missing.dll"]
    step, _ = lock_install.acquire(build_lock(doc), tmp_path / "p2", sys.executable, {})
    assert not step.ok and "runtime closure missing: bin/missing.dll" in step.detail


def test_file_artifact_is_placed_at_its_member_and_prove_reports_observed_bytes(offline, tmp_path):
    data = PROBE_SCRIPT.encode()
    offline["https://example.invalid/demo-1.0.cmd"] = data
    doc = lock_doc(artifacts=[artifact("release", "https://example.invalid/demo-1.0.cmd", data,
                                       kind="file", member=f"bin/{PRODUCT_NAME}")])
    lock = build_lock(doc)
    report = lock_install.prove(lock, tmp_path / "prefix", sys.executable, {})
    assert report["ok"], report
    assert report["observed"]["sha256"] == hashlib.sha256(data).hexdigest()
    assert report["observed"]["size"] == len(data)
    assert "Demo 1.0" in report["observed"]["probe_output"]
    with pytest.raises(lock_install.LockInstallError, match="empty prefix"):
        lock_install.prove(lock, tmp_path / "prefix", sys.executable, {})


def test_stop_during_a_lock_install_is_an_interruption_not_a_failure(offline, tmp_path, monkeypatch):
    data = make_zip({"bin/demo": b"x"})
    offline["https://example.invalid/demo.zip"] = data
    lock = build_lock(lock_doc(artifacts=[artifact("release", "https://example.invalid/demo.zip", data)]))

    def stopped():
        raise install.InstallStopped("Stopped by the user")

    monkeypatch.setattr(install, "check_cancelled", stopped)
    with pytest.raises(install.InstallStopped):
        lock_install.acquire(lock, tmp_path / "prefix", sys.executable, {})


def test_zip_directory_entries_without_trailing_slash_are_not_files(offline, tmp_path):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        info = zipfile.ZipInfo("bin")                 # a directory entry, no slash
        info.external_attr = (0o040755 << 16) | 0x10
        zf.writestr(info, b"")
        zf.writestr(f"bin/{PRODUCT_NAME}", PROBE_SCRIPT.encode())
    data = buffer.getvalue()
    offline["https://example.invalid/dirs.zip"] = data
    lock = build_lock(lock_doc(artifacts=[artifact("release", "https://example.invalid/dirs.zip", data)]))
    step, binary = lock_install.acquire(lock, tmp_path / "prefix", sys.executable, {})
    assert step.ok, step.detail
    assert binary.is_file() and (tmp_path / "prefix" / "bin").is_dir()


def test_archive_into_and_place_copy_inside_the_prefix(offline, tmp_path):
    data = make_zip({"repo-abc/executables/model/w2.exe": PROBE_SCRIPT.encode(), "repo-abc/README": b"r"})
    offline["https://example.invalid/repo.zip"] = data
    art = artifact("source", "https://example.invalid/repo.zip", data, strip_components=1, into="source/repo",
                   place=[{"from": "source/repo/executables/model/w2.exe", "to": f"bin/{PRODUCT_NAME}"}])
    doc = lock_doc(artifacts=[art])
    lock = build_lock(doc)
    prefix = tmp_path / "prefix"
    step, binary = lock_install.acquire(lock, prefix, sys.executable, {})
    assert step.ok, step.detail
    assert (prefix / "source" / "repo" / "README").read_text() == "r"
    assert binary == prefix / "bin" / PRODUCT_NAME and binary.read_bytes() == PROBE_SCRIPT.encode()
    assert "placed source/repo/executables/model/w2.exe -> bin/" in step.detail


def test_place_source_missing_or_escaping_is_refused(offline, tmp_path):
    data = make_zip({"README": b"r"})
    offline["https://example.invalid/repo.zip"] = data
    art = artifact("source", "https://example.invalid/repo.zip", data,
                   place=[{"from": "missing.exe", "to": f"bin/{PRODUCT_NAME}"}])
    step, _ = lock_install.acquire(build_lock(lock_doc(artifacts=[art])), tmp_path / "p1", sys.executable, {})
    assert not step.ok and "place source missing" in step.detail
    bad = dict(art)
    bad["place"] = [{"from": "README", "to": "../escape"}]
    lock, errors = ki_lock.validate(lock_doc(artifacts=[bad]))
    assert lock is None and any("place[0]" in e for e in errors)


def test_build_tokens_expand_to_prefix_and_python_only(offline, tmp_path):
    source = make_tar({"src/README": b"source"})
    offline["https://example.invalid/src.tgz"] = source
    script = ("import pathlib, sys\n"
              "pathlib.Path(sys.argv[1]).mkdir(exist_ok=True)\n"
              f"pathlib.Path(sys.argv[1], '{PRODUCT_NAME}').write_text({PROBE_SCRIPT!r})\n"
              "pathlib.Path(sys.argv[1], 'env.txt').write_text(sys.argv[2] + '|' + sys.executable)\n")
    doc = lock_doc(artifacts=[artifact("source", "https://example.invalid/src.tgz", source)],
                   build={"steps": [{"command": ["$PYTHON", "-c", script, "$PREFIX/bin", "$HOME-untouched"],
                                     "env": {"LOCK_PREFIX": "$PREFIX", "LOCK_POSIX": "$PREFIX_POSIX=."}}]})
    prefix = tmp_path / "prefix"
    step, binary = lock_install.acquire(build_lock(doc), prefix, sys.executable, {})
    assert step.ok, step.detail
    literal, interpreter = (prefix / "bin" / "env.txt").read_text().split("|")
    assert literal == "$HOME-untouched" and Path(interpreter) == Path(sys.executable)
    assert lock_install._substitute("$PREFIX_POSIX=.", prefix, sys.executable) == prefix.as_posix() + "=."
    assert "$PREFIX" not in lock_install._substitute("x $PREFIX_POSIX y $PREFIX", prefix, sys.executable)


def test_lfs_pointers_and_non_pe_executables_are_never_products(offline, tmp_path):
    pointer = b"version https://git-lfs.github.com/spec/v1\noid sha256:" + b"a" * 64 + b"\nsize 7351808\n"
    data = make_zip({"bin/model.exe": pointer, "bin/helper.dll": b"not a dll"})
    offline["https://example.invalid/lfs.zip"] = data
    doc = lock_doc(artifacts=[artifact("release", "https://example.invalid/lfs.zip", data)])
    doc["product"] = {"path": "bin/model.exe", "version_probe": None}
    step, binary = lock_install.acquire(build_lock(doc), tmp_path / "p1", sys.executable, {})
    assert not step.ok and binary is None and "Git LFS pointer" in step.detail
    exe = make_zip({"bin/model.exe": b"MZ" + b"\0" * 100, "bin/helper.dll": b"not a dll"})
    offline["https://example.invalid/pe.zip"] = exe
    doc = lock_doc(artifacts=[artifact("release", "https://example.invalid/pe.zip", exe)])
    doc["product"] = {"path": "bin/model.exe", "version_probe": None, "runtime_closure": ["bin/helper.dll"]}
    step, binary = lock_install.acquire(build_lock(doc), tmp_path / "p2", sys.executable, {})
    assert not step.ok and "runtime closure bin/helper.dll is not a Windows PE file" in step.detail
    good = make_zip({"bin/model.exe": b"MZ" + b"\0" * 100, "bin/helper.dll": b"MZ" + b"\0" * 10})
    offline["https://example.invalid/good.zip"] = good
    doc = lock_doc(artifacts=[artifact("release", "https://example.invalid/good.zip", good)])
    doc["product"] = {"path": "bin/model.exe", "version_probe": None, "runtime_closure": ["bin/helper.dll"]}
    step, binary = lock_install.acquire(build_lock(doc), tmp_path / "p3", sys.executable, {})
    assert step.ok, step.detail


def test_wheel_is_handed_to_pip_under_its_original_filename(offline, tmp_path, monkeypatch):
    data = b"PK\x05\x06" + b"\0" * 18          # an empty zip is enough for the staging path
    offline["https://files.example.invalid/ab/cd/demo_tool-1.2.3-py3-none-win_amd64.whl"] = data
    seen = []

    def fake_run(cmd, cwd=None, timeout=1800, env=None, **kwargs):
        seen.append(list(cmd))
        return 0, ""

    monkeypatch.setattr(install, "_run", fake_run)
    doc = lock_doc(toolchain=[artifact("tool", "https://files.example.invalid/ab/cd/demo_tool-1.2.3-py3-none-win_amd64.whl",
                                       data, kind="wheel")],
                   artifacts=[artifact("release", "https://example.invalid/demo.zip",
                                       make_zip({f"bin/{PRODUCT_NAME}": PROBE_SCRIPT.encode()}))])
    offline["https://example.invalid/demo.zip"] = make_zip({f"bin/{PRODUCT_NAME}": PROBE_SCRIPT.encode()})
    doc["product"]["version_probe"] = None
    step, binary = lock_install.acquire(build_lock(doc), tmp_path / "prefix", sys.executable, {})
    assert step.ok, step.detail
    pip = [c for c in seen if "pip" in c][0]
    assert pip[:6] == [sys.executable, "-m", "pip", "install", "--quiet", "--no-deps"]
    assert Path(pip[-1]).name == "demo_tool-1.2.3-py3-none-win_amd64.whl"
    assert "installed wheel demo_tool-1.2.3-py3-none-win_amd64.whl" in step.detail


def test_toolchain_unpacked_by_a_build_step_is_on_path_for_the_next_step(offline, tmp_path):
    """A kept 7z-style toolchain archive is unpacked by step 1 and used by step 2."""
    kept = b"not really an archive"
    offline["https://example.invalid/tool.bin"] = kept
    source = make_tar({"src/README": b"source"})
    offline["https://example.invalid/src.tgz"] = source
    unpack = ("import pathlib, sys\n"
              "root = pathlib.Path(sys.argv[1]) / 'mingw64' / 'bin'\n"
              "root.mkdir(parents=True)\n"
              "(root / 'gfortran.exe').write_bytes(b'MZ')\n")
    check = ("import os, pathlib, sys\n"
             "first = os.environ['PATH'].split(os.pathsep)[0]\n"
             "pathlib.Path('bin').mkdir(exist_ok=True)\n"
             f"pathlib.Path('bin/{PRODUCT_NAME}').write_text({PROBE_SCRIPT!r})\n"
             "pathlib.Path('first.txt').write_text(first)\n")
    doc = lock_doc(
        toolchain=[artifact("winlibs", "https://example.invalid/tool.bin", kept, extract=False, member="tool.bin")],
        artifacts=[artifact("source", "https://example.invalid/src.tgz", source)],
        build={"steps": [{"command": [sys.executable, "-c", unpack, "$PREFIX/.toolchain/winlibs"]},
                         {"command": [sys.executable, "-c", check]}]})
    prefix = tmp_path / "prefix"
    step, binary = lock_install.acquire(build_lock(doc), prefix, sys.executable, {"PATH": os.environ.get("PATH", "")})
    assert step.ok, step.detail
    assert Path((prefix / "first.txt").read_text()) == prefix / lock_install.TOOLCHAIN_DIR / "winlibs" / "mingw64" / "bin"


def test_probe_verified_build_lock_accepts_different_bytes_but_not_a_failed_probe(offline, tmp_path):
    source = make_tar({"src/README": b"source"})
    offline["https://example.invalid/src.tgz"] = source
    build = ("import pathlib, sys\n"
             "pathlib.Path('bin').mkdir(exist_ok=True)\n"
             f"pathlib.Path('bin/{PRODUCT_NAME}').write_text({PROBE_SCRIPT!r} + ' ' * len(sys.argv[1]))\n")
    doc = lock_doc(status="proven", artifacts=[artifact("source", "https://example.invalid/src.tgz", source)],
                   build={"steps": [{"command": [sys.executable, "-c", build, "$PREFIX"]}],
                          "reproducible": False, "reason": "fixture embeds the prefix length"})
    doc["product"].update(verify="probe", version_probe=[], expect_output=r"Demo 1\.0")
    lock = build_lock(doc)
    assert lock.proven and not lock.byte_pinned
    step1, binary1 = lock_install.acquire(lock, tmp_path / "a", sys.executable, {})
    step2, binary2 = lock_install.acquire(lock, tmp_path / "longer-prefix-name", sys.executable, {})
    assert step1.ok and step2.ok, (step1.detail, step2.detail)
    assert binary1.read_bytes() != binary2.read_bytes()
    assert "not byte-reproducible" in step1.detail
    doc["product"]["expect_output"] = r"Other 9\.9"
    step3, _ = lock_install.acquire(build_lock(doc), tmp_path / "c", sys.executable, {})
    assert not step3.ok and "did not match" in step3.detail
