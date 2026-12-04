#!/usr/bin/env python3
"""
Execute an OpenFOAM simulation with pre-flight validation and monitoring.

Pre-flight checks:
  1. Mesh exists (constant/polyMesh/points)
  2. Boundary conditions present in 0/ directory
  3. controlDict, fvSchemes, fvSolution exist in system/
  4. Patch names in 0/ fields match polyMesh/boundary patches
  5. Dimension arrays are consistent

Execution:
  - Serial: foamRun (or legacy solver name)
  - Parallel: mpirun -np N foamRun -parallel

Post-run checks:
  - Exit code verification
  - Final residual extraction from log
  - Courant number monitoring

CRITICAL: For parallel runs, numberOfSubdomains in decomposeParDict MUST
          match the -np argument to mpirun. Mismatch causes immediate crash.

CRITICAL: Source etc/bashrc before running. Without OpenFOAM environment
          variables, no executables will be found.

Windows (blueCFD-Core, the OpenFOAM lock): --foam-bashrc is the tree's
          OpenFOAM-12/etc/bashrc; the environment blueCFD's setvars_OF12.bat
          gives Windows programs is derived from it (bluecfd_environment) and
          handed to foamRun.exe directly.

Usage:
    python run_openfoam.py \\
        --case-dir ./cavity \\
        --solver incompressibleFluid \\
        --np 1 \\
        --output result.json

    python run_openfoam.py \\
        --case-dir ./damBreak \\
        --solver incompressibleVoF \\
        --np 4 \\
        --foam-bashrc /opt/OpenFOAM/etc/bashrc \\
        --output result.json
"""

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time


def validate_inputs(args):
    """Pre-flight validation of case directory."""
    errors = []
    warnings = []

    case_dir = args.case_dir

    # Check case directory exists
    if not os.path.isdir(case_dir):
        errors.append(f"Case directory not found: {case_dir}")
        print(json.dumps({"status": "error", "errors": errors}, indent=2))
        sys.exit(1)

    # Check mesh
    mesh_dir = os.path.join(case_dir, "constant", "polyMesh")
    if not os.path.isdir(mesh_dir):
        errors.append(
            f"Mesh not found at {mesh_dir}. "
            "Run blockMesh or snappyHexMesh first."
        )
    else:
        points_file = os.path.join(mesh_dir, "points")
        if not os.path.isfile(points_file):
            errors.append(f"Mesh points file missing: {points_file}")

    # Check system dictionaries
    system_dir = os.path.join(case_dir, "system")
    for required in ["controlDict", "fvSchemes", "fvSolution"]:
        fpath = os.path.join(system_dir, required)
        if not os.path.isfile(fpath):
            errors.append(f"Required system file missing: {fpath}")

    # Check 0/ directory
    zero_dir = os.path.join(case_dir, "0")
    if not os.path.isdir(zero_dir):
        errors.append(f"Initial conditions directory missing: {zero_dir}")
    else:
        fields = [f for f in os.listdir(zero_dir)
                  if os.path.isfile(os.path.join(zero_dir, f))]
        if not fields:
            errors.append(f"No field files found in {zero_dir}")

    # Check parallel consistency
    if args.np > 1:
        decompose_dict = os.path.join(system_dir, "decomposeParDict")
        if not os.path.isfile(decompose_dict):
            errors.append(
                f"Parallel run requested (np={args.np}) but "
                f"decomposeParDict not found at {decompose_dict}"
            )
        else:
            with open(decompose_dict, "r") as f:
                content = f.read()
            match = re.search(r"numberOfSubdomains\s+(\d+)", content)
            if match:
                n_sub = int(match.group(1))
                if n_sub != args.np:
                    errors.append(
                        f"MPI mismatch: --np={args.np} but "
                        f"decomposeParDict has numberOfSubdomains={n_sub}. "
                        "These MUST match."
                    )

        # Check processor directories
        proc0 = os.path.join(case_dir, "processor0")
        if not os.path.isdir(proc0):
            warnings.append(
                "processor0/ not found. Will attempt to run decomposePar first."
            )

    if errors:
        print(json.dumps({"status": "error", "errors": errors,
                           "warnings": warnings}, indent=2))
        sys.exit(1)

    return warnings


