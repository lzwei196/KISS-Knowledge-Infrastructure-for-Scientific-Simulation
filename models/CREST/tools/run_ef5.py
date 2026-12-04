#!/usr/bin/env python3
"""
run_ef5.py — Execute the EF5/CREST model with preflight checks.

Wraps the EF5 binary with input validation, environment setup,
execution monitoring, and output verification.

Pipeline stage: s6 (Execution)
Pattern: validate → process → validate

Input:
  - Path to EF5 binary
  - Path to control.txt configuration file
  - (Optional) OpenMP thread count

Output:
  - Model output files in the configured OUTPUT directory
  - Execution log with timing and status
  - Return code and diagnostic messages

Preflight checks:
  - Binary exists and is executable
  - Control file exists and has required sections
  - All referenced grid files exist
  - All referenced forcing directories exist and contain files
  - Output directory exists or can be created
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path


# ── Constants ──────────────────────────────────────────────────────────────

REQUIRED_SECTIONS = {"basic", "execute"}
REQUIRED_BASIC_KEYS = {"dem", "ddm", "fam"}
REQUIRED_TASK_KEYS = {"style", "model", "basin", "precip", "pet",
                      "param_set", "timestep", "time_begin", "time_end", "output"}


# ── Config Parser ──────────────────────────────────────────────────────────

def parse_control_file(control_path):
    """Parse EF5 control file into sections."""
    sections = {}
    current_section = None
    current_name = None

    with open(control_path, "r") as f:
        for line in f:
            line = line.strip()

            # Remove comments
            line = re.sub(r"#.*$", "", line)
            line = re.sub(r"//.*$", "", line)
            # Simple /* */ removal (single line only)
            line = re.sub(r"/\*.*?\*/", "", line)

            if not line:
                continue

            # Section header
            match = re.match(r"\[(\w+)(?:\s+(\w+))?\]", line)
            if match:
                current_section = match.group(1).lower()
                current_name = match.group(2) or ""
                key = f"{current_section}:{current_name}".rstrip(":")
                sections[key] = {}
                continue

            # Key=Value pairs (may have multiple on one line)
            if current_section:
                key = f"{current_section}:{current_name}".rstrip(":")
                pairs = re.findall(r"(\w+)\s*=\s*(\S+)", line)
                for k, v in pairs:
                    sections[key][k.lower()] = v

    return sections


# ── Validation ─────────────────────────────────────────────────────────────

def validate_binary(binary_path):
    """Validate EF5 binary exists and is executable."""
    errors = []
    if not os.path.isfile(binary_path):
        errors.append(f"EF5 binary not found: {binary_path}")
    elif not os.access(binary_path, os.X_OK):
        errors.append(f"EF5 binary is not executable: {binary_path}")
    return errors


def validate_control_file(control_path):
    """Validate control file structure and referenced files."""
    errors = []
    warnings = []

    if not os.path.isfile(control_path):
        errors.append(f"Control file not found: {control_path}")
        return errors, warnings

    sections = parse_control_file(control_path)
    section_types = set()
    for key in sections:
        section_types.add(key.split(":")[0])

    # Check required sections
    for req in REQUIRED_SECTIONS:
        if req not in section_types:
            errors.append(f"Missing required section: [{req}]")

    # Check Basic section files
    for key, vals in sections.items():
        if key.startswith("basic"):
            for grid_key in REQUIRED_BASIC_KEYS:
                if grid_key in vals:
                    path = vals[grid_key]
                    if not os.path.isfile(path):
                        errors.append(f"Grid file not found: {grid_key}={path}")
                else:
                    errors.append(f"Missing required key '{grid_key}' in [Basic]")

    # Check forcing directories
    for key, vals in sections.items():
        if "forcing" in key:
            loc = vals.get("loc", "")
            if loc and not os.path.isdir(loc):
                errors.append(f"Forcing directory not found: LOC={loc}")
            elif loc:
                # Check for at least one file
                files = os.listdir(loc)
                if not files:
                    warnings.append(f"Forcing directory is empty: {loc}")

    # Check task output directory
    for key, vals in sections.items():
        if key.startswith("task"):
            output = vals.get("output", "")
            if output and not os.path.isdir(output):
                try:
                    os.makedirs(output, exist_ok=True)
                    warnings.append(f"Created output directory: {output}")
                except OSError as e:
                    errors.append(f"Cannot create output directory: {output} ({e})")

            # Check parameter grid files
            for pk, pv in vals.items():
                if pk.endswith("_grid"):
                    if not os.path.isfile(pv):
                        errors.append(f"Parameter grid not found: {pk}={pv}")

    # Check param set sections for grid references
    for key, vals in sections.items():
        if "paramset" in key:
            for pk, pv in vals.items():
                if pk.endswith("_grid") and not os.path.isfile(pv):
                    errors.append(f"Parameter grid not found: {pk}={pv}")

    return errors, warnings


def validate_outputs(control_path):
    """Validate model outputs after execution."""
    errors = []
    sections = parse_control_file(control_path)

    for key, vals in sections.items():
        if key.startswith("task"):
            output_dir = vals.get("output", "")
            if output_dir and os.path.isdir(output_dir):
                files = os.listdir(output_dir)
                if not files:
                    errors.append(f"No output files in {output_dir}")
                else:
                    # Check for time series files
                    ts_files = [f for f in files if f.endswith(".csv") or f.endswith(".txt")]
                    grid_files = [f for f in files if f.endswith(".tif") or f.endswith(".asc")]
                    if not ts_files and not grid_files:
                        errors.append(f"No recognizable output in {output_dir}")

    return errors


# ── Execution ──────────────────────────────────────────────────────────────

def windows_done_markers(control_path, cwd):
    """results.json of the task(s) the engine runs, resolved against the engine cwd: the task
    named by TASK= in [Execute] (the last one when several are listed; it is written last), or
    every [Task] when [Execute] names none.

    The official EF5 1.2.3 win64 build (the one the CREST Windows lock installs) writes
    results.json into a task's OUTPUT dir as its last act and then never returns from main, so a
    plain subprocess.run waits forever. On Windows run_ef5 waits for these files instead of for
    the exit, the way the portable minibasin reference case does. Linux builds exit by themselves."""
    sections = parse_control_file(control_path)
    tasks = {k.split(":", 1)[1].lower(): v for k, v in sections.items() if k.startswith("task:")}
    named = sections.get("execute", {}).get("task", "").strip().lower()
    order = [named] if named in tasks else list(tasks)
    markers = []
    for n in order:
        od = tasks[n].get("output", "")
        if od:
            if not os.path.isabs(od):
                od = os.path.join(cwd, od)
            markers.append(os.path.abspath(os.path.join(od, "results.json")))
    return markers


def _file_state(path):
    """(mtime_ns, size) of path, or None when it does not exist."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


