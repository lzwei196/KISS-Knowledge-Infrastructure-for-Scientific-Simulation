"""Fixed tables: event types, the GeoForge tool -> event type map, and the KISS categories.

The KISS category names below are PROVISIONAL until they are checked against the KISS
structural-analysis files (HANDOFF_memory_compaction.md section 4, item 1). Everything else in
the package reads them only through this module, so replacing them is a one-file change.
"""

from __future__ import annotations

import re
from pathlib import Path

from . import kiss_rules as kr

# ----------------------------------------------------------------------------- event types

OPERATOR = "operator"        # a validated KI tool / setup / data step: receipt + key values
CHECK = "check"              # protocol check: preflight, progress report, gate verdict
DIAGNOSTIC = "diagnostic"    # a failure seen in any output (triplet regex or generic error)
DECISION = "decision"        # plan, user choice, replan, adapter
READ = "read"                # re-readable reads: masked after use
CODE = "code"                # ad-hoc files the agent writes: path + size, content archived
REASONING = "reasoning"      # assistant text: working window, summarised only at compaction
USER = "user"                # the user's own words (never compressed)

#: Tool name -> event type (HANDOFF section 5.1, plus the web server's own tools).
TOOL_TYPES: dict[str, str] = {
    # operator calls
    "run_ki_tool": OPERATOR, "run_project_data_tool": OPERATOR, "run_calibration": OPERATOR,
    "run_calibration_trial": OPERATOR, "run_builtin_setup": OPERATOR, "run_setup_command": OPERATOR,
    "fetch_data": OPERATOR, "prepare_python_runtime": OPERATOR, "run_server_script": OPERATOR,
    "publish_setup_output": OPERATOR, "create_project_plot": OPERATOR, "publish_project_view": OPERATOR,
    # protocol checks
    "run_preflight": CHECK, "report_project_progress": CHECK,
    # diagnostics
    "search_diagnostics": DIAGNOSTIC, "request_ki_repair": DIAGNOSTIC,
    # decisions
    "write_plan": DECISION, "request_user_action": DECISION, "request_replan": DECISION,
    "write_calibration_adapter": DECISION,
    # reads
    "read_ki_file": READ, "read_skill": READ, "read_project_file": READ, "read_work_file": READ,
    "list_ki_files": READ, "list_skills": READ, "list_project_files": READ, "list_work_files": READ,
    "describe_dataset": READ, "search_catalogue": READ, "ki_digest": READ, "inspect_data_file": READ,
    # ad-hoc code
    "write_work_file": CODE, "write_project_file": CODE, "replace_work_text": CODE,
    "write_project_data_tool": CODE,
}


def tool_type(name: str) -> str:
    """Unknown tools count as operator calls: their output is kept as a receipt, never dropped."""
    if name in TOOL_TYPES:
        return TOOL_TYPES[name]
    if name.startswith(("list_", "read_", "describe_", "search_")):
        return READ
    if name.startswith(("write_", "replace_")):
        return CODE
    return OPERATOR


# ----------------------------------------------------------------------------- KISS categories
# The KISS analysis's own names and classifiers (kimem/kiss_rules.py, copied word for word from
# <server-root>): 11 decision categories (incl. OTHER), 8 tool
# functions (incl. other), 12 failure classes (+ OTHER).

DECISION_CATEGORIES = tuple(sorted(kr.VALID_CATEGORIES))
OPERATOR_FUNCTIONS = (*kr.TOOL_FUNCTION_PATTERNS, "other")
ROOT_CAUSES = (*(c for c, _ in kr.CATEGORY_RULES), "OTHER")

#: Output-side functions: a run whose function is one of these READS model results, it does not make them.
RESULT_FUNCTIONS = ("output_processing", "validation")


def root_cause(triplet: dict) -> str:
    """A triplets.yaml entry -> its KISS failure class, exactly as analysis_3_triplet_failures does."""
    symptom = kr.extract_text(triplet, ["symptom", "error", "trigger", "problem", "issue", "sign"])
    diagnosis = kr.extract_text(triplet, ["diagnosis", "cause", "root_cause", "explanation", "reason"])
    return kr.classify_triplet(symptom + " " + str(triplet.get("failure_domain", "")), diagnosis)


def root_cause_of_text(text: str) -> str:
    """A live error text -> KISS failure class (same rules, applied to the output text)."""
    return kr.classify_triplet(text, "")


def operator_function(tool_file: Path | None, tool_path: str = "") -> str:
    """A KI tool -> its KISS function, exactly as analysis_1c_tool_functions does (file name + the
    first 80 lines); a tool whose file cannot be read is classified on its path alone."""
    content = ""
    if tool_file is not None:
        try:
            with open(tool_file, "r", errors="replace") as f:
                for i, line in enumerate(f):
                    if i >= 80:
                        break
                    content += line
        except OSError:
            content = ""
    full_text = Path(tool_path or str(tool_file or "")).name.lower() + " " + content.lower()
    scores = {cat: sum(1 for pat in pats if re.search(pat, full_text, re.IGNORECASE))
              for cat, pats in kr.TOOL_FUNCTION_PATTERNS.items()}
    best = max(scores, key=scores.get)
    return "other" if scores[best] == 0 else best


def decision_category(group: str, category: str = "", name: str = "", unit: str = "", notes: str = "") -> str:
    """A dag.yaml input -> the KISS decision category of choosing it (our mapping; KISS labels
    decisions in SKILL.md text, not dag inputs). Management inputs (fertiliser, planting, irrigation)
    sit in the dag's boundary_conditions group and count as BOUNDARY_CONDITIONS; initial conditions too."""
    g, c, n, u = group.lower(), category.lower(), name.lower(), unit.lower()

    def has(*words):
        return any(re.search(rf"\b{w}", f"{c} {n}") for w in words)

    if g == "forcing":
        return "FORCING_SOURCE"
    if has("method", "switch", "toggle", "scheme", "option") or u.startswith("code (") or "y/n" in u:
        return "PHYSICS_OPTIONS"
    if g == "parameters":
        return "PARAMETER_SELECTION"
    if has("date", "year", "start", "timestep", "time step", "spin") or "julian" in u:
        return "TEMPORAL_CONFIG"
    if has("lat\\b", "lon", "elev", "grid", "domain", "station", "basin", "crs", "resolution"):
        return "SPATIAL_DOMAIN"
    if g in ("boundary_conditions", "initial_conditions"):
        return "BOUNDARY_CONDITIONS"
    return "PARAMETER_SELECTION"


def is_unit_trap(notes: str) -> bool:
    """A dag note that warns about units: the variable is also a UNIT_SYSTEM decision."""
    return bool(re.search(r"\bunit|convert|conversion|\bx\s?\d|×\s?\d|must be in\b", notes or "", re.I))


# ----------------------------------------------------------------------------- generic failure text

#: Failure words any tool output can carry, beyond the KI's own triplet regexes.
GENERIC_FAILURE = re.compile(
    r"Traceback \(most recent call last\)|^ERROR: |\"success\":\s*false|^exit_code=[1-9]\d*"
    r"|^TIMEOUT after |STOP \d+|Segmentation fault|No such file or directory",
    re.M)

#: A clear success line in an operator output.
GENERIC_SUCCESS = re.compile(r"^exit_code=0\b|\"success\":\s*true", re.M)