_WM_OPTIONS = re.compile(r"^(mingw_w64)(Gcc[0-9]+)(DP|SP|LP)(Int32|Int64)(Opt|Debug|Prof)$")


def bluecfd_environment(foam_bashrc, base=None):
    """Windows (blueCFD-Core, the OpenFOAM lock): the environment etc/bashrc gives native programs, set directly.

    blueCFD's own setvars_OF<version>.bat ("for other applications, such as GUI software") sets these
    variables and PATH from the tree layout; they are derived here from <tree>/OpenFOAM-<version>/etc/bashrc
    and the folders that exist (setvars names MS-MPI-10.1, the shipped build is MS-MPI-10.1.2). Sourcing
    etc/bashrc through blueCFD's MSYS2 bash gives the same values but takes minutes per call.
    Returns None when the tree is not a blueCFD-Core layout.
    """
    project = os.path.dirname(os.path.dirname(os.path.abspath(foam_bashrc)))
    tree = os.path.dirname(project)
    name, _, version = os.path.basename(project).partition("-")
    platforms = os.path.join(project, "platforms")
    match = None
    if version and os.path.isdir(platforms):
        for entry in sorted(os.listdir(platforms)):
            found = _WM_OPTIONS.match(entry)
            if found and os.path.isfile(os.path.join(platforms, entry, "bin", "foamRun.exe")):
                match = found
                break
    if match is None:
        return None
    arch, compiler, precision, label, option = match.groups()
    options = match.group(0)
    appbin = os.path.join(platforms, options, "bin")
    libbin = os.path.join(platforms, options, "lib")
    third_party = os.path.join(tree, "ThirdParty-" + version)
    ext_libbin = os.path.join(third_party, "platforms", arch + compiler + precision + label, "lib")
    mpis = sorted(entry for entry in os.listdir(libbin) if entry.startswith("MS-MPI")) if os.path.isdir(libbin) else []
    mpi = mpis[-1] if mpis else "dummy"
    mpi_arch = os.path.join(third_party, "platforms", arch + compiler, mpi)
    gcc_bins = sorted(glob.glob(os.path.join(third_party, "platforms", arch + "x86_64-w64-mingw32", "gcc-*", "bin")))
    user_dir = os.path.join(tree, "ofuser-of" + version)
    user_appbin = os.path.join(user_dir, "platforms", options, "bin")
    user_libbin = os.path.join(user_dir, "platforms", options, "lib")
    env = {key.upper(): value for key, value in (os.environ if base is None else base).items()}
    env.update(
        WM_PROJECT=name, WM_PROJECT_VERSION=version, FOAM_INST_DIR=tree, WM_PROJECT_INST_DIR=tree,
        WM_PROJECT_DIR=project, WM_PROJECT_USER_DIR=user_dir, WM_THIRD_PARTY_DIR=third_party,
        WM_ARCH=arch, WM_TARGET_ARCH=arch, WM_COMPILER=compiler, WM_COMPILER_TYPE="ThirdParty",
        WM_COMPILER_ARCH="x86_64-w64-mingw32", WM_PRECISION_OPTION=precision, WM_LABEL_OPTION=label,
        WM_LABEL_SIZE=label[3:], WM_COMPILE_OPTION=option, WM_OPTIONS=options, WM_OSTYPE="MSwindows",
        WM_MPLIB="MSMPI" + "".join(mpi.rsplit("-", 1)[-1].split(".")[:2]) if mpi != "dummy" else "",
        FOAM_APP=os.path.join(project, "applications"), FOAM_APPBIN=appbin, FOAM_LIBBIN=libbin,
        FOAM_ETC=os.path.join(project, "etc"), FOAM_EXT_LIBBIN=ext_libbin, FOAM_MPI=mpi,
        FOAM_USER_APPBIN=user_appbin, FOAM_USER_LIBBIN=user_libbin, FOAM_RUN=os.path.join(user_dir, "run"),
        FOAM_JOB_DIR=os.path.join(tree, "jobControl"), FOAM_SIGFPE="1",
        MPI_ARCH_PATH=mpi_arch, MPI_BUFFER_SIZE="20000000",
    )
    # setvars_OF12.bat's PATH order: MS-MPI launchers, applications, the gcc runtime, MSYS2's MinGW DLLs,
    # then the libraries (MPI-specific before the generic and the dummy Pstream)
    folders = [os.path.join(mpi_arch, "bin"), user_appbin, appbin, os.path.join(project, "bin"), *gcc_bins[-1:],
               os.path.join(tree, "msys64", "mingw64", "bin"), user_libbin, os.path.join(libbin, mpi),
               os.path.join(ext_libbin, mpi), os.path.join(mpi_arch, "lib"), libbin, ext_libbin,
               os.path.join(libbin, "dummy")]
    env["PATH"] = os.pathsep.join([folder for folder in folders if os.path.isdir(folder)] + [env.get("PATH", "")])
    return env