EF5_WINDOW_CLASS = "EF5Class"


def ef5_window_log(pid):
    """Text of the log pane of the EF5 window owned by process `pid`, LF line ends, or None when
    the process has no such window (not Windows, no window yet, or the text cannot be read).

    The official EF5 1.2.3 win64 build is a GUI-subsystem program: the log the Linux build prints
    to stdout ("INFO: Executing task ...", "ERROR: ...", final "Done!") goes to a RichEdit control
    of a window titled "Ensemble Framework For Flash Flood Forecasting"; stdout stays empty, the
    per-step clock is shown in a separate status control, and the window stays open after "Done!"
    until a person closes it."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        import ctypes.wintypes as wt
        user32 = ctypes.windll.user32
        cb_t = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
        user32.EnumWindows.argtypes = [cb_t, wt.LPARAM]
        user32.EnumChildWindows.argtypes = [wt.HWND, cb_t, wt.LPARAM]
        user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
        user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
        user32.SendMessageTimeoutW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM, wt.UINT, wt.UINT,
                                               ctypes.POINTER(wt.DWORD)]
        user32.SendMessageTimeoutW.restype = wt.LPARAM

        def class_of(h):
            buf = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(h, buf, 64)
            return buf.value

        tops, kids = [], []

        def on_top(h, _):
            p = wt.DWORD(0)
            user32.GetWindowThreadProcessId(h, ctypes.byref(p))
            if p.value == pid and class_of(h) == EF5_WINDOW_CLASS:
                tops.append(h)
            return True

        def on_kid(h, _):
            kids.append(h)
            return True

        user32.EnumWindows(cb_t(on_top), 0)
        if not tops:
            return None
        for h in tops:
            user32.EnumChildWindows(h, cb_t(on_kid), 0)
        WM_GETTEXT, WM_GETTEXTLENGTH, SMTO_ABORTIFHUNG = 0x000D, 0x000E, 0x0002
        texts = []
        for h in kids:
            n = wt.DWORD(0)
            if not user32.SendMessageTimeoutW(h, WM_GETTEXTLENGTH, 0, 0, SMTO_ABORTIFHUNG, 2000, ctypes.byref(n)):
                continue
            buf = ctypes.create_unicode_buffer(n.value + 1)
            got = wt.DWORD(0)
            user32.SendMessageTimeoutW(h, WM_GETTEXT, n.value + 1, ctypes.cast(buf, ctypes.c_void_p).value,
                                       SMTO_ABORTIFHUNG, 2000, ctypes.byref(got))
            texts.append((class_of(h).lower().startswith("richedit"), len(buf.value), buf.value))
        if not texts:
            return ""
        # the log pane is the RichEdit control (the Static one shows "Current Timestep: ...")
        return max(texts)[2].replace("\r\n", "\n")
    except Exception:          # any ctypes/user32 failure: the caller falls back to the file markers
        return None


def run_ef5_windows(cmd, cwd, env, markers, timeout, grace=1.0, poll=0.2):
    """Windows run of the engine: start it and wait until it exits by itself, OR its window log
    ends with the final "Done!" line, OR every marker file is new or rewritten since the start;
    then give it `grace` seconds to flush and stop the process that still lingers. The window log
    (see ef5_window_log) stands in for the stdout the GUI build never writes.

    Returns a dict: returncode, stdout, stderr, elapsed, stopped (the process was killed),
    finished ("Done!" seen or every marker fresh), markers_fresh (every marker new or rewritten),
    windowed (the window log was read and is returned as stdout). A finished run whose markers are
    all fresh counts as exit 0; one that logged "Done!" without them is exit 1 (its ERROR: lines
    are in stdout). A kill at `timeout` is -1 with "Process timed out after ..." like the Linux path."""
    before = {m: _file_state(m) for m in markers}

    def markers_fresh():
        return bool(markers) and all(_file_state(m) not in (None, before[m]) for m in markers)

    start = time.time()
    finished = stopped = False
    log = None
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err)
        while time.time() - start < timeout:
            if proc.poll() is not None:
                break
            text = ef5_window_log(proc.pid)
            if text is not None:
                log = text
            if markers_fresh() or (log is not None and log.rstrip().endswith("Done!")):
                time.sleep(grace)
                finished = True
                break
            time.sleep(poll)
        if proc.poll() is None:
            text = ef5_window_log(proc.pid)      # final text, before the window goes away
            if text is not None:
                log = text
            proc.kill()
            proc.wait(timeout=30)
            stopped = True
        elapsed = time.time() - start
        out.seek(0)
        err.seek(0)
        stdout = out.read().decode(errors="replace")
        stderr = err.read().decode(errors="replace")
    windowed = bool(log) and not stdout.strip()
    if windowed:
        stdout = log
    fresh = markers_fresh()
    if not stopped:
        rc = proc.returncode
    elif finished:
        rc = 0 if fresh else 1
    else:
        rc = -1
        stderr = (stderr + "\n" if stderr else "") + f"Process timed out after {timeout}s"
    return {"returncode": rc, "stdout": stdout, "stderr": stderr, "elapsed": elapsed, "stopped": stopped,
            "finished": finished, "markers_fresh": fresh, "windowed": windowed or stopped}


def run_ef5(binary_path, control_path, nthreads=1, timeout=3600, cwd=None):
    """Execute EF5 and capture output."""
    env = os.environ.copy()
    env["OMP_NUM_THREADS"] = str(nthreads)

    if cwd is None:
        cwd = os.path.dirname(os.path.abspath(control_path))

    print(f"  Binary: {binary_path}")
    print(f"  Config: {control_path}")
    print(f"  Threads: {nthreads}")
    print(f"  Working dir: {cwd}")

    start = time.time()

    try:
        if os.name == "nt":
            # The official win64 build is a GUI program that never returns after its final "Done!":
            # wait for that line (or results.json of the executed task), stop the process and use
            # its window log as stdout (see run_ef5_windows). Linux keeps the plain run below.
            markers = windows_done_markers(control_path, cwd)
            res = run_ef5_windows([binary_path, control_path], cwd, env, markers, timeout)
            if res["stopped"]:
                what = "finished" if res["finished"] else "did not finish"
                print(f"  EF5 {what} but did not exit (the official win64 build keeps its window "
                      f"open after 'Done!'); stopped it after {res['elapsed']:.1f}s")
            return {
                "returncode": res["returncode"],
                "stdout": res["stdout"],
                "stderr": res["stderr"],
                "elapsed_seconds": round(res["elapsed"], 2),
                "success": res["returncode"] == 0,
                "stopped": res["stopped"],
                "results_json_fresh": res["markers_fresh"],
            }
        result = subprocess.run(
            [binary_path, control_path],
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
            cwd=cwd,
        )
        elapsed = time.time() - start

        return {
            "returncode": result.returncode,
            "stdout": result.stdout,
            "stderr": result.stderr,
            "elapsed_seconds": round(elapsed, 2),
            "success": result.returncode == 0,
        }
    except subprocess.TimeoutExpired:
        elapsed = time.time() - start
        return {
            "returncode": -1,
            "stdout": "",
            "stderr": f"Process timed out after {timeout}s",
            "elapsed_seconds": round(elapsed, 2),
            "success": False,
        }
    except FileNotFoundError:
        return {
            "returncode": -2,
            "stdout": "",
            "stderr": f"Binary not found: {binary_path}",
            "elapsed_seconds": 0,
            "success": False,
        }


# ── Main ───────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Execute EF5/CREST model with preflight validation"
    )
    parser.add_argument("--binary", required=True, help="Path to ef5 binary")
    parser.add_argument("--control", required=True, help="Path to control.txt")
    parser.add_argument("--threads", type=int, default=1,
                        help="OpenMP thread count (default: 1)")
    parser.add_argument("--timeout", type=int, default=3600,
                        help="Execution timeout in seconds (default: 3600)")
    parser.add_argument("--log", help="Output JSON log file")
    parser.add_argument("--cwd", help="Working directory for execution")

    args = parser.parse_args()

    log = {"binary": args.binary, "control": args.control,
           "threads": args.threads, "stages": {}}

    # Step 1: Validate binary
    print("=== Step 1: Validating binary ===")
    errors = validate_binary(args.binary)
    if errors:
        for e in errors:
            print(f"ERROR: {e}")
        sys.exit(1)
    print("  Binary validation passed.")

    # Step 2: Validate control file
    print("=== Step 2: Validating control file ===")
    errors, warnings = validate_control_file(args.control)
    for w in warnings:
        print(f"  WARNING: {w}")
    if errors:
        for e in errors:
            print(f"  ERROR: {e}")
        print("\nPreflight checks failed. Fix errors above before running.")
        sys.exit(1)
    print("  Control file validation passed.")
    log["stages"]["preflight"] = {"status": "passed", "warnings": warnings}

    # Step 3: Execute
    print("=== Step 3: Running EF5 ===")
    result = run_ef5(args.binary, args.control, args.threads, args.timeout,
                     args.cwd)

    print(f"\n  Return code: {result['returncode']}")
    print(f"  Elapsed: {result['elapsed_seconds']}s")
    if result["stdout"]:
        print(f"  stdout (last 500 chars):\n{result['stdout'][-500:]}")
    if result["stderr"]:
        print(f"  stderr (last 500 chars):\n{result['stderr'][-500:]}")

    log["stages"]["execution"] = result

    if not result["success"]:
        print("\n  EF5 execution FAILED.")
        if args.log:
            with open(args.log, "w") as f:
                json.dump(log, f, indent=2)
        sys.exit(1)

    # Step 4: Validate outputs
    print("\n=== Step 4: Validating outputs ===")
    errors = validate_outputs(args.control)
    if errors:
        for e in errors:
            print(f"  WARNING: {e}")
    else:
        print("  Output validation passed.")

    log["stages"]["output_validation"] = {
        "status": "passed" if not errors else "warnings",
        "errors": errors,
    }

    if args.log:
        with open(args.log, "w") as f:
            json.dump(log, f, indent=2)
        print(f"\n  Log written to: {args.log}")

    print("\nDone.")


if __name__ == "__main__":
    main()
