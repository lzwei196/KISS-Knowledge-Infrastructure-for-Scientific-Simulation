"""Tests for ki_tools_common.windowed_engine: a watched engine that never exits on its own."""

import os
import sys
import textwrap
import time
from pathlib import Path

import pytest

from ki_tools_common.windowed_engine import ensure_output_dirs, run_windowed_engine

# A stand-in for a GUI-subsystem engine: it writes what it is told to and then waits forever,
# exactly like a QuickWin build whose status window stays open after "Normal termination".
FAKE = textwrap.dedent(
    """
    import sys, time
    for spec in sys.argv[1:]:
        name, _, text = spec.partition("=")
        with open(name, "a") as handle:
            handle.write(text + chr(10))
    time.sleep(600)
    """
)


def _engine(tmp_path, *writes):
    script = tmp_path / "fake_engine.py"
    script.write_text(FAKE)
    return [sys.executable, "-I", str(script), *writes]


def test_completion_marker_ends_the_waiting_engine(tmp_path):
    cmd = _engine(tmp_path, "snp.opt=header", "snp.opt=Normal termination at 17:42:43 on 11/29/26")
    started = time.monotonic()
    result = run_windowed_engine(cmd, tmp_path, done_markers=[("snp.opt", "Normal termination")],
                                 error_files=["w2.err"], timeout=60, poll=0.2, grace=0.5)
    assert result["status"] == "completed"
    assert "Normal termination" in result["detail"]
    assert time.monotonic() - started < 30


def test_stop_reason_file_is_an_error(tmp_path):
    cmd = _engine(tmp_path, "w2.err=Could not open bth1.csv")
    result = run_windowed_engine(cmd, tmp_path, done_markers=[("snp.opt", "Normal termination")],
                                 error_files=["w2.err"], timeout=60, poll=0.2, grace=0.5)
    assert result["status"] == "error"
    assert "bth1.csv" in result["detail"]


def test_timeout_without_any_signal(tmp_path):
    cmd = _engine(tmp_path)
    result = run_windowed_engine(cmd, tmp_path, done_markers=[("snp.opt", "Normal termination")],
                                 timeout=1.0, poll=0.2, grace=0.1)
    assert result["status"] == "timeout"
    assert result["elapsed"] < 30


def test_engine_that_exits_by_itself_reports_its_code(tmp_path):
    cmd = [sys.executable, "-I", "-c", "import sys; sys.exit(3)"]
    result = run_windowed_engine(cmd, tmp_path, done_markers=[("snp.opt", "Normal termination")], timeout=30, poll=0.1)
    assert result["status"] == "exited"
    assert result["returncode"] == 3


def test_engine_that_exits_after_writing_the_marker_is_completed(tmp_path):
    cmd = [sys.executable, "-I", "-c", "open('snp.opt', 'w').write('Normal termination at noon')"]
    result = run_windowed_engine(cmd, tmp_path, done_markers=[("snp.opt", "Normal termination")], timeout=30, poll=0.1)
    assert result["status"] == "completed"
    assert result["returncode"] == 0


def test_ensure_output_dirs_creates_first_level_folders_only(tmp_path):
    bs = chr(92)
    (tmp_path / "w2_habitat.npt").write_text(
        "9,'." + bs + "DeGrayFish_habitat" + bs + "habitat.csv',ON" + chr(10)
        + "3,'." + bs + "DeGrayFish_habitat" + bs + "volwgtavg.csv'" + chr(10))
    (tmp_path / "w2_diagenesis.npt").write_text('"Sediment diagenesis ouput folder",.' + bs + "DeGraydiag,,," + chr(10))
    (tmp_path / "w2_multiple_WB.npt").write_text("BR,1,.." + bs + "WB1,," + chr(10))
    created = ensure_output_dirs(tmp_path, [tmp_path / "w2_habitat.npt", tmp_path / "w2_diagenesis.npt",
                                            tmp_path / "w2_multiple_WB.npt", tmp_path / "missing.npt"])
    assert created == ["DeGrayFish_habitat"]
    assert (tmp_path / "DeGrayFish_habitat").is_dir()
    assert not (tmp_path / "WB1").exists() and not (tmp_path.parent / "WB1").exists()
    assert ensure_output_dirs(tmp_path, [tmp_path / "w2_habitat.npt"]) == []