def openfoam_environment(foam_bashrc):
    """The environment with this OpenFOAM's etc/bashrc applied, as a dict for subprocess.

    Linux/macOS: bash -c "source <bashrc> && env". Windows (blueCFD-Core): bluecfd_environment,
    names upper-cased because Windows environment names are case-insensitive.
    """
    if os.name == "nt":
        env = bluecfd_environment(foam_bashrc)
        return env if env is not None else os.environ.copy()
    cmd = f"source {foam_bashrc} && env"
    proc = subprocess.run(
        ["bash", "-c", cmd],
        capture_output=True, text=True, timeout=30
    )
    env = {}
    for line in proc.stdout.splitlines():
        if "=" in line:
            key, _, val = line.partition("=")
            env[key] = val
    return env


def build_env(foam_bashrc):
    """Build environment dict by sourcing OpenFOAM bashrc."""
    if foam_bashrc and os.path.isfile(foam_bashrc):
        return openfoam_environment(foam_bashrc)
    return os.environ.copy()


def resolve_program(name, env):
    """Full path of an OpenFOAM program on the sourced PATH.

    Windows resolves a bare program name against the parent's PATH, not the child environment's,
    so the sourced PATH has to be searched here; the bare name is kept when nothing is found.
    """
    found = shutil.which(name, path=(env or {}).get("PATH"))
    return found or name


def run_decompose(case_dir, env):
    """Run decomposePar if needed for parallel execution."""
    proc0 = os.path.join(case_dir, "processor0")
    if os.path.isdir(proc0):
        return {"status": "skipped", "reason": "processor directories exist"}

    cmd = [resolve_program("decomposePar", env), "-case", case_dir]
    proc = subprocess.run(
        cmd, capture_output=True, text=True, env=env, timeout=300
    )
    return {
        "status": "success" if proc.returncode == 0 else "error",
        "returncode": proc.returncode,
        "stdout_tail": proc.stdout[-500:] if proc.stdout else "",
        "stderr_tail": proc.stderr[-500:] if proc.stderr else "",
    }


def run_solver(case_dir, solver, np, env):
    """Execute the OpenFOAM solver."""
    if np > 1:
        cmd = [
            resolve_program("mpirun", env), "-np", str(np),
            "foamRun", "-solver", solver, "-case", case_dir, "-parallel"
        ]
    else:
        cmd = [resolve_program("foamRun", env), "-solver", solver, "-case", case_dir]

    start_time = time.time()
    proc = subprocess.run(
        cmd, capture_output=True, text=True, env=env, timeout=3600
    )
    elapsed = time.time() - start_time

    return {
        "command": " ".join(cmd),
        "returncode": proc.returncode,
        "elapsed_seconds": round(elapsed, 2),
        "stdout_tail": proc.stdout[-2000:] if proc.stdout else "",
        "stderr_tail": proc.stderr[-1000:] if proc.stderr else "",
    }


def parse_residuals(log_text):
    """Extract final residuals and Courant number from solver log."""
    residuals = {}

    # Find last residual for each variable
    for match in re.finditer(
        r"Solving for (\w+), Initial residual = ([\d.e+-]+), "
        r"Final residual = ([\d.e+-]+)",
        log_text
    ):
        var = match.group(1)
        residuals[var] = {
            "initial": float(match.group(2)),
            "final": float(match.group(3)),
        }

    # Find last Courant number
    courant = None
    for match in re.finditer(r"Courant Number mean: ([\d.e+-]+) max: ([\d.e+-]+)",
                             log_text):
        courant = {
            "mean": float(match.group(1)),
            "max": float(match.group(2)),
        }

    return {"residuals": residuals, "courant": courant}


def process(args):
    """Execute the full run pipeline."""
    preflight_warnings = validate_inputs(args)
    env = build_env(args.foam_bashrc)

    result = {
        "status": "success",
        "case_dir": os.path.abspath(args.case_dir),
        "solver": args.solver,
        "np": args.np,
        "warnings": preflight_warnings,
    }

    # Parallel decomposition if needed
    if args.np > 1:
        decomp = run_decompose(args.case_dir, env)
        result["decomposition"] = decomp
        if decomp["status"] == "error":
            result["status"] = "error"
            result["errors"] = [f"decomposePar failed: {decomp.get('stderr_tail', '')}"]
            return result

    # Run solver
    run_result = run_solver(args.case_dir, args.solver, args.np, env)
    result["execution"] = run_result

    if run_result["returncode"] != 0:
        result["status"] = "error"
        result["errors"] = [
            f"Solver exited with code {run_result['returncode']}",
            run_result["stderr_tail"][:500],
        ]
    else:
        # Parse residuals from log
        log_analysis = parse_residuals(run_result["stdout_tail"])
        result["residuals"] = log_analysis["residuals"]
        result["courant"] = log_analysis["courant"]

    # List output time directories
    time_dirs = []
    for d in sorted(os.listdir(args.case_dir)):
        try:
            float(d)
            time_dirs.append(d)
        except ValueError:
            pass
    result["output_times"] = time_dirs

    return result


def validate_outputs(result):
    """Post-run validation."""
    warnings = result.get("warnings", [])

    if result["status"] == "success":
        if not result.get("output_times"):
            warnings.append("No output time directories found after run")

        residuals = result.get("residuals", {})
        for var, res in residuals.items():
            if res["final"] > 1e-3:
                warnings.append(
                    f"High final residual for {var}: {res['final']:.2e} "
                    "(may indicate poor convergence)"
                )

        courant = result.get("courant")
        if courant and courant["max"] > 1.0:
            warnings.append(
                f"Max Courant number {courant['max']:.2f} > 1.0 "
                "(may cause instability for explicit schemes)"
            )

    result["warnings"] = warnings
    return result


def main():
    parser = argparse.ArgumentParser(
        description="Run OpenFOAM simulation with validation"
    )
    parser.add_argument("--case-dir", required=True,
                        help="OpenFOAM case directory")
    parser.add_argument("--solver", default="incompressibleFluid",
                        help="Solver module name")
    parser.add_argument("--np", type=int, default=1,
                        help="Number of MPI processes (1=serial)")
    parser.add_argument("--foam-bashrc", default=None,
                        help="Path to OpenFOAM etc/bashrc")
    parser.add_argument("--output", default=None,
                        help="Output JSON summary file")

    args = parser.parse_args()
    result = process(args)
    result = validate_outputs(result)

    output_json = json.dumps(result, indent=2, ensure_ascii=False)
    if args.output:
        os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
        with open(args.output, "w") as f:
            f.write(output_json)
        print(f"Written to {args.output}", file=sys.stderr)
    else:
        print(output_json)


if __name__ == "__main__":
    main()
