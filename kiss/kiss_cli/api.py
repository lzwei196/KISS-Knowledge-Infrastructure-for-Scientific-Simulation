"""The API driver: talk to a model directly instead of spawning an agent CLI.

The CLI driver reuses an agent the user has already installed and signed in, so
it needs no key and inherits that agent's tools. This driver is the other half:
an API key, and KISS owns the loop.

Two things follow from owning the loop, and they are the reason to have it:

* **The tools are typed.** The model asks for ``run_preflight`` or
  ``read_ki_file(path)``; it cannot express an arbitrary shell command. The
  permission question changes from "is this command safe" — undecidable from a
  string — to "is this argument in range", which is checkable.
* **It can stop and ask mid-turn.** A one-shot ``claude -p`` exits when the turn
  ends, so a CLI agent can only ask between turns. Here the loop is ours, so a
  request for approval can suspend it and resume on an answer.

No SDK dependency: both wire formats are a single POST of JSON, and taking a
dependency on two vendor SDKs to send one request each would be a poor trade for
a tool meant to install cleanly anywhere.
"""

from __future__ import annotations

import concurrent.futures
import contextvars
import csv
import hashlib
import io
import itertools
import http.client
import ssl
import json
import os
import queue
import re
import signal
import socket
import stat
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
from typing import Callable, Iterator

from . import filetools as _ft, skilllib, tls
from .presentation import activity_marker

TIMEOUT = 300
# Hard wall-clock cap for one streamed provider response.  The socket timeout
# only bounds silence between chunks; a proxy sending keep-alive lines could
# otherwise hold a dead or looping generation open forever.
STREAM_MAX_SECONDS = 900
# A plan plus its data inventory is easily 20 KB of JSON in one tool call.
# DeepSeek's default output limit (4K tokens) truncated exactly that call.
MAX_OUTPUT_TOKENS = 8192
INTAKE_ESTIMATE_CAP = 5          # read-only clip estimates allowed while understanding the task


class TurnHandle:
    """Stop switch and heartbeat for one in-process API turn.

    A provider turn has no child process, so the GUI needs its own way to
    stop it and to see that the stream is still delivering chunks.  ``stop``
    closes the in-flight HTTP response, which unblocks the reading thread.
    """

    def __init__(self):
        self.stopped = threading.Event()
        self.last_chunk_at: float | None = None
        self._response = None
        self._lock = threading.Lock()
        self.response_metadata: dict = {}
        # Set when a provider error, not the agent, ended the turn.
        self.provider_failure: str | None = None

    def attach(self, response) -> None:
        with self._lock:
            self._response = response
            if self.stopped.is_set():
                self._close_locked()

    def detach(self) -> None:
        with self._lock:
            self._response = None

    def stop(self) -> None:
        self.stopped.set()
        with self._lock:
            self._close_locked()

    def _close_locked(self) -> None:
        response, self._response = self._response, None
        if response is not None:
            try:
                response.close()
            except Exception:  # noqa: BLE001 — closing is best-effort
                pass


@dataclass
class ApiProvider:
    """One API endpoint and how to authenticate to it."""

    name: str
    label: str
    #: "anthropic" (native messages API) or "openai" (chat/completions shape)
    wire: str
    base_url: str
    env_key: str
    models: dict[str, str] = field(default_factory=dict)
    default_model: str = ""
    signup: str = ""

    def key(self) -> str | None:
        return os.environ.get(self.env_key) or None

    def available(self) -> bool:
        return bool(self.key())


#: Mirrors the provider table the HydroCraft backend already serves, so a key
#: that works there works here.
PROVIDERS: dict[str, ApiProvider] = {
    "anthropic": ApiProvider(
        name="anthropic", label="Claude (API)", wire="anthropic",
        base_url="https://api.anthropic.com/v1/messages",
        env_key="ANTHROPIC_API_KEY",
        models={"claude-sonnet-4-5": "claude-sonnet-4-5",
                "claude-opus-4-1": "claude-opus-4-1"},
        default_model="claude-sonnet-4-5",
        signup="https://console.anthropic.com/settings/keys",
    ),
    "deepseek": ApiProvider(
        name="deepseek", label="DeepSeek (API)", wire="openai",
        base_url="https://api.deepseek.com/chat/completions",
        env_key="DEEPSEEK_API_KEY",
        models={"deepseek-chat": "deepseek-chat",
                "deepseek-reasoner": "deepseek-reasoner"},
        default_model="deepseek-chat",
        signup="https://platform.deepseek.com/api_keys",
    ),
    "openai": ApiProvider(
        name="openai", label="OpenAI (API)", wire="openai",
        base_url="https://api.openai.com/v1/chat/completions",
        env_key="OPENAI_API_KEY",
        models={"gpt-4o": "gpt-4o", "gpt-4o-mini": "gpt-4o-mini"},
        default_model="gpt-4o",
        signup="https://platform.openai.com/api-keys",
    ),
    "openrouter": ApiProvider(
        name="openrouter", label="OpenRouter (API)", wire="openai",
        base_url="https://openrouter.ai/api/v1/chat/completions",
        env_key="OPENROUTER_API_KEY",
        models={"claude-sonnet-4-5": "anthropic/claude-sonnet-4.5",
                "deepseek-chat": "deepseek/deepseek-chat"},
        default_model="deepseek-chat",
        signup="https://openrouter.ai/keys",
    ),
}


#: (provider name, model key) -> its desktop_api_models.json entry (extra_body, helper_extra_body,
#: timeout_s), read by agent_memory when it opens a memory session for that model
CATALOG_MODELS: dict[tuple[str, str], dict] = {}
_CATALOG_HOSTS = {
    "dashscope.aliyuncs.com": ("bailian", "Alibaba Bailian (API)"),
    "ark.cn-beijing.volces.com": ("volcengine", "Volcengine Ark (API)"),
    "api.hunyuan.cloud.tencent.com": ("hunyuan", "Tencent Hunyuan (API)"),
    "api.moonshot.cn": ("moonshot", "Moonshot Kimi (API)"),
    "open.bigmodel.cn": ("zhipu", "Zhipu GLM (API)"),
}
MODEL_CATALOG = Path(__file__).resolve().parents[1] / "geoforge_api_runtime" / "desktop_api_models.json"


def _load_model_catalog(path: Path = MODEL_CATALOG) -> None:
    """Add the OpenAI-compatible models of the API-agent model catalog. A model on an endpoint
    Desktop already knows joins that provider; the others form one provider per service (Bailian
    carries Qwen, Kimi, GLM and DeepSeek V4 under one key). A missing catalog changes nothing."""
    try:
        models = json.loads(path.read_text(encoding="utf-8")).get("models") or {}
    except (OSError, ValueError, AttributeError):
        return
    for entry, spec in models.items():
        try:
            url, wire_model, env_key = str(spec["base_url"]), str(spec["model"]), str(spec["env_key"])
        except (KeyError, TypeError):
            continue
        prov = next((p for p in PROVIDERS.values() if p.base_url == url), None)
        if prov is None:
            host = (urllib.parse.urlsplit(url).hostname or "").lower()
            if not host:
                continue
            name, label = _CATALOG_HOSTS.get(host, (re.sub(r"[^a-z0-9]+", "-", host).strip("-"), host))
            if name in PROVIDERS:                    # a different endpoint under a known name
                continue
            prov = PROVIDERS[name] = ApiProvider(
                name=name, label=label, wire="openai", base_url=url, env_key=env_key,
                signup=str(spec.get("key_url") or ""))
        key = next((k for k, v in prov.models.items() if v == wire_model), None)
        if key is None:
            key = entry[:-len(prov.name) - 1] if entry.endswith("-" + prov.name) else entry
            prov.models[key] = wire_model
            prov.default_model = prov.default_model or key
        CATALOG_MODELS[(prov.name, key)] = dict(spec)


_load_model_catalog()


def available() -> list[ApiProvider]:
    return [p for p in PROVIDERS.values() if p.available()]


# --- the tools the model may call ------------------------------------------
#
# Deliberately typed and narrow. There is no `bash` here: a KI declares what a
# model needs, so the useful operations are enumerable, and enumerating them is
# what lets the permission layer check an argument instead of guessing at a
# command string.

def _planning_document_schemas() -> dict:
    """Advertise mandatory headers from the same contract that validates them."""
    from . import flowgate
    contract = flowgate.load().plan
    result = {}
    for name, schema, arrays in (
        ("plan", contract.PLAN_SCHEMA, ("selected_kis", "steps", "scientific_choices", "unresolved_questions")),
        ("data_inventory", contract.INVENTORY_SCHEMA, ("items",)),
    ):
        properties = {key: {} for key in schema["required"]}
        properties["schema_version"] = {"type": "string", "enum": [contract.SCHEMA_VERSION]}
        properties.update({key: {"type": "array", "items": {}} for key in arrays})
        if name == "plan":
            # Make the executable contract discoverable structurally, not only
            # in prose after a large plan. Other supported step fields remain
            # permitted and the host validator stays authoritative.
            properties["steps"]["items"] = {
                "type": "object", "required": list(contract.PLAN_SCHEMA["step_required"]),
                "properties": {
                    "id": {"type": "string"}, "ki": {"type": "string"},
                    "tool": {"type": ["string", "null"]},
                    "inputs": {"type": "array", "items": {"type": "string"}},
                    "outputs": {"type": "array", "items": {"type": "string"}},
                    "status": {"type": "string", "enum": list(contract.PLAN_SCHEMA["step_status"])},
                    "command": {"type": "array", "items": {"type": "string"},
                                "description": "Literal argv only; these values are never stdin or shell commands."},
                    "cwd": {"type": "string", "description": "Working directory inside this project."},
                    "stdin": {"type": "object", "required": ["text"], "additionalProperties": False,
                              "properties": {"text": {"type": "string"}},
                              "description": "Optional approved prompt answers for a declared native binary. "
                                  "Exact UTF-8 text and CR/LF; at most 4096 bytes. Each nonempty line is "
                                  "a numeric/menu answer or exact inventoried filename relative to cwd. "
                                  "Requires command and cwd; unavailable for Python/data/calibration tools."},
                },
            }
        result[name] = {"type": "object", "required": list(schema["required"]),
                        "properties": properties,
                        "description": "One complete document, including schema_version='1.0'; never a patch or fragment."}
    return result


def tool_schemas(ki, *, setup_mode: bool = False,
                 project_mode: bool = False, flow=None,
                 installation_only: bool = False) -> list[dict]:
    """``flow`` (a flowgate.FlowSession) filters the list by the project's flow state
    (plan v3 B4): the agent never sees a tool it may not call in this state."""
    installation_only = installation_only or (setup_mode and flow is not None)
    tools = [
        {
            "name": "read_ki_file",
            "description": (
                "Read a file from this model's Knowledge Infrastructure package "
                "(SKILL.md, dag.yaml, diagnostics/triplets, docs/, tools/). "
                "Always read SKILL.md before proposing how to run the model. "
                "Text pages report their actual line range, EOF and next_start_line; "
                "continue with that start_line only when more text is needed. offset is unsupported. "
                "PDFs and binary files cannot be read as text."
            ),
            "input_schema": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "path": {"type": "string",
                             "description": "path relative to the KI root, e.g. 'SKILL.md'"},
                    "start_line": {"type": "integer", "minimum": 1,
                                   "description": "first line to return; defaults to 1"},
                    "line_count": {"type": "integer", "minimum": 1, "maximum": 2000,
                                   "description": "maximum lines to return; defaults to 1000"},
                    "ki": {"type": "string",
                           "description": "KI name from the intake catalogue, or a selected KI in project work; use a KI-relative path"},
                },
                "required": ["path"],
            },
        },
        {
            "name": "list_ki_files",
            "description": (
                "List one folder of this KI package (default: the top): files as KI paths, "
                "sub-folders with their file counts. Hidden, cache and backup files are left out "
                "but counted. With `pattern`, find files by name instead, in the whole KI or under "
                "`subdir`: e.g. pattern='docs/s4_*', 'weather', 'docs/' or '**/*.py'."
            ),
            "input_schema": {
                "type": "object",
                "properties": {"subdir": {"type": "string",
                                          "description": "folder relative to the KI root, e.g. 'docs' or 'tools'; default: the top"},
                               "pattern": {"type": "string",
                                           "description": ("find files by name. Plain words: files whose name contains them. "
                                                           "With '/': a KI path ('docs/' = everything in docs). "
                                                           "* and ? match inside one name, ** crosses folders; case is ignored. "
                                                           "Hidden and backup files are searched only when the pattern names "
                                                           "them, e.g. '.kdt_runs/**'.")},
                               "ki": {"type": "string",
                                      "description": "KI name from the intake catalogue, or a selected KI in project work"}},
            },
        },
        {
            "name": "search_files",
            "description": (
                "Search inside text files for a word or regular expression (case is ignored). "
                "Answers with the matching lines and their line numbers, grouped by file. "
                "where='ki' searches this KI package (default)"
                + ("; 'project' this chat's project files" if project_mode else "")
                + ("; 'work' the setup workspace" if setup_mode else "") + ". "
                "Then read a matched file with start_line near the line number to see more."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string",
                                "description": "text or regular expression, e.g. 'TIME_STEP' or 'def (run|main)'"},
                    "where": {"type": "string",
                              "enum": ["ki"] + (["project"] if project_mode else []) + (["work"] if setup_mode else []),
                              "description": "which files: ki (default)"
                                             + (", project" if project_mode else "") + (", work" if setup_mode else "")},
                    "path": {"type": "string",
                             "description": "folder or file to search in, relative to that root; default: all"},
                    "include": {"type": "string",
                                "description": "one file-name filter, e.g. '*.yaml' or '*.{py,txt}'"},
                    "ki": {"type": "string",
                           "description": "which selected KI to search (multi-model chats)"},
                },
                "required": ["pattern"],
            },
        },
        {
            "name": "run_preflight",
            "description": (
                "Run GeoForge's complete software verification: saved runtime and KI projection, "
                "KI preflight, manifest requirements and any native dependency capability checks. "
                "A KI-only pass cannot produce a setup PASS. This does not verify scientific results."
                if setup_mode else
                "Run this KI's preflight_check.py as a diagnostic and return its output. "
                "This alone does not establish host software readiness or scientific validity."
            ),
            "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
        },
        {
            "name": "list_skills",
            "description": (
                "List the agent skills installed on this machine (name + one-line "
                "description). Skills are reusable instruction packages — use one "
                "when a task matches its description (plotting, statistics, "
                "literature review, document formats, ...)."
            ),
            "input_schema": {"type": "object",
                             "properties": {"query": {"type": "string",
                                            "description": "optional substring filter"}}},
        },
        {
            "name": "read_skill",
            "description": (
                "Read one installed skill's SKILL.md instructions by name. Read it "
                "before applying the skill; follow it like a procedure."
            ),
            "input_schema": {"type": "object",
                             "properties": {"name": {"type": "string"}},
                             "required": ["name"]},
        },
        {
            "name": "search_diagnostics",
            "description": (
                "Search this KI's diagnostics/triplets for an error keyword. Use "
                "this before debugging from first principles — the failure is "
                "often already catalogued with a verified remedy."
            ),
            "input_schema": {
                "type": "object",
                "properties": {"keyword": {"type": "string"},
                               "ki": {"type": "string", "description": "Optional catalogue KI name during task intake; otherwise the current KI"}},
                "required": ["keyword"],
            },
        },
    ]
    if project_mode:
        tools += [
            {
                "name": "list_project_files",
                "description": (
                    "List files already present in this chat's local project. "
                    "Inspect these before asking the user to supply data. With `pattern`, "
                    "only files whose name or path matches, e.g. 'weather', '*.csv', 'inputs/**/*.txt'."
                ),
                "input_schema": {"type": "object", "properties": {
                    "subdir": {"type": "string",
                               "description": "relative project directory, normally inputs"},
                    "pattern": {"type": "string",
                                "description": ("plain words: the name contains them; with * ? or /: a "
                                                "path pattern (** crosses folders); case is ignored")},
                }},
            },
            {
                "name": "read_project_file",
                "description": (
                    "Preview up to 120000 characters from a text file in this chat's local "
                    "project, including large CSV files. A truncated preview does not establish "
                    "full-file coverage or record counts. Use a format-aware KI reader for "
                    "binary files or complete dataset analysis. With start_line/line_count it "
                    "returns that page of complete lines instead, reporting its range, EOF and "
                    "next_start_line. To find text inside files, use search_files."
                ),
                "input_schema": {"type": "object", "properties": {
                    "path": {"type": "string"},
                    "start_line": {"type": "integer", "minimum": 1,
                                   "description": "first line of a page (1 = the start)"},
                    "line_count": {"type": "integer", "minimum": 1, "maximum": 2000,
                                   "description": "lines in the page; default 1000"},
                }, "required": ["path"]},
            },
            {
                "name": "write_project_file",
                "description": (
                    "Write a small prepared input, run configuration, provenance "
                    "record, or report inside the chat project. Use the KI's tools "
                    "for generated grids and large scientific files."
                ),
                "input_schema": {"type": "object", "properties": {
                    "path": {"type": "string",
                             "description": "relative path under inputs, runs, outputs, artifacts, or references"},
                    "content": {"type": "string"},
                }, "required": ["path", "content"]},
            },
            {
                "name": "edit_project_file",
                "description": (
                    "Change part of a text file in the chat project: replace old_string with "
                    "new_string. Read the file with read_project_file first. old_string must be "
                    "copied exactly from the file and match once; add nearby lines to make it "
                    "unique, or set replace_all. Use this instead of rewriting a whole file with "
                    "write_project_file."
                ),
                "input_schema": {"type": "object", "properties": {
                    "path": {"type": "string",
                             "description": "relative path under inputs, runs, outputs, artifacts, or references"},
                    "old_string": {"type": "string", "description": "the exact text to replace"},
                    "new_string": {"type": "string", "description": "the new text (empty = delete it)"},
                    "replace_all": {"type": "boolean",
                                    "description": "replace every match; default false (must match once)"},
                }, "required": ["path", "old_string", "new_string"]},
            },
            {
                "name": "run_ki_tool",
                "description": (
                    "Run one Python tool shipped inside the selected KI, or its declared native model binary. "
                    "Use this for data conversion, grid/soil/weather preparation, "
                    "configuration generation, validation, and model harness steps. "
                    "Arguments may reference this chat project or this KI package. "
                    "A named executable option may reference the selected KI's exact "
                    "declared native binary after project runtime verification. "
                    "Read the shipped tool or wrapper's documented flags; do not guess argument names. "
                    "Write generated scientific results to a fresh outputs/<run>/ or artifacts/ "
                    "directory consistent with the approved plan. An arbitrary runs/<name> "
                    "directory is bookkeeping and is not captured as scientific output; "
                    "runs/logs/ is the tracked log exception. Process success alone is insufficient. "
                    "Do not replace a KI tool with improvised calculations. Required "
                    "environment values are taken automatically from this approved plan step; "
                    "do not try to install startup hooks or mutate the system environment. "
                    "For a declared native binary, approved step stdin:{text:string} supplies literal "
                    "prompt answers automatically with exact line endings. Command argv cannot answer "
                    "stdin prompts; never pass stdin as a tool-call argument. This capability excludes "
                    "Python, project data tools and calibration."
                ),
                "input_schema": {"type": "object", "properties": {
                    "tool_path": {"type": "string", "description": "Python tool path relative to the KI root, "
                                  "including tools/, for example tools/s5_execution/run_crhm.py. "
                                  "An absolute Python path stored in an approved plan is not the API "
                                  "tool address; use its KI-root-relative path here. Only a model "
                                  "binary declared by the KI may use an absolute path."},
                    "arguments": {"type": "array", "items": {"type": "string"}},
                    "cwd": {"type": "string",
                            "description": "relative project working directory; defaults to project root"},
                    "timeout_seconds": {"type": "integer", "minimum": 1, "maximum": 3600},
                    "ki": {"type": "string",
                           "description": "which selected KI the tool belongs to (multi-model runs); "
                                          "defaults to the chat's primary KI"},
                    "plan_step_id": {"type": "string",
                                     "description": "the approved plan step this run executes "
                                                    "(runs/plan.json steps[].id); required once a "
                                                    "plan is approved — the receipt is bound to it"},
                }, "required": ["tool_path"]},
            },
            {
                "name": "write_project_data_tool",
                "description": (
                    "Planning/replan only: write a small project-local Python reader, converter or data check "
                    "when no suitable shipped data tool exists. Executes nothing. Use acquired project inputs or "
                    "explicit inventory data/metadata files from the current immutable selected project KI, "
                    "including shipped examples outside test_cases. Those individual files require a current "
                    "signed projection and exact approval hashes; directory traversal is allowed only for a "
                    "declared test_cases case inputs/ directory. Never read or execute KI code. "
                    "preserve raw values/flags/units and missingness; never invent model output or replace model science. "
                    "Return includes the exact tool path and project_data_tool binding: fill its arguments, cwd "
                    "and timeout_seconds, then include it in a kind=check or prepare plan step for normal review. "
                    "The step must include the returned project_data_tool object; a tool path alone cannot bind it. "
                    "Use the returned step_template: inputs and outputs are step fields, not binding fields. "
                    "Keep the binding's exact keys; use arguments, not args, and do not copy the whole response into it. "
                    "For PCSE weather CSV with a metadata preamble or single-campaign agro YAML, supply explicit "
                    "output_formats to receive a version 2 binding; preserve that binding in the plan. "
                    "This is trusted reviewed source, not an OS sandbox. Data outputs must be fresh outputs/ or "
                    "artifacts/ files, including staging. Unsupported formats pass structure checks only as exact "
                    "byte/hash copies of granted inputs. Transformed nonbasic formats require a supported "
                    "output_formats contract; edited or subset YAML is not an unchanged copy. "
                    "This is not scientific validation. No network, native "
                    "process, credential access or input modification."),
                "input_schema": {"type": "object", "additionalProperties": False, "properties": {
                    "ki": {"type": "string"}, "name": {"type": "string", "description": "short Python identifier, without .py"},
                    "source": {"type": "string"}, "purpose": {"type": "string", "enum": ["reader", "converter", "check"]},
                    "output_formats": {"type": "array", "minItems": 1, "description":
                        "Optional typed output contracts. Each output_id must be in the plan step's outputs. "
                        "Use pcse_weather_csv_v1 with date_format='%Y%m%d', or pcse_agromanagement_yaml_v1 "
                        "with campaign_start='YYYY-MM-DD'. Paths must be literal fresh project-relative outputs/ or artifacts/ files.",
                        "items": {"type": "object", "additionalProperties": False, "properties": {
                            "output_id": {"type": "string"}, "path": {"type": "string"},
                            "format": {"type": "string", "enum": ["pcse_weather_csv_v1", "pcse_agromanagement_yaml_v1"]},
                            "date_format": {"type": "string", "enum": ["%Y%m%d"]},
                            "campaign_start": {"type": "string"}},
                            "required": ["output_id", "path", "format"]}},
                }, "required": ["ki", "name", "source", "purpose"]},
            },
            {
                "name": "run_project_data_tool",
                "description": (
                    "Run the exact approved project-local data reader/converter/check with a signed receipt. "
                    "Use the existing plan's project_data_tool invocation; omit arguments/cwd/timeout to use "
                    "its reviewed values. Different source or invocation requires request_replan and review. "
                    "Inputs are read-only; write fresh outputs/ or artifacts/ files. SQLite uses a file URI "
                    "with mode=ro, uri=True and PRAGMA query_only=ON. No model/native execution or network."),
                "input_schema": {"type": "object", "additionalProperties": False, "properties": {
                    "ki": {"type": "string"}, "tool_path": {"type": "string"}, "plan_step_id": {"type": "string"},
                    "arguments": {"type": "array", "items": {"type": "string"}}, "cwd": {"type": "string"},
                    "timeout_seconds": {"type": "integer", "minimum": 1, "maximum": 600},
                }, "required": ["ki", "tool_path", "plan_step_id"]},
            },
            {
                "name": "write_calibration_adapter",
                "description": (
                    "Planning only. Prepare a selected KI's project calibration contract and "
                    "Python runner for review. Writes only calibration/kis/<KI>/calibration.yaml "
                    "and tools/calib_run.py; executes nothing. The contract must invoke the "
                    "Python interpreter followed by {ki_path}/tools/calib_run.py. Use the real "
                    "model KI, explicit parameter bounds, observation provenance and independent "
                    "holdout. Then submit a kind=calibrate plan step for approval."),
                "input_schema": {"type": "object", "additionalProperties": False, "properties": {
                    "ki": {"type": "string", "description": "One of this project's selected KIs."},
                    "contract": {"type": "object", "description": "The calibration.yaml contract as an object."},
                    "runner_source": {"type": "string", "description": "Full Python source of tools/calib_run.py."},
                }, "required": ["ki", "contract", "runner_source"]},
            },
            {
                "name": "run_calibration",
                "description": (
                    "Run this KI's project calibration adapter through GeoForge's "
                    "bundled calibration engine. numpy, SPOTPY, and pymoo run "
                    "inside the app, not the user's system Python. Use only after "
                    "the real model, observations, adapter, and holdout definition "
                    "are ready. The full report and engine log are saved in the "
                    "chat project's calibration/runs directory. Approval requires kind=calibrate, "
                    "tool=the absolute project adapter runner path, and calibration={algorithm, "
                    "budget, seed, determining_metric, obs_shape_by_var}; the host fills bound hashes."
                ),
                "input_schema": {"type": "object", "properties": {
                    "obs_shape_by_var": {
                        "type": "object",
                        "additionalProperties": {"type": "string"},
                        "description": (
                            "Map every calibration target variable exactly as named "
                            "in calibration.yaml to its dag observation shape."
                        ),
                    },
                    "algorithm": {"type": "string", "enum": [
                        "dds", "sceua", "dream", "nsga2", "nsga3", "moead"]},
                    "budget": {"type": "integer", "minimum": 1, "maximum": 10000},
                    "seed": {"type": "integer", "minimum": 0, "maximum": 4294967295},
                    "determining_metric": {"type": "string"},
                    "plan_step_id": {"type": "string", "description":
                        "The approved kind=calibrate step, bound to this project's adapter, "
                        "contract, algorithm, budget, seed, target shapes and metric."},
                }, "required": ["obs_shape_by_var"]},
            },
            {
                "name": "create_project_plot",
                "description": (
                    "Create a safe line, scatter, or bar plot in this chat's "
                    "artifacts folder. Use a relevant plotting/visualization skill "
                    "to choose an honest chart, then call this tool when the direct "
                    "API has no plotting runtime. GeoForge displays the SVG inline. "
                    "For a project CSV, prefer source_path plus x_column/y_column "
                    "instead of copying every data point through the model. Blank CSV values "
                    "remain gaps on their original dates; the host records source provenance."
                ),
                "input_schema": {"type": "object", "properties": {
                    "output_path": {"type": "string",
                                    "description": "relative .svg path below artifacts/"},
                    "kind": {"type": "string", "enum": ["line", "scatter", "bar"]},
                    "title": {"type": "string"},
                    "x_label": {"type": "string"},
                    "y_label": {"type": "string"},
                    "y2_label": {"type": "string",
                                 "description": "optional right-axis label"},
                    "source_path": {"type": "string",
                                    "description": "optional relative .csv file in this chat project"},
                    "x_column": {"type": "string",
                                 "description": "CSV column used for the x axis"},
                    "series": {"type": "array", "items": {"type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "x": {"type": "array", "items": {}},
                            "y": {"type": "array", "items": {"type": ["number", "null"]}},
                            "y_column": {"type": "string",
                                         "description": "CSV column used for this series"},
                            "axis": {"type": "string", "enum": ["left", "right"],
                                     "description": "use right when units or scale differ from the main series"},
                        }, "anyOf": [{"required": ["y"]}, {"required": ["y_column"]}]}},
                }, "required": ["output_path", "series"]},
            },
            {
                "name": "publish_project_view",
                "description": (
                    "Publish or update this chat's safe dynamic Project View after "
                    "creating real artifacts. GeoForge renders the declared metrics, "
                    "images, animations, maps, CSV tables, files, and 3D-model "
                    "previews; it never executes model-written HTML or JavaScript. "
                    "Media paths must name existing files below artifacts/, or existing raster images, CSV or videos below outputs/. "
                    "A kind=file panel may directly link an existing outputs/**/*.json "
                    "report at its original path. Never substitute a chart for a report "
                    "or copy report bytes merely to publish a link. A file link or "
                    "receipt binding does not establish scientific validation."
                ),
                "input_schema": {"type": "object", "properties": {
                    "version": {"type": "integer", "enum": [1]},
                    "title": {"type": "string"},
                    "summary": {"type": "string"},
                    "layout": {"type": "string", "enum": ["grid", "single"]},
                    "skills": {"type": "array", "items": {"type": "string"}},
                    "kis": {"type": "array", "items": {"type": "string"}},
                    "panels": {"type": "array", "maxItems": 24, "items": {
                        "type": "object", "properties": {
                            "id": {"type": "string"},
                            "kind": {"type": "string", "enum": [
                                "metric", "image", "animation", "map", "table",
                                "file", "model3d"]},
                            "title": {"type": "string"},
                            "caption": {"type": "string"},
                            "status": {"type": "string"},
                            "value": {},
                            "unit": {"type": "string"},
                            "path": {"type": "string"},
                            "renderer": {"type": "string"},
                        }, "required": ["kind", "title"]}},
                }, "required": ["title", "panels"]},
            },
            {
                "name": "request_user_action",
                "description": (
                    "Pause project preparation and show one concrete action to the "
                    "user. During planning, ask ONE unresolved decision at a time, "
                    "including a critical parameter set or data-source choice. Offer "
                    "the KI-supported default with its evidence and allow a custom answer. "
                    "Do not re-ask settled choices or ask about every low-level default. "
                    "Also use for protected downloads, licence/login, or system permission."
                ),
                "input_schema": {"type": "object", "properties": {
                    "kind": {"type": "string", "enum": [
                        "download", "licence", "login", "permission", "choice", "other"]},
                    "title": {"type": "string"},
                    "message": {"type": "string"},
                    "options": {"type": "array", "items": {
                        "type": "object", "properties": {
                            "id": {"type": "string"},
                            "label": {"type": "string"},
                            "description": {"type": "string"},
                            "response": {"type": "string",
                                         "description": "exact answer sent back to the agent when selected"},
                        }, "required": ["label"]}},
                    "allow_note": {"type": "boolean"},
                    "url": {"type": "string"},
                    "expected_path": {"type": "string"},
                    "command": {"type": "string"},
                    "resume_hint": {"type": "string"},
                }, "required": ["kind", "title", "message"]},
            },
        ]
    if project_mode or setup_mode:
        tools.append({
            "name": "report_project_progress",
            "description": (
                "Update GeoForge's small project-status display at a meaningful "
                "transition. Report only work actually reached. This records use "
                "of the general KI; it does not create an adaptive KI harness. "
                "A progress report does not pause setup: first use request_user_action "
                "to persist the concrete action when human help is required."
            ),
            "input_schema": {"type": "object", "properties": {
                "stage": {"type": "string", "enum": [
                    "understanding", "choosing_ki", "software", "researching",
                    "preparing", "validating", "running", "results"]},
                "status": {"type": "string", "enum": [
                    "idle", "working", "waiting_for_user", "complete", "failed"]},
                "goal": {"type": "string", "description": (
                    "The current modelling goal. Include this only when the user "
                    "has materially replaced or refined the scientific case; do "
                    "not replace it for a simple continue/retry message."
                )},
                "summary": {"type": "string"},
                "selected_kis": {"type": "array", "items": {"type": "string"}},
                "intake": {"type": "object", "description": (
                    "Structured task understanding. GeoForge validates the KI names and will "
                    "enter planning only when ready_for_planning is true."
                ), "properties": {
                    "ready_for_planning": {"type": "boolean"},
                    "understanding": {"type": "string"},
                    "study_area": {"type": "string"},
                    "period": {"type": "string"},
                    "process": {"type": "string"},
                    "scenario": {"type": "string"},
                    "requested_outputs": {"type": "array", "items": {"type": "string"}},
                    "missing": {"type": "array", "items": {"type": "string"}},
                }, "required": ["ready_for_planning", "understanding", "missing"]},
            }, "required": ["stage", "status", "summary"]},
        })
    if setup_mode:
        tools += [
            {
                "name": "propose_lock",
                "description": (
                    "Repair mode only. Submit a complete installation lock (YAML) for this KI "
                    "on this host. GeoForge validates and lints it, proves it from an empty "
                    "prefix with its deterministic runner, records the proof with a host receipt "
                    "and installs from it. The result says proven, or exactly why not; fix the "
                    "lock and submit again. This is the only way software gets installed in repair mode."
                ),
                "input_schema": {"type": "object", "additionalProperties": False,
                    "properties": {"lock_yaml": {"type": "string", "minLength": 1, "maxLength": 262144}},
                    "required": ["lock_yaml"]},
            },
            {
                "name": "inspect_download",
                "description": (
                    "Repair mode only. GeoForge downloads one https URL once into the workspace "
                    "lock cache and returns its sha256, size, kind and archive member list, so a "
                    "lock can pin exactly those bytes. Nothing is extracted or executed."
                ),
                "input_schema": {"type": "object", "additionalProperties": False,
                    "properties": {"url": {"type": "string", "minLength": 9, "maxLength": 2000}},
                    "required": ["url"]},
            },
            {
                "name": "request_ki_repair",
                "description": (
                    "Hand a demonstrated KI portability/preflight defect to the host's "
                    "bounded KDT repair workflow. Describe the evidence, then end this "
                    "turn when queued: the host runs three independent reviews, verifies "
                    "a supported repair, adopts it and reruns preflight after your tools "
                    "stop. Never edit active KI files or request another permission. "
                    "Unsupported repairs remain blocked with a concrete explanation."
                ),
                "input_schema": {"type": "object", "additionalProperties": False,
                    "properties": {"issue": {"type": "string", "minLength": 1,
                                               "maxLength": 2000}},
                    "required": ["issue"]},
            },
            {
                "name": "prepare_python_runtime",
                "description": (
                    "Ask GeoForge to prepare a supported CPython version for "
                    "this active fresh setup, retaining its bound interpreter path. "
                    "Use this when the KI or dependency rejects the current Python "
                    "version. For a minor version the host resolves and records the latest "
                    "stable official patch; an exact patch can also be supplied. "
                    "The host verifies the official distribution. "
                    "This does not install model packages, approve KI edits, or verify setup."
                ),
                "input_schema": {"type": "object", "additionalProperties": False,
                    "properties": {"version": {"type": "string",
                        "pattern": "^3\\.[0-9]{1,2}(?:\\.[0-9]{1,3})?$",
                        "description": "CPython minor or exact release, e.g. 3.12 or 3.12.9"}},
                    "required": ["version"]},
            },
            {
                "name": "run_builtin_setup",
                "description": (
                    "Run GeoForge's bundled setup recipe and return its full step "
                    "report. Use it as a fast first attempt, then diagnose and repair "
                    "the first real failure instead of stopping."
                ),
                "input_schema": {"type": "object", "properties": {}},
            },
            {
                "name": "list_work_files",
                "description": ("List files in the writable model setup workspace. With `pattern`, "
                                "only files whose name or path matches."),
                "input_schema": {"type": "object", "properties": {
                    "subdir": {"type": "string", "description": "relative workspace path"},
                    "pattern": {"type": "string",
                                "description": "plain words, or a path pattern with * ? / (** crosses folders)"},
                }},
            },
            {
                "name": "read_work_file",
                "description": (
                    "Read a text file from the writable setup workspace. Use "
                    "start_line/line_count to page through large build files. Pages report "
                    "their actual range, EOF and next_start_line; offset is unsupported. "
                    "PDFs and binary files cannot be read as text."
                ),
                "input_schema": {"type": "object", "additionalProperties": False, "properties": {
                    "path": {"type": "string"},
                    "start_line": {"type": "integer", "minimum": 1},
                    "line_count": {"type": "integer", "minimum": 1,
                                   "maximum": 2000},
                }, "required": ["path"]},
            },
            {
                "name": "write_work_file",
                "description": (
                    "Write a small text file inside the model setup workspace. "
                    "Use this to repair build files or configuration, not to replace "
                    "the scientific model with a surrogate."
                ),
                "input_schema": {"type": "object", "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                }, "required": ["path", "content"]},
            },
            {
                "name": "replace_work_text",
                "description": (
                    "Apply one exact, bounded text replacement inside an "
                    "existing setup-workspace file. Use this for a small "
                    "source/build portability patch when rewriting the whole "
                    "file would be unsafe. The old text must match exactly "
                    "apart from LF/CRLF line endings; replacement lines keep the matched file's newline style."
                ),
                "input_schema": {"type": "object", "properties": {
                    "path": {"type": "string"},
                    "old": {"type": "string", "minLength": 1},
                    "new": {"type": "string"},
                    "expected_count": {"type": "integer", "minimum": 1,
                                       "maximum": 20},
                }, "required": ["path", "old", "new"]},
            },
            {
                "name": "run_setup_command",
                "description": (
                    "Run one non-shell command inside the model workspace and return "
                    "stdout, stderr, and its exit code. The executable, working "
                    "directory, and explicit path arguments are checked against a "
                    "build-tool/workspace allowlist; sudo, inline Python, credentials, "
                    "and system package installation are intentionally unavailable. "
                    "env.PATH may contain workspace-local toolchain directories; "
                    "GeoForge validates and prepends them to the inherited PATH."
                ),
                "input_schema": {"type": "object", "properties": {
                    "argv": {"type": "array", "items": {"type": "string"},
                             "description": "argument vector, e.g. [\"cmake\",\"-S\",\".\",\"-B\",\"build\"]"},
                    "cwd": {"type": "string", "description": "relative workspace directory"},
                    "timeout_seconds": {"type": "integer", "minimum": 1, "maximum": 3600},
                    "env": {"type": "object", "additionalProperties": {"type": "string"}},
                }, "required": ["argv"]},
            },
            *([{
                "name": "publish_setup_output",
                "description": (
                    "Copy a completed generated output or run directory from the "
                    "model setup workspace into this chat project. Use this after "
                    "a successful setup-mode simulation so full binary/text results "
                    "are preserved in the session without rerunning or encoding them "
                    "through chat."
                ),
                "input_schema": {"type": "object", "properties": {
                    "source": {"type": "string",
                               "description": "relative path below outputs/, runs/, or data/ in the setup workspace"},
                    "destination": {"type": "string",
                                    "description": "relative path below inputs/, runs/, outputs/, artifacts/, or references/ in the chat project"},
                }, "required": ["source", "destination"]},
            }] if project_mode else []),
            {
                "name": "request_user_action",
                "description": (
                    "Pause setup and put one concrete human action on GeoForge's "
                    "Setup page. Use only for a licence, protected download, login, "
                    "system privilege, or scientific choice you cannot resolve."
                ),
                "input_schema": {"type": "object", "properties": {
                    "kind": {"type": "string", "enum": [
                        "download", "licence", "login", "permission", "choice", "other"]},
                    "title": {"type": "string"},
                    "message": {"type": "string"},
                    "options": {"type": "array", "maxItems": 8, "items": {
                        "type": "object", "properties": {
                            "id": {"type": "string"},
                            "label": {"type": "string"},
                            "description": {"type": "string"},
                            "response": {"type": "string",
                                         "description": "exact answer sent back to the agent when selected"},
                        }, "required": ["label"]}},
                    "allow_note": {"type": "boolean"},
                    "url": {"type": "string"},
                    "expected_path": {"type": "string"},
                    "command": {"type": "string"},
                    "resume_hint": {"type": "string"},
                }, "required": ["kind", "title", "message"]},
            },
        ]
    if project_mode:
        tools += [
            {
                "name": "search_catalogue",
                "description": (
                    "Search the GeoForge Database catalogue (local copy, no credentials). Filter by "
                    "keywords, bbox, period, variable, category or delivery. Pass parent_id to list the "
                    "real delivery children of a split product instead of a keyword search. Results are "
                    "metadata: 'served' downloads after approval, 'manual' is handed to the user after "
                    "approval (a normal path, never a dead end). Record the exact dataset id in the plan."
                ),
                "input_schema": {"type": "object", "properties": {
                    "query": {"type": "string", "description": "keywords, variable, place, or dataset id"},
                    "bbox": {"type": "string", "description": "min_lon,min_lat,max_lon,max_lat (WGS84)"},
                    "start": {"type": "string", "description": "YYYY-MM-DD"},
                    "end": {"type": "string", "description": "YYYY-MM-DD"},
                    "variable": {"type": "string", "description": "comma-separated variable names, e.g. prec,temp"},
                    "category": {"type": "string", "description": "forcing, gauge, gridded, static_dataset, ..."},
                    "delivery": {"type": "string", "enum": ["served", "manual"]},
                    "parent_id": {"type": "string", "description": "split product to resolve into children; combine with variable/start/end/time_step/bbox"},
                    "time_step": {"type": "string", "enum": ["daily", "3hr"]},
                    "offset": {"type": "integer", "minimum": 0},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 100},
                }},
            },
            {
                "name": "describe_dataset",
                "description": (
                    "Read the live source-file schema of one catalogue dataset: exact variable names, "
                    "units, dimensions, member files, versions. Call it before estimate_clip; use the "
                    "returned names, not catalogue labels. Read-only; proves nothing about data values."
                ),
                "input_schema": {"type": "object", "properties": {
                    "dataset_id": {"type": "string"},
                }, "required": ["dataset_id"]},
            },
            {
                "name": "estimate_clip",
                "description": (
                    "Read-only estimate of a server-side clip: output bytes, parts, grid, versions. "
                    "Use exact source names from describe_dataset; an empty variables list means the "
                    "whole file. Creates no job and no download. Put the returned acquisition_id on the "
                    "matching data-inventory item in write_plan; the user approves it with the plan."
                ),
                "input_schema": {"type": "object", "properties": {
                    "dataset_id": {"type": "string"},
                    "bbox": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4},
                    "variables": {"type": "array", "items": {"type": "string"}},
                    "start": {"type": "string"}, "end": {"type": "string"},
                }, "required": ["dataset_id", "bbox"], "additionalProperties": False},
            },
            {
                "name": "estimate_preparation",
                "description": (
                    "Inspect a read-only server plan to prepare inputs for a specific model KI step. "
                    "State the source, output mode, site/grid and exact dates explicitly. Review native "
                    "cadence, transforms, outputs and blockers. This creates no job or download and "
                    "does not establish input readiness. Its preparation_id is an estimate reference, "
                    "not an acquisition_id for write_plan. Never silently fall back to raw data."
                ),
                "input_schema": {"type": "object", "properties": {
                    "model": {"type": "string", "enum": ["shaw", "crhm", "vic"]},
                    "ki_step": {"type": "string"}, "ki_version": {"type": "string"},
                    "source": {"type": "string", "enum": ["cmfd", "nasa_power", "mswx"]},
                    "mode": {"type": "string", "enum": ["daily", "hourly", "3-hourly"]},
                    "lat": {"type": "number"}, "lon": {"type": "number"},
                    "bbox": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4},
                    "grid_res": {"type": "number"},
                    "start": {"type": "string", "description": "YYYY-MM-DD, inclusive"},
                    "end": {"type": "string", "description": "YYYY-MM-DD, inclusive"},
                    "utc_offset": {"type": "integer"},
                }, "required": ["model", "source", "mode", "start", "end"], "additionalProperties": False},
            },
            {
                "name": "request_replan",
                "description": (
                    "EXECUTING only. Use when the approved plan cannot be carried out as written "
                    "(a tool needs a different input, a data source is unusable, a step or "
                    "scientific choice must change). GeoForge moves the project to REPLAN_REQUIRED, "
                    "revokes the approval, and makes write_plan available immediately, so you "
                    "write the corrected plan in this same turn. Completed phases require the user's "
                    "Plan next phase action in Project status. Read-only follow-ups cannot replan. "
                    "Do not improvise around the plan."
                ),
                "input_schema": {"type": "object", "properties": {
                    "reason": {"type": "string", "description": "one sentence: what must change and why"},
                }, "required": ["reason"]},
            },
            {
                "name": "write_plan",
                "description": (
                    "PLANNING or REPLAN_REQUIRED. Write runs/plan.json and runs/data-inventory.json (the "
                    "schemas are in your instructions). GeoForge validates them; errors come "
                    "back and nothing is written until they pass. No downloads, no inputs, no "
                    "model runs happen in planning — the user approves the plan first. If the "
                    "two documents together are large, send them in two calls: first only "
                    "plan, then only data_inventory; GeoForge combines these two complete documents. "
                    "Each supplied document replaces its previous version. An inventory must include "
                    "its entire items array: splitting items across calls does NOT append or merge them. "
                    "A declared native model step needing prompt answers may include stdin:{text:string} "
                    "with explicit command argv and cwd: at most 4096 UTF-8 bytes, one numeric/yes-no "
                    "answer or inventoried input filename relative to cwd per nonempty line. "
                    "No shell text, absolute/traversing paths or placeholders. Exact inventoried filenames may contain spaces. "
                    "Line endings are exact; no newline is added. Python/data/calibration steps cannot use stdin."
                ),
                "input_schema": {"type": "object", "properties": _planning_document_schemas()},
            },
            {
                "name": "describe_download_target",
                "description": "Read-only planning resolver: no network, file writes or approval. "
                    "Return the exact future public-file path and inventory fields. Use one item per file; "
                    "acceptable_sources are alternatives. Explicit filename is optional; redirects do not rename it.",
                "input_schema": {"type": "object", "additionalProperties": False, "properties": {
                    "url": {"type": "string"}, "item_id": {"type": "string"},
                    "filename": {"type": "string"}}, "required": ["url", "item_id"]},
            },
            {
                "name": "fetch_data",
                "description": (
                    "EXECUTING only. Download one public http(s) file into inputs/raw/<item_id>/ "
                    "and write a signed download receipt (URL, status, sha256). Use it for every "
                    "download the approved data inventory calls for; a download made any other "
                    "way has no receipt and cannot count. For explicit public download steps, "
                    "URL and filename must match the approved single-file inventory binding. "
                    "Query describe_download_target while planning; use separate items for required files."
                ),
                "input_schema": {"type": "object", "properties": {
                    "url": {"type": "string"},
                    "item_id": {"type": "string", "description": "the data-inventory item id"},
                    "filename": {"type": "string"},
                    "plan_step_id": {"type": "string"},
                }, "required": ["url", "item_id"]},
            },
        ]
    # Combined installation + project turns intentionally expose both tool
    # families.  A shared operation such as request_user_action must still be
    # declared only once; the later (setup-aware) definition wins.
    out = list({tool["name"]: tool for tool in tools}.values())
    if installation_only:
        forbidden = {
            "run_preflight", "run_ki_tool", "run_calibration", "write_calibration_adapter",
            "write_project_data_tool", "run_project_data_tool",
            "create_project_plot", "publish_project_view", "fetch_data",
            "publish_setup_output",
        }
        out = [tool for tool in out if tool["name"] not in forbidden]
    if flow is not None:
        allowed = flow.api_tools()
        out = [t for t in out if t["name"] in allowed]
        for tool in out:
            if tool["name"] == "report_project_progress":
                # under the flow the stage is GeoForge's; the agent reports status/summary only
                schema = json.loads(json.dumps(tool["input_schema"]))
                schema["properties"].pop("stage", None)
                schema["required"] = [k for k in schema.get("required", []) if k != "stage"] or ["status", "summary"]
                tool["input_schema"] = schema
                tool["description"] = ("Update GeoForge's project-status display (status + summary; the stage "
                                       "is tracked by GeoForge from the plan, approval and receipts). Report "
                                       "selected_kis when you choose a model.")
    return out


class ToolError(Exception):
    pass


def _safe_relative_file_listing(base: Path, root: Path, limit: int,
                                exclude=None) -> list[str]:
    """List a large agent workspace without failing on one transient path.

    Scientific source trees contain deep generated directories, junctions and
    occasionally paths another build process removes while the agent is
    inspecting them. ``Path.rglob`` aborts the entire tool call on any such
    Windows ``FileNotFoundError``. A directory-listing aid is diagnostic only,
    so skip the unreadable entry and return the bounded evidence collected.
    """
    names: list[str] = []
    for directory, dirs, files in os.walk(
            base, topdown=True, onerror=lambda _error: None,
            followlinks=False):
        dirs.sort()
        for filename in sorted(files):
            path = Path(directory) / filename
            try:
                if exclude is not None and exclude(path):
                    continue
                names.append(path.relative_to(root).as_posix())
            except (OSError, ValueError):
                continue
            if len(names) >= limit:
                return sorted(names)
    return sorted(names)


# --- KI file listing and finding (from the GeoForge web agent, 2026-11-05) -----
#
# Shaped like the file tools of Gemini CLI / Qwen Code: one folder at a time,
# a name-pattern search, hidden and backup files left out (counted in a listing),
# and the real names when a folder or file does not exist. Everything stays
# read-only and inside the KI: every path goes through ``_ki_scoped`` in
# execute_tool, and a pattern is only matched against names found under it.
# Walks never enter a folder link or a Windows junction (checked through the
# reparse tag, which Python 3.11 has; os.path.isjunction is 3.12+).

_KI_KEY_FILES = ("SKILL.md", "dag.yaml")
_KI_LIST_CAP = 400       # entries shown by one folder listing
_KI_FIND_CAP = 200       # matches shown by one pattern search
_KI_WALK_CAP = 50_000    # files and folders looked at by one walk (a KI is far smaller)
_KI_COUNT_CAP = 10_000   # files counted inside one sub-folder
_KI_COUNT_BUDGET = 50_000  # files counted by one whole listing
_KI_HINT_CAP = 40        # names shown in one hint line
_KI_MAX_STARS = 16       # single * in one pattern
_KI_MATCH_MAX_LEN = 512  # longer KI paths are not matched by a path pattern (Windows paths stop at 260)
_KI_FIND_SECONDS = 5.0   # one call (walks, matching, hints) stops after this long and says so
_KI_DIFFLIB_NAMES = 2_000  # names scored for "close spelling" (the costly hint)
_KI_DIFFLIB_STEP = 100   # names scored between two looks at the clock
_KI_MATCH_GRACE = 1.0    # seconds to match paths already walked when the budget ran out
_KI_BACKUP_RE = re.compile(r"\.(?:bak|orig|backup)(?:$|[._\-~0-9])|~$", re.IGNORECASE)
_IO_REPARSE_TAG_MOUNT_POINT = 0xA0000003   # a Windows junction


class _KiView:
    """How paths and suggested calls are written back to the model.

    ``prefix`` goes in front of every KI path (intake: the catalogue name, e.g. ``Demo/``);
    ``ki`` is added to every suggested call (a chat with several selected KIs), so a hint
    followed word for word reaches the same KI."""

    def __init__(self, prefix: str = "", ki: str = ""):
        self.prefix = prefix
        self.ki = ki

    def p(self, rel: str) -> str:
        return self.prefix + rel

    def call(self, tool: str, **kw: str) -> str:
        """A call the model can copy: values quoted as JSON strings (a quote or a backslash in a
        name cannot break it); in intake a name search gets the KI's own folder as subdir."""
        if self.prefix and tool == "list_ki_files" and "subdir" not in kw:
            kw = {"subdir": self.prefix.rstrip("/"), **kw}
        if self.ki:
            kw["ki"] = self.ki
        return f"{tool}(" + ", ".join(f"{k}={json.dumps(v, ensure_ascii=False)}"
                                      for k, v in kw.items()) + ")"


_KI_PLAIN_VIEW = _KiView()


def _ki_hidden_name(name: str) -> bool:
    """A dot name, a Python cache, or a backup copy (``SKILL.md.bak.2026...``, ``x.orig``)."""
    return (name.startswith(".") or name == "__pycache__" or name.endswith((".pyc", ".pyo"))
            or bool(_KI_BACKUP_RE.search(name)))


def _ki_stat_is_link(info) -> bool:
    """A symlink, or a Windows junction, from an lstat result."""
    return (stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_reparse_tag", 0) == _IO_REPARSE_TAG_MOUNT_POINT)


def _ki_is_link(path) -> bool:
    """A symlink or a Windows junction (os.walk and scandir report a junction as a plain folder).
    An entry that cannot be looked at counts as a link, so it is never walked into."""
    try:
        return _ki_stat_is_link(os.lstat(path))
    except OSError:
        return True


def _ki_entry_kind(e) -> str:
    """'dir', 'link' (a folder link or junction), or 'file' for one scandir entry."""
    try:
        info = os.lstat(e.path)
    except OSError:   # gone or no rights: shown as such, never walked
        return "unreadable"
    if _ki_stat_is_link(info):
        try:
            return "link" if (stat.S_ISDIR(info.st_mode) or e.is_dir()) else "file"
        except OSError:  # a link loop: show it as a plain entry
            return "file"
    return "dir" if stat.S_ISDIR(info.st_mode) else "file"


def _ki_rel(p: Path, ki_root: Path) -> str:
    return p.relative_to(ki_root).as_posix()


_ki_now = time.monotonic   # the one clock of the KI file tools (tests replace it)
#: the deadline of the KI file tool call in progress, set when execute_tool starts (before the KI
#: roots are resolved), so the whole call shares one budget
_KI_CALL_DEADLINE: "contextvars.ContextVar[float | None]" = contextvars.ContextVar(
    "geoforge_ki_call_deadline", default=None)


def _ki_deadline(deadline: float | None) -> float:
    """The call's deadline: the one given by the tool call, else a fresh _KI_FIND_SECONDS."""
    return deadline if deadline is not None else _ki_now() + _KI_FIND_SECONDS


def _ki_out_of_time(deadline: float | None) -> bool:
    return deadline is not None and _ki_now() > deadline


def _ki_walk(base: Path, ki_root: Path, *, hidden: bool, deadline: float | None = None):
    """``(files, folders, cut)`` under ``base`` as KI-relative paths, sorted, without entering
    folder links or junctions. ``hidden=False`` skips hidden folders and files (hidden relative
    to ``base``, so a hidden folder named as ``base`` is walked). ``cut`` = stopped at
    _KI_WALK_CAP entries (files and folders both count, so empty folders cannot run on) or at
    ``deadline``."""
    files: list[str] = []
    folders: list[str] = []
    if _ki_out_of_time(deadline):   # never start a walk after the budget
        return files, folders, True
    # A KI tree can hold folders another process removes mid-walk, junctions and
    # unreadable entries (Windows): skip those and keep the evidence collected.
    # Links and junctions are taken out of ``dirs`` below (lstat + reparse tag), and each folder is
    # checked again once it has been read, so a folder swapped for a link in between is not used
    # (review r8). os.walk's own islink look adds nothing to that and runs with no clock check
    # (Python 3.12+), so followlinks=True (review r9). Only the folder itself is checked again: a
    # parent swapped by a hostile process at the right moment can still show names from outside
    # (never contents: every read is resolved and kept inside the KI); closing that needs dir_fd,
    # which Windows lacks. The start folder is checked again like the others (codex r10).
    for top, dirs, names in os.walk(base, onerror=lambda _error: None, followlinks=True):
        top_p = Path(top)
        # every folder, the start folder too (codex r10): it may have been swapped since it was resolved
        if _ki_out_of_time(deadline) or _ki_is_link(top_p):
            if _ki_out_of_time(deadline):     # read but not checked again in time: not used
                return files, folders, True
            dirs[:] = []
            continue
        dirs.sort()
        if not hidden:
            dirs[:] = [d for d in dirs if not _ki_hidden_name(d)]
        kept = []
        for d in dirs:   # one look per sub-folder; none after the budget (those are not walked)
            if _ki_out_of_time(deadline):
                break
            if not _ki_is_link(top_p / d):
                kept.append(d)
        timed_out = len(kept) < len(dirs) and _ki_out_of_time(deadline)
        dirs[:] = kept
        try:
            new = [_ki_rel(top_p / d, ki_root) + "/" for d in dirs]
        except ValueError:
            continue
        room = _KI_WALK_CAP - len(files) - len(folders)
        folders += new[:max(0, room)]
        if len(new) >= room:
            return files, folders, True
        for f in sorted(names):   # this folder is read already: keep its files, then look at the clock
            if not hidden and _ki_hidden_name(f):
                continue
            try:
                files.append(_ki_rel(top_p / f, ki_root))
            except ValueError:
                continue
            if len(files) + len(folders) >= _KI_WALK_CAP:
                return files, folders, True
        if timed_out or _ki_out_of_time(deadline):
            return files, folders, True
    return files, folders, False


def _ki_count_files(folder: Path, budget: list[int], deadline: float | None = None) -> str:
    """Visible files under ``folder``, at most _KI_COUNT_CAP, taken from the listing's shared
    ``budget`` (one item list, so many big sub-folders cannot make one listing slow)."""
    n = 0
    if _ki_out_of_time(deadline):   # never start a count after the budget
        return "not counted"
    # links are taken out of ``dirs`` here, and each read folder is checked again (see _ki_walk)
    for top, dirs, files in os.walk(folder, onerror=lambda _error: None, followlinks=True):
        if _ki_out_of_time(deadline):
            return f"{n}+ files"
        if _ki_is_link(top):   # every folder, the start folder too (codex r10)
            dirs[:] = []
            continue
        kept = []
        for d in dirs:   # one look per sub-folder, none after the budget
            if _ki_out_of_time(deadline):
                dirs[:] = []
                return f"{n}+ files"
            if not _ki_hidden_name(d) and not _ki_is_link(Path(top) / d):
                kept.append(d)
        dirs[:] = kept
        k = sum(1 for f in files if not _ki_hidden_name(f))
        n += k
        budget[0] -= k + 1   # a folder costs one too, so many empty folders stay cheap
        if n >= _KI_COUNT_CAP:
            return f"{_KI_COUNT_CAP}+ files"
        if budget[0] <= 0 or _ki_out_of_time(deadline):
            return f"{n}+ files"
    return "1 file" if n == 1 else f"{n} files"


def _ki_list_folder(base: Path, ki_root: Path, view: _KiView = _KI_PLAIN_VIEW,
                    deadline: float | None = None) -> str:
    """One folder, KI-relative paths: key files, then sub-folders (with file counts), then files.
    Counting stops at the call's deadline; folders after that say "not counted"."""
    deadline = _ki_deadline(deadline)
    rel = "" if base == ki_root else _ki_rel(base, ki_root) + "/"
    prefix = view.p(rel)
    key, dirs, links, files, hidden = [], [], [], [], []
    if _ki_out_of_time(deadline):   # never start the folder read after the budget
        return (f"Folder: {prefix or 'the top of the KI'}  (not read: the time for this call ran out; "
                "list it again)")
    with os.scandir(base) as it:
        entries = sorted(it, key=lambda e: e.name)
    unchecked = 0
    for e in entries:
        if _ki_out_of_time(deadline):   # no more per-entry looks after the budget; names still sorted
            unchecked += 1
            if _ki_hidden_name(e.name):
                hidden.append(e.name + "  (not checked)")
            elif e.name in _KI_KEY_FILES:
                key.append(e.name)
            else:
                files.append(e.name + "  (not checked)")
            continue
        kind = _ki_entry_kind(e)
        if _ki_hidden_name(e.name):
            hidden.append(e.name + ("/" if kind in ("dir", "link") else ""))
        elif kind == "dir":
            dirs.append(e)
        elif kind == "link":
            links.append(e.name)
        elif kind == "unreadable":
            files.append(e.name + "  (cannot read)")
        elif e.name in _KI_KEY_FILES:
            key.append(e.name)
        else:
            files.append(e.name)
    key.sort(key=_KI_KEY_FILES.index)
    total = len(key) + len(dirs) + len(links) + len(files)
    room = max(0, _KI_LIST_CAP - len(key))
    budget = [_KI_COUNT_BUDGET]
    lines = [prefix + n for n in key]
    for d in dirs[:room]:   # only the folders that are shown get counted
        if budget[0] <= 0 or _ki_out_of_time(deadline):
            count = "not counted"
        elif os.access(d.path, os.R_OK | os.X_OK):
            count = _ki_count_files(Path(d.path), budget, deadline)
        else:
            count = "cannot read"
        lines.append(f"{prefix}{d.name}/  ({count})")
    lines += [f"{prefix}{n}/  (folder link)" for n in links]
    lines += [prefix + n for n in files]
    lines = lines[:_KI_LIST_CAP]
    where = prefix or "the top of the KI"
    out = [f"Folder: {where}  (folders end with /; read a file with "
           f"{view.call('read_ki_file', path=view.p('...'))})"]
    out += lines
    if not total:
        out.append("(no files shown here)")
    if unchecked:
        out.append(f"({unchecked} {'entry was' if unchecked == 1 else 'entries were'} not checked in time: "
                   "list this folder again to see them)")
    if total > _KI_LIST_CAP:
        out.append(f"(showing {_KI_LIST_CAP} of {total} entries: use pattern=... to narrow it)")
    if hidden:
        sample = ", ".join(hidden[:5]) + (", ..." if len(hidden) > 5 else "")
        ex = next((h for h in hidden if h == ".kdt_runs/"), None) or next((h for h in hidden if h.endswith("/")), None)
        how = (", or list a hidden folder with "
               + view.call("list_ki_files", subdir=view.p(rel + ex.rstrip("/"))) if ex else "")
        out.append(f"({len(hidden)} hidden, cache or backup entries not shown: {sample}. Read one "
                   f"by name with read_ki_file{how}.)")
    return "\n".join(out)


def _ki_glob_regex(pattern: str) -> "re.Pattern[str]":
    """Glob to regex: ``*`` and ``?`` stay inside one name, ``**`` crosses folders, every other
    character (``[`` too) is literal. Case is ignored (models rarely get it right).

    Kept cheap for any allowed pattern (review r1/r2):
    - a run of wildcards with nothing between them counts as one (``*****`` = ``**``);
    - ``**`` may appear once, plus once more at the very end (``**/*.py``, ``docs/**``,
      ``.kdt_runs/**``); a trailing ``**`` always matches at once, so at most one ``**``
      can backtrack and one match costs at most about (path length)^2 steps;
    - a ``*`` followed by fixed text and then another ``*`` or ``**`` takes that text at its
      first place (an atomic group: same answer, because the next wildcard can take up what
      lies between); ``.`` matches every character (DOTALL), so ``**`` also covers a newline
      in a file name, as ``*`` does."""
    toks: list[tuple[str, str]] = []   # ("S", "") one *, ("D", "") **, ("DS", "") **/, ("L", regex)
    i, n = 0, len(pattern)
    while i < n:
        # read left to right exactly as the reviewed web version: "**/", then "**", then "*"
        if pattern.startswith("**/", i):
            toks.append(("DS", "")); i += 3
            continue
        if pattern.startswith("**", i):
            toks.append(("D", "")); i += 2
            continue
        c = pattern[i]
        if c == "*":
            toks.append(("S", "")); i += 1
            continue
        piece = "[^/]" if c == "?" else re.escape(c)
        if toks and toks[-1][0] == "L":
            toks[-1] = ("L", toks[-1][1] + piece)
        else:
            toks.append(("L", piece))
        i += 1
    # a run of wildcards with no text between: any ** in it -> one ** (it covers * and **/);
    # only * -> one *; only **/ -> one **/; **/ next to * stays as written (different meaning)
    merged: list[tuple[str, str]] = []
    k = 0
    while k < len(toks):
        if toks[k][0] == "L":
            merged.append(toks[k]); k += 1
            continue
        j = k
        while j < len(toks) and toks[j][0] != "L":
            j += 1
        kinds = {t[0] for t in toks[k:j]}
        if "D" in kinds:
            merged.append(("D", ""))
        elif kinds == {"S"}:
            merged.append(("S", ""))
        elif kinds == {"DS"}:
            merged.append(("DS", ""))
        else:
            merged += toks[k:j]
        k = j
    toks = merged
    trailing = 1 if toks and toks[-1][0] == "D" else 0
    if sum(1 for t in toks[:len(toks) - trailing] if t[0] in ("D", "DS")) > 1:
        raise ToolError("use ** only once in a pattern (plus once at the very end), e.g. "
                        "'**/*.py', 'docs/**' or '**/tests/**'; for more, search one folder with "
                        "subdir=... first")
    if sum(1 for t in toks if t[0] == "S") > _KI_MAX_STARS:
        raise ToolError(f"use * at most {_KI_MAX_STARS} times in one pattern")
    out, k = [], 0
    while k < len(toks):
        kind, text = toks[k]
        if (kind == "S" and k + 2 < len(toks) and toks[k + 1][0] == "L"
                and toks[k + 2][0] in ("S", "D")):
            out.append(f"(?>[^/]*?{toks[k + 1][1]})")
            k += 2
            continue
        out.append({"S": "[^/]*", "D": ".*", "DS": "(?:.*/)?"}.get(kind, text))
        k += 1
    try:
        return re.compile("".join(out) + r"\Z", re.IGNORECASE | re.DOTALL)
    except re.error as e:  # not reachable with the escaping above; never crash the turn
        raise ToolError(f"bad pattern {pattern!r}: {e}") from None


_KI_EXT_RE = re.compile(r"\.[a-z0-9]{1,6}\Z", re.IGNORECASE)


def _ki_pattern_wants_hidden(pat: str, words: list[str]) -> bool:
    """True when the pattern itself names a hidden part (``.kdt_runs/**``, ``SKILL.md.bak*``,
    ``*.pyc``, the word ``.kdt_runs``). ``*.py``, ``**`` and a file-type word like ``.py`` are not."""
    if words:
        return any(_ki_hidden_name(w) and (not _KI_EXT_RE.fullmatch(w) or _ki_hidden_name("x" + w))
                   for w in words)
    return any(_ki_hidden_name(seg.replace("*", "x").replace("?", "x"))
               or bool(_KI_BACKUP_RE.search(seg.rstrip("*?")))
               for seg in pat.split("/") if seg)


def _ki_clean_pattern(raw: str, force_path: bool = False) -> tuple[str, list[str], bool, bool]:
    """``(glob, words, by_name, plain_path)``. Plain words (no * ? and no "/"): every word must be in
    the file name (a file-type word like ``.py`` must end it). A "/" makes it a KI path; ``docs/`` is
    everything in docs; a plain path without * is completed in _ki_find."""
    pat = (raw or "").strip().replace("\\", "/")
    trailing = pat.endswith("/")
    if pat.startswith("/") or (len(pat) > 1 and pat[1] == ":" and pat[0].isalpha()
                               and (len(pat) == 2 or pat[2] == "/")):
        raise ToolError(f"absolute paths are not accepted: {raw}")
    segs = [s for s in pat.split("/") if s and s != "."]
    if ".." in segs:
        raise ToolError(f"path escapes the KI package: {raw}")
    if not segs:
        raise ToolError("pattern is empty; e.g. pattern='docs/s4_*' or 'weather' or '**/*.py'")
    pat = "/".join(segs) + ("/" if trailing else "")
    by_name = "/" not in pat and not force_path   # force_path: read from the folder, not by name
    has_glob = "*" in pat or "?" in pat
    if by_name and not has_glob:
        return "", pat.lower().split(), True, False
    if trailing:
        return pat.rstrip("/") + "/**", [], False, False
    return pat, [], by_name, not has_glob


def _ki_close_paths(wanted: str, rels: list[str], n: int = 5, deadline: float | None = None) -> list[str]:
    """Real KI paths near ``wanted``: same start, same name elsewhere, same name start; only when
    none of those exist, close spelling of the name (never of the whole path: shared folders
    make unrelated files look close). Stops as soon as ``n`` are found."""
    import difflib
    w = wanted.strip("/").lower()
    if not w:
        return []
    w_name = w.rsplit("/", 1)[-1]
    w_stem = w_name.split(".", 1)[0]
    w_base = w.rsplit(".", 1)[0] if "." in w_name else w
    picks: list[str] = []
    seen: set[str] = set()

    def add(rs):
        for r in rs:
            if len(picks) >= n:
                return
            if r not in seen:
                seen.add(r)
                picks.append(r)

    def name(r: str) -> str:
        return r.rstrip("/").rsplit("/", 1)[-1].lower()

    def whole(s: str, start: str) -> bool:  # "s1_x" starts with the whole "s1"; "s10" does not
        return s.startswith(start) and (len(s) == len(start)
                                        or (not s[len(start)].isalnum() and s[len(start)] != "/"))

    def starts(s: str, start: str) -> bool:  # a name start, never "every file in that folder"
        return s.startswith(start) and (len(s) == len(start) or s[len(start)] != "/")

    if len(w_stem) >= 2:
        add(r for r in rels if name(r) == w_name)
        add(r for r in rels if whole(r.lower(), w_base) and r.lower().rstrip("/") != w)
        add(r for r in rels if whole(name(r), w_stem))
        add(r for r in rels if starts(r.lower(), w_base) and r.lower().rstrip("/") != w)
        add(r for r in rels if name(r).startswith(w_stem))
    if len(w_stem) >= 4:
        add(r for r in rels if w_stem in name(r))
    if not picks and not _ki_out_of_time(deadline):
        # close spelling is the costly hint: at most _KI_DIFFLIB_NAMES distinct names, scored as
        # difflib.get_close_matches does (cutoff 0.75), with a look at the clock every few names
        names: dict[str, list[str]] = {}
        for r in rels:
            nm = name(r)
            if nm in names or len(names) < _KI_DIFFLIB_NAMES:
                names.setdefault(nm, []).append(r)
        sm = difflib.SequenceMatcher()
        sm.set_seq2(w_name)
        scored: list[tuple[float, str]] = []
        for i, x in enumerate(names):
            if i % _KI_DIFFLIB_STEP == 0 and _ki_out_of_time(deadline):
                break
            sm.set_seq1(x)
            if sm.real_quick_ratio() >= 0.75 and sm.quick_ratio() >= 0.75 and sm.ratio() >= 0.75:
                scored.append((sm.ratio(), x))
        for _score, m in sorted(scored, reverse=True)[:n]:
            add(names[m])
    return picks[:n]


def _ki_like_folders(word: str, folders: list[str], n: int = 8,
                     deadline: float | None = None) -> list[str]:
    """Folders whose name contains ``word``, or shares its first part (``s2_forcing`` -> ``s2_*``).
    Stops at ``n`` names or at the deadline."""
    w = word.strip("/").lower().rsplit("/", 1)[-1]
    head = w.split("_", 1)[0] + "_" if "_" in w and len(w.split("_", 1)[0]) >= 2 else ""
    if len(w) < 3:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for rule in ((lambda nm: w in nm), (lambda nm: bool(head) and nm.startswith(head))):
        for i, f in enumerate(folders):
            if len(out) >= n or (i % 1000 == 0 and _ki_out_of_time(deadline)):
                break
            if f not in seen and rule(f.rstrip("/").rsplit("/", 1)[-1].lower()):
                seen.add(f)
                out.append(f)
    return out


def _ki_word_in(w: str, name: str) -> bool:
    """``.py`` must end the name; ``.bak`` / ``.orig`` / ``.backup`` must be followed by the end or
    ``._-~``/a digit (as in ``_KI_BACKUP_RE``, so ``.bake`` is not a backup); other words anywhere."""
    if _KI_EXT_RE.fullmatch(w):
        if _KI_BACKUP_RE.search(w):
            return bool(re.search(re.escape(w) + r"(?:$|[._\-~0-9])", name))
        return name.endswith(w)
    return w in name


def _ki_join(names: list[str], cap: int = _KI_HINT_CAP) -> str:
    return ", ".join(names[:cap]) + (f", ... ({len(names) - cap} more)" if len(names) > cap else "")


def _ki_fixed_folder(pat: str, base: Path, deadline: float | None = None) -> Path | None:
    """The deepest real folder under ``base`` that the pattern's fixed start names (``tools`` in
    ``tools/s2_*/x.py``; any case; never a link), so a narrow search does not walk the whole KI.
    None when the pattern has no fixed folder or that folder does not exist."""
    segs = pat.split("/")[:-1]
    folder = base
    for seg in segs:
        if not seg or "*" in seg or "?" in seg:
            break
        if _ki_out_of_time(deadline):   # out of time: the walk from base stops at once too
            return None
        same_name = re.compile(re.escape(seg), re.IGNORECASE)   # the pattern's own case rule
        try:
            with os.scandir(folder) as it:
                hits = [e for e in it if same_name.fullmatch(e.name)
                        and not _ki_out_of_time(deadline) and _ki_entry_kind(e) == "dir"]
        except OSError:
            hits = []
        if len(hits) != 1:   # none, or Data/ and data/ both (case-sensitive disk): walk from base
            return None
        folder = Path(hits[0].path)
    return None if folder == base else folder


def _ki_find(pattern: str, base: Path, ki_root: Path, view: _KiView = _KI_PLAIN_VIEW,
             deadline: float | None = None) -> str:
    deadline = _ki_deadline(deadline)   # one budget for the whole call
    raw = (pattern or "").strip().replace("\\", "/")
    force_path = False
    if view.prefix and not raw.startswith("/"):
        bare = raw
        while bare.startswith("./"):
            bare = bare[2:]
        name = view.prefix.rstrip("/")
        first, sep, after = bare.partition("/")
        if sep and first.casefold() == name.casefold():
            # intake: a path copied from a listing (Demo/...) reads as shown, and stays a path
            # pattern ("Demo/*.py" = the top folder only; "Demo/", "Demo/." = everything in Demo).
            # Only with a "/" after the name: a bare "Demo" stays a name search.
            rest = after   # cut at the typed slash: casefold can change the length (Straße)
            parts = [s for s in rest.split("/") if s not in ("", ".")]
            raw = ("/".join(parts) + ("/" if rest.endswith("/") and parts else "")) or "**"
            force_path = True
    pat, words, by_name, plain_path = _ki_clean_pattern(raw, force_path)
    want_hidden = _ki_pattern_wants_hidden(pat, words)
    pre = "" if base == ki_root else _ki_rel(base, ki_root) + "/"
    # a path pattern starts at subdir when it does not already start with it
    pre_rx = re.compile(re.escape(pre), re.IGNORECASE)   # the pattern's own case rule
    if (pat and not by_name and pre and not pre_rx.match(pat)
            and pat.lower().rstrip("/") != pre.rstrip("/").lower()):
        pat = pre + pat
    start = base
    if pat and not by_name:   # walk only the folder the pattern's fixed start names
        m = pre_rx.match(pat) if pre else None
        under = _ki_fixed_folder(pat[m.end():] if m else pat, base, deadline)
        start = under or base
    files, folders, cut = _ki_walk(start, ki_root, hidden=want_hidden, deadline=deadline)
    if plain_path:  # an existing folder (any case) = everything in it; otherwise a name start (docs/s4)
        low = pat.lower().rstrip("/")
        start_rel = "" if start == ki_root else _ki_rel(start, ki_root).lower()
        is_folder = (low == pre.rstrip("/").lower() or low == start_rel
                     or any(f.lower().rstrip("/") == low for f in folders))
        pat = pat.rstrip("/") + "/**" if is_folder else pat + "**"
    rx = _ki_glob_regex(pat) if pat else None

    limits = {"long": set(), "slow": False}   # paths skipped for length; stopped by the time limit

    def matches(rels: list[str]) -> list[str]:
        # paths already walked are always matched: at least _KI_MATCH_GRACE seconds for each pass,
        # so a walk cut off by the budget still answers for what it read
        stop_at = max(deadline, _ki_now() + _KI_MATCH_GRACE)
        out_ = []
        for rel in rels:
            if not by_name and len(rel) > _KI_MATCH_MAX_LEN:   # a name search looks at the name only
                limits["long"].add(rel)
                continue
            if _ki_now() > stop_at:
                limits["slow"] = True
                break
            if by_name:
                nm = rel.rsplit("/", 1)[-1].lower()
                ok = (all(_ki_word_in(w, nm) for w in words) if words else rx.match(nm))
            else:
                ok = rx.match(rel)
            if ok:
                out_.append(rel)
        return out_

    hits = matches(files)
    only_hidden = False
    same = [f for f in folders if f.rstrip("/").rsplit("/", 1)[-1].lower() in words]
    if (not hits and not want_hidden and not same and not cut and not limits["slow"]
            and not _ki_out_of_time(deadline)):
        # e.g. ".lock", "*pyc": once more with hidden files (same budget)
        h_files, _h_folders, h_cut = _ki_walk(start, ki_root, hidden=True, deadline=deadline)
        hits, cut = matches(h_files), cut or h_cut
        only_hidden = bool(hits)
    if want_hidden or only_hidden:  # real files first, so the cap never hides them behind copies
        hits.sort(key=lambda r: any(_ki_hidden_name(s) for s in r[len(pre):].split("/")))
    shown = (pattern or "").strip()
    where = f" under {view.p(pre)}" if pre or view.prefix else ""
    out = []
    partial = cut or limits["slow"] or limits["long"]
    searched = " in the part of the KI that was searched" if partial else ""
    if hits:
        how = "file names" if by_name else "KI paths"
        out.append(f"No visible file matches {shown!r}{where}{searched}; these hidden, cache or backup files do:"
                   if only_hidden else f"Files matching {shown!r} ({how}){where}:")
        out += [view.p(h) for h in hits[:_KI_FIND_CAP]]
        if len(hits) > _KI_FIND_CAP:
            out.append(f"(showing {_KI_FIND_CAP} of {len(hits)} matches: use a narrower pattern)")
    else:
        out.append(f"No files match {shown!r}{where}{searched or ' in this KI'}.")
        hints = []
        if same:
            hints.append("A folder has that name: " + ", ".join(view.p(f) for f in same[:5])
                         + " - list it with " + view.call("list_ki_files", subdir=view.p(same[0].rstrip("/"))))
        guess = (pat.replace("*", "").replace("?", "").rstrip("/") if pat else (words[0] if words else ""))
        close = [] if same else _ki_close_paths(guess, files, deadline=deadline)
        if close:
            hints.append("Close file names: " + ", ".join(view.p(c) for c in close))
        if not by_name and "/" in guess.strip("/"):  # the real folders next to the guess
            parent = guess.strip("/").rsplit("/", 1)[0].lower() + "/"
            nxt = [f for f in folders if f.lower().startswith(parent) and f.count("/") == parent.count("/") + 1]
            if nxt:
                hints.append(f"folders in {view.p(parent)}: " + _ki_join([view.p(f) for f in nxt], 20))
        elif not same:
            like = _ki_like_folders(guess, folders, deadline=deadline)
            if like:
                hints.append("folders with a similar name: " + ", ".join(view.p(f) for f in like)
                             + " - list one with "
                             + view.call("list_ki_files", subdir=view.p(like[0].rstrip("/"))))
        if pre and not by_name:
            hints.append(f"(a pattern with / is read from {view.p(pre)}: e.g. pattern=\"*.py\" "
                         f"or pattern=\"{pre}*.py\")")
        out += hints
        out.append("List a folder with " + view.call("list_ki_files", subdir=view.p("...")) + " to see what is there.")
    if cut or limits["slow"]:
        out.append(f"(only part of the KI was searched (limits: {_KI_WALK_CAP} files and folders, "
                   f"{_KI_FIND_SECONDS:g} s), so some matches may be missing: use subdir=... or a "
                   "simpler pattern to narrow it)")
    if limits["long"]:
        out.append(f"({len(limits['long'])} paths longer than {_KI_MATCH_MAX_LEN} characters were not matched)")
    return "\n".join(out)


def _ki_missing_folder(sub: str, base: Path, ki_root: Path, view: _KiView = _KI_PLAIN_VIEW,
                       deadline: float | None = None) -> str:
    """A folder that does not exist: the folders that do exist nearby, and files named like it."""
    deadline = _ki_deadline(deadline)   # one budget for the whole call
    parent = base.parent
    while parent != ki_root:
        if _ki_out_of_time(deadline):
            parent = ki_root
            break
        if parent.is_dir():
            break
        parent = parent.parent
    rel = "" if parent == ki_root else _ki_rel(parent, ki_root) + "/"
    where = view.p(rel) or "the top of the KI"
    here = []
    looked = not _ki_out_of_time(deadline)
    if looked:
        with os.scandir(parent) as it:
            for e in it:
                if _ki_out_of_time(deadline):
                    looked = False   # cut before every entry was looked at
                    break
                if not _ki_hidden_name(e.name) and _ki_entry_kind(e) == "dir":
                    here.append(view.p(rel + e.name + "/"))
    here.sort()
    msg = [f"no such folder in this KI: {sub}",
           f"folders in {where}: " + (
               (_ki_join(here) + ("" if looked else " (the rest not looked at: the time ran out)")) if here
               else "(none)" if looked else "(not looked at: the time for this call ran out)")]
    if _ki_out_of_time(deadline):   # never start another read after the budget
        files, folders, cut = [], [], True
    else:
        files, folders, cut = _ki_walk(ki_root, ki_root, hidden=False, deadline=deadline)
    like = [c for c in (view.p(f) for f in _ki_like_folders(base.name, folders, deadline=deadline))
            if c not in here]
    if like:
        msg.append("folders with a similar name elsewhere: " + ", ".join(like))
    last = base.name.lower()
    named = [view.p(r) for r in files if len(last) >= 3 and last in r.rsplit("/", 1)[-1].lower()]
    if named:
        msg.append(f"files with {base.name!r} in the name: " + ", ".join(named[:5])
                   + (", ..." if len(named) > 5 else ""))
    if cut:
        msg.append("(these hints come from part of the KI only: it is large or slow to read)")
    msg.append("List one with " + view.call("list_ki_files", subdir=(here[0].rstrip("/") if here else view.p("..."))))
    return "\n".join(msg)


def _ki_missing_file(path: str, p: Path, ki_root: Path, view: _KiView = _KI_PLAIN_VIEW,
                     deadline: float | None = None) -> str:
    deadline = _ki_deadline(deadline)   # one budget for the whole call
    late = ("\n(no similar names looked for: the time for this call ran out)")
    if _ki_out_of_time(deadline):
        return f"no such file in this KI: {path}" + late
    if p.is_dir():
        rel = "" if p == ki_root else _ki_rel(p, ki_root)
        return (f"{path} is a folder, not a file: list it with "
                + view.call("list_ki_files", subdir=view.p(rel).rstrip("/") or "."))
    if _ki_out_of_time(deadline):
        return f"no such file in this KI: {path}" + late
    if p.parent != ki_root and not p.parent.is_dir():
        folder_msg = _ki_missing_folder(view.p(_ki_rel(p.parent, ki_root)), p.parent, ki_root, view, deadline)
        return f"no such file in this KI: {path}\n" + folder_msg
    wanted = _ki_rel(p, ki_root)
    close: list[str] = []
    if p.parent != ki_root and not _ki_out_of_time(deadline):   # its own folder first (fast)
        try:
            here = []
            with os.scandir(p.parent) as it:
                for e in it:
                    if _ki_out_of_time(deadline):
                        break
                    if not _ki_hidden_name(e.name) and _ki_entry_kind(e) == "file":
                        here.append(_ki_rel(Path(e.path), ki_root))
            here.sort()
            close = _ki_close_paths(wanted, here, deadline=deadline)
        except OSError:
            close = []
    partial = _ki_out_of_time(deadline)
    if not close and not partial:
        files, _folders, partial = _ki_walk(ki_root, ki_root, hidden=False, deadline=deadline)
        close = _ki_close_paths(wanted, files, deadline=deadline)
    msg = f"no such file in this KI: {path}"
    if close:
        msg += "\nDid you mean: " + ", ".join(view.p(c) for c in close) + " ?"
    if partial:
        msg += "\n(only part of the KI was looked at for similar names: it is large or slow to read)"
    stem = re.sub(r"[*?]", "", p.name.split(".", 1)[0])
    if len(stem) >= 2:
        msg += "\nOr find files by name with " + view.call("list_ki_files", pattern=stem) + "."
    return msg


class _TextPage(str):
    """Text tool result with host-only diagnostic metadata, never file contents."""
    def __new__(cls, content, metadata):
        value = super().__new__(cls, "[GeoForge text page] " + json.dumps(metadata, sort_keys=True) + "\n" + content)
        value.content = content
        value.read_metadata = metadata
        return value


def _read_page_error(message, metadata):
    error = ToolError(message)
    error.read_metadata = metadata
    return error


def _read_page_arguments(args, *, ki=False):
    allowed = {"path", "start_line", "line_count"} | ({"ki"} if ki else set())
    if set(args) - allowed:
        raise _read_page_error(
            "Unsupported text-read argument. Use start_line (1-based) and line_count; "
            "offset is not supported and was not applied. No file was read.",
            {"read_kind": "invalid_arguments", "read_path": str(args.get("path", ""))})
    return args.get("start_line", 1), args.get("line_count", 1000)


def _read_text_page(path: Path, start_line: object = 1,
                    line_count: object = 1000, *, relative_path: str | None = None) -> str:
    """Return only complete lines, with explicit coverage and continuation."""
    metadata = {"read_path": relative_path if relative_path is not None else path.name,
                "read_kind": "text",
                "read_source_sha256": hashlib.sha256(str(path.resolve()).encode("utf-8")).hexdigest()}
    if type(start_line) is not int or type(line_count) is not int:
        raise _read_page_error("start_line and line_count must be integers", metadata)
    start, count = start_line, line_count
    metadata.update(read_requested_start_line=start, read_requested_line_count=count)
    if start < 1 or count < 1 or count > 2000:
        raise _read_page_error("start_line must be >= 1 and line_count must be 1..2000", metadata)
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise _read_page_error(
            f"Cannot read {path.name}: {type(error).__name__}. "
            "The file may be locked or unavailable; continue with other "
            "evidence and do not change its permissions.", metadata) from error
    metadata["read_file_sha256"] = hashlib.sha256(raw).hexdigest()
    sample = raw[:65536]
    is_pdf = path.suffix.lower() == ".pdf" or sample.lstrip().startswith(b"%PDF-")
    is_binary = (b"\x00" in sample or sample.startswith((b"\x89PNG", b"\xff\xd8\xff", b"GIF87a", b"GIF89a",
                  b"PK\x03\x04", b"\x1f\x8b", b"SQLite format 3", b"\x7fELF", b"CDF\x01", b"CDF\x02", b"\x89HDF")))
    if is_pdf or is_binary:
        metadata["read_kind"] = "pdf" if is_pdf else "binary"
        raise _read_page_error("This is a PDF/binary file, not a text page. No document text was read. "
            "Use its accompanying text documentation or an available format-aware reader; "
            "do not infer file contents from a filename or decoded binary bytes.", metadata)
    lines = raw.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n").splitlines(keepends=True)
    selected, chars = [], 0
    for line in lines[start - 1:start - 1 + count]:
        if chars + len(line) > 60000:
            if not selected:
                metadata.update(read_kind="overlong_line", read_total_lines=len(lines), read_start_line=start)
                raise _read_page_error("This line exceeds the 60000-character text-page limit. "
                    "No partial line was returned or counted as read; use a format-aware reader.", metadata)
            break
        selected.append(line)
        chars += len(line)
    content = "".join(selected)
    end = start + len(selected) - 1 if selected else None
    eof = start - 1 + len(selected) >= len(lines)
    metadata.update(read_start_line=start if selected else None, read_end_line=end,
                    read_total_lines=len(lines), read_eof=eof,
                    next_start_line=None if eof else end + 1, read_chars=len(content),
                    read_page_sha256=hashlib.sha256(content.encode("utf-8")).hexdigest())
    return _TextPage(content, metadata)


def _replace_workspace_text(text: str, old: str, new: str, expected: int) -> str:
    """Match the reader's logical newlines without rewriting untouched bytes.

    Count LF and CRLF matches together: an exact CRLF match must not conceal
    a second, logically identical LF match. Each replacement uses its matched
    span's first newline, or the surrounding line's newline for inline edits.
    """
    pattern = re.compile(r"\r?\n".join(re.escape(part) for part in old.replace("\r\n", "\n").split("\n")))
    found = pattern.finditer(text)
    matches = list(itertools.islice(found, expected + 1))
    actual = len(matches) + sum(1 for _ in found)
    if actual != expected:
        raise ToolError(
            f"expected {expected} exact match(es), found {actual}; "
            "read the relevant page and retry with more context"
        )
    logical_new = new.replace("\r\n", "\n")
    pieces = []
    previous = 0
    for match in matches:
        ending = re.search(r"\r?\n", match.group()) or re.search(r"\r?\n", text[match.end():])
        if ending:
            newline = ending.group()
        else:
            last = text.rfind("\n", 0, match.start())
            newline = "\r\n" if last > 0 and text[last - 1] == "\r" else "\n" if last >= 0 else os.linesep
        pieces.extend((text[previous:match.start()], logical_new.replace("\n", newline)))
        previous = match.end()
    pieces.append(text[previous:])
    return "".join(pieces)


_INSTALL_ONLY_PROBE_FLAGS = {"--version", "-version", "-V", "-v", "--help", "-h"}
_INSTALL_ONLY_BUILD_NAMES = (
    "build", "compile", "configure", "setup", "install", "bootstrap",
    "quickbuild", "mkmf", "checkout", "external",
)
_INSTALL_ONLY_CODEGEN_NAMES = {
    "bison", "win_bison", "flex", "win_flex", "m4", "swig", "protoc",
    "cython", "f2py",
}
_INSTALL_ONLY_PYTHON_CODEGEN = {
    # RHESSys upstream build generator: committed headers -> one committed
    # build-time C translation unit. It is not a model/data execution path.
    "dynamic_field_lookup.py",
}
_INSTALL_ONLY_LICENSE_ACCEPTANCE = (
    "--accept-license", "--accept-licenses", "--accept-eula",
    "--accept-source-agreements", "--accept-package-agreements",
    "accept_eula", "accept-eula", "eula=accept", "license=accept",
)


def _is_inside(path: Path, root: Path) -> bool:
    """Return whether a resolved path is the root or one of its descendants."""
    return path == root or root in path.parents


def _guard_generated_dependency_shim(path: Path, content: str) -> None:
    """Reject generated modules or packaging that counterfeit dependencies.

    Setup agents may patch an official consumer source tree and rebuild it, but
    must not manufacture a same-named Python module or wheel merely to make an
    import probe green.  Direct site-packages writes are already rejected; this
    also closes the two-step variant where a helper first builds a fake wheel.
    """
    path_text = path.as_posix().lower()
    source = content.lower()
    path_markers = (
        "fcntl_shim", "winfcntl", "build_fcntl", "wurlitzer_shim",
        "install_wurlitzer",
    )
    source_module_markers = (
        "fcntl.py", "winfcntl", "name: fcntl", "name: winfcntl",
        "wurlitzer.py",
    )
    packaging_markers = (
        "site-packages", "dist-packages", "dist-info", ".whl",
        "wheel-version", "metadata-version", "zipfile",
    )
    fake_fcntl_api = (
        re.search(r"(?m)^\s*def\s+fcntl\s*\(", source) is not None and
        "f_getfl" in source
    )
    hand_assembled_wheel = (
        ("zipfile" in source or "tarfile" in source) and
        any(marker in source for marker in (
            ".whl", "dist-info", "wheel-version", "metadata-version",
            "record,"))
    )
    synthetic_binary_setup = (
        path.name.lower() in {"setup.py", "pyproject.toml"} and
        any(marker in source for marker in (".pyd", "*.so", "*.dll")) and
        any(marker in source for marker in (
            "package_data", "data_files", "include_package_data"))
    )
    handwritten_metadata = (
        any(part.lower().endswith(".dist-info") for part in path.parts) or
        (path.name.upper() in {"METADATA", "WHEEL", "RECORD"} and
         "dist-info" in path_text)
    )
    if (hand_assembled_wheel or synthetic_binary_setup or handwritten_metadata):
        raise ToolError(
            "installation agents may not hand-assemble wheels, package "
            "metadata, or a replacement setup project; patch and run the "
            "official source package's build backend instead"
        )
    if (any(marker in path_text for marker in path_markers) or
            fake_fcntl_api or
            (any(marker in source for marker in source_module_markers) and
             any(marker in source for marker in packaging_markers))):
        raise ToolError(
            "installation agents may not generate fcntl/wurlitzer shims or "
            "replacement wheels; patch the official consumer source and "
            "rebuild/install it"
        )


def _guard_local_dependency_shim_wheels(argv: list[str], cwd: Path,
                                        workroot: Path) -> None:
    """Inspect local wheel arguments so a generated shim cannot reach pip."""
    for token in argv[1:]:
        if not token.lower().endswith(".whl"):
            continue
        candidate = Path(token)
        wheel = (candidate.resolve() if candidate.is_absolute()
                 else (cwd / candidate).resolve())
        if (wheel != workroot and workroot not in wheel.parents) or not wheel.is_file():
            continue
        try:
            with zipfile.ZipFile(wheel) as archive:
                members = {name.lower() for name in archive.namelist()}
        except (OSError, zipfile.BadZipFile):
            continue
        if any(
                name == "fcntl.py" or name.endswith("/fcntl.py") or
                name == "wurlitzer.py" or name.endswith("/wurlitzer.py")
                for name in members):
            raise ToolError(
                "installation agents may not install a local wheel that "
                "replaces fcntl or wurlitzer; patch the official consumer "
                "source and rebuild/install it"
            )


def _guard_setup_preflight_route(argv: list[str], cwd: Path,
                                 ki_root: Path, python: str) -> None:
    """Prevent known direct launches from writing startup files into a KI.

    This checks the explicit command boundary, not arbitrary child code. The
    normal post-command integrity check remains necessary for workspace scripts.
    """
    protected = ki_root.resolve()
    if cwd == protected or protected in cwd.parents:
        raise ToolError(
            "Commands cannot use the protected KI as their working directory. "
            "Use run_preflight for verification, read_ki_file for source, and "
            "a workspace run directory for software commands.")
    executable = Path(argv[0])
    is_python = (executable.resolve() == Path(python).resolve() or
                 re.fullmatch(r"python(?:\d+(?:\.\d+)*)?(?:\.exe)?",
                              executable.name.lower()))
    direct = [argv[0]] + (argv[1:] if is_python else [])
    preflight = (protected / "preflight_check.py").resolve()
    for argument in direct:
        if argument.startswith("-"):
            continue
        candidate = Path(argument)
        candidate = (candidate if candidate.is_absolute() else cwd / candidate).resolve()
        if candidate == preflight:
            raise ToolError(
                "Use run_preflight to run this KI's preflight in its isolated "
                "execution copy. Direct execution can create model output in "
                "the protected KI and invalidate it.")


def _guard_installation_only_command(argv: list[str], cwd: Path,
                                     workroot: Path) -> None:
    """Enforce the bounded installation command policy.

    This is a defence-in-depth policy aid around the setup allowlist, not an
    operating-system sandbox.  Reject allowlisted programs with known
    child-process escape forms rather than pretending their arguments are
    passive data.
    """
    command = Path(argv[0]).name.lower()
    # Workspace-local Windows tools arrive as absolute ``*.exe`` paths. The
    # policy names the programs, not the platform's executable suffix; without
    # normalising it, staged gcc.exe/gfortran.exe were mistaken for model
    # binaries and restricted to --version/--help.
    command_key = (Path(command).stem if Path(command).suffix.lower() in {
        ".exe", ".cmd", ".bat",
    } else command)
    args = argv[1:]
    if command in {"octave", "octave-cli"}:
        from .octpackage import guard
        try:
            guard(args, cwd, workroot)
        except (ValueError, OSError, UnicodeError) as e:
            raise ToolError(str(e)) from e
        return
    if command == "julia":
        from .jpackage import guard
        try:
            guard(args, cwd, workroot)
        except ValueError as e:
            raise ToolError(str(e)) from e
        return
    if command in {"r", "rscript"}:
        from .rpackage import guard
        try:
            guard(command, args, cwd, workroot)
        except ValueError as e:
            raise ToolError(str(e)) from e
        return
    resolved_command = Path(argv[0]).resolve()
    in_workspace = _is_inside(resolved_command, workroot)

    joined_args = " ".join(args).lower()
    if any(token in joined_args for token in _INSTALL_ONLY_LICENSE_ACCEPTANCE):
        raise ToolError(
            "installation-only mode cannot accept a licence or EULA on the "
            "user's behalf"
        )

    if command_key == "tar" and any(arg.lower().endswith(".whl") for arg in args):
        raise ToolError(
            "installation agents may not hand-assemble wheel archives; run "
            "the official source package's build backend instead"
        )

    if command_key in {"awk", "find"}:
        raise ToolError(
            f"installation-only mode blocks {command_key}; it can launch arbitrary "
            "child processes. Use a bounded Python inspection probe instead"
        )
    if command_key == "git" and any(arg in {"-c", "--config-env"}
                                 or arg.startswith("--config-env=")
                                 for arg in args):
        raise ToolError(
            "installation-only mode blocks per-command Git configuration "
            "because aliases, pagers, filters and hooks can launch programs"
        )

    # Permit checksum verification from the freshly unpacked portable root,
    # but only for one workspace file. This lets an agent prove the archive's
    # pinned digest without exposing a general workspace executable.
    if command_key in {"sha256sum", "b2sum"}:
        command_parts = tuple(part.lower() for part in resolved_command.parts)
        expected_name = f"{command_key}.exe"
        if (not in_workspace or len(command_parts) < 3 or
                command_parts[-3:] != ("usr", "bin", expected_name)):
            raise ToolError(
                "installation-only checksum utility must be the portable "
                f"workspace MSYS2 usr/bin/{expected_name}"
            )
        if len(args) != 1 or args[0].startswith("-"):
            raise ToolError(
                "portable checksum verification requires exactly one "
                "workspace file"
            )
        candidate = Path(args[0])
        candidate = (candidate.resolve() if candidate.is_absolute()
                     else (cwd / candidate).resolve())
        if not _is_inside(candidate, workroot) or not candidate.is_file():
            raise ToolError("checksum target must be a workspace file")
        return

    # PETSc officially supports the GNU compilers supplied by MSYS2 on
    # Windows. A portable MSYS2 archive is useful for that build, but its
    # package manager must never become a route to the host installation.
    # Only the pacman located at <workspace>/<portable-root>/usr/bin is
    # accepted, and options that redirect its database/root are forbidden.
    if command_key == "pacman":
        expected_tail = ("usr", "bin", "pacman.exe")
        command_parts = tuple(part.lower() for part in resolved_command.parts)
        if (not in_workspace or len(command_parts) < len(expected_tail) or
                command_parts[-3:] != expected_tail):
            raise ToolError(
                "installation-only pacman must be the portable workspace "
                "MSYS2 usr/bin/pacman.exe"
            )
        if len(args) == 1 and args[0] in _INSTALL_ONLY_PROBE_FLAGS:
            return
        blocked_options = {
            "--root", "--sysroot", "--dbpath", "--cachedir", "--gpgdir",
            "--config", "--hookdir", "--logfile", "--nodeps",
            "--noscriptlet", "--overwrite", "--assume-installed", "-u",
            "-r",
        }
        if any(
                token.lower() in blocked_options or
                any(token.lower().startswith(option + "=")
                    for option in blocked_options if option.startswith("--"))
                for token in args):
            raise ToolError(
                "portable pacman may not redirect its root/database, remove "
                "packages, or bypass dependency/script safety"
            )
        operations = [token for token in args if token.startswith("-") and
                      token in {
                          "-Q", "-Qq", "-Qi", "-Qk", "-Ql", "-Qs", "-Qdt",
                          "-Ss", "-Si", "-Sl", "-S", "-Sy", "-Syy", "-Su",
                          "-Syu", "-Syyu",
                      }]
        if len(operations) != 1:
            raise ToolError(
                "portable pacman requires exactly one bounded query or sync "
                "operation"
            )
        operation = operations[0]
        allowed_flags = {
            operation, "--needed", "--noconfirm", "--noprogressbar",
            "--disable-download-timeout", "--downloadonly",
        }
        if any(token.startswith("-") and token not in allowed_flags
               for token in args):
            raise ToolError("portable pacman option is not allowed")
        mutating = operation in {"-S", "-Sy", "-Syy", "-Su", "-Syu", "-Syyu"}
        if mutating and "--noconfirm" not in args:
            raise ToolError(
                "portable pacman mutations require --noconfirm so setup "
                "cannot freeze on an invisible prompt"
            )
        packages = [token for token in args if not token.startswith("-")]
        if any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9+_.@-]*", package)
               for package in packages):
            raise ToolError(
                "portable pacman accepts repository package names only, not "
                "URLs or package files"
            )
        return

    # Permit the portable shell only as a script interpreter. Command strings
    # (bash -c/-lc), stdin scripts and script arguments stay blocked; they
    # would erase the path-token and executable policy enforced here.
    if command_key in {"bash", "sh"}:
        expected_name = f"{command_key}.exe"
        command_parts = tuple(part.lower() for part in resolved_command.parts)
        if (not in_workspace or len(command_parts) < 3 or
                command_parts[-3:] != ("usr", "bin", expected_name)):
            raise ToolError(
                "installation-only shell must be the portable workspace "
                f"MSYS2 usr/bin/{expected_name}"
            )
        shell_args = list(args)
        flags = []
        while shell_args and shell_args[0].startswith("-"):
            flags.append(shell_args.pop(0))
        if any(flag not in {"--noprofile", "--norc", "--login", "-l"}
               for flag in flags):
            raise ToolError(
                "portable shell command strings and stdin execution are "
                "blocked; invoke one explicit workspace .sh file"
            )
        if len(shell_args) != 1:
            raise ToolError(
                "portable shell requires exactly one workspace .sh file and "
                "does not accept script arguments"
            )
        script = Path(shell_args[0])
        script = (script.resolve() if script.is_absolute()
                  else (cwd / script).resolve())
        if (not _is_inside(script, workroot) or script.suffix.lower() != ".sh" or
                not script.is_file()):
            raise ToolError(
                "portable shell script must be an existing .sh file inside "
                "the setup workspace"
            )
        try:
            if script.stat().st_size > 250_000:
                raise ToolError("portable shell scripts are limited to 250 KB")
            source = script.read_text(encoding="utf-8", errors="strict")
        except UnicodeDecodeError as error:
            raise ToolError("portable shell script must be UTF-8 text") from error
        active_source = "\n".join(
            line for line in source.splitlines()
            if not line.lstrip().startswith("#")
        ).lower()
        blocked_commands = (
            "sudo", "runas", "powershell", "pwsh", "cmd", "msiexec",
            "winget", "choco", "wsl", "docker", "reg", "sc", "schtasks",
            "setx", "curl", "wget", "pacman",
        )
        if any(re.search(
                rf"(?m)(?:^|[;&|()]\s*){re.escape(name)}(?:\.exe)?\b",
                active_source) for name in blocked_commands):
            raise ToolError(
                "portable shell script may not invoke host administration, "
                "network download, or package-manager commands"
            )
        if re.search(
                r"(?m)(?:^|[;&|($]\s*)find(?:\.exe)?\s+(?:\.|[\"']\.[\"'])"
                r"(?:\s|$)", active_source):
            raise ToolError(
                "portable shell script may not recursively scan or rewrite a "
                "whole checkout with `find .`; patch only the reported build "
                "files"
            )
        if (re.search(r"(?m)(?:^|[;&|()]\s*)(?:ba|z|k)?sh\s+-[^\n]*c\b",
                      active_source) or
                any(token in active_source
                    for token in _INSTALL_ONLY_LICENSE_ACCEPTANCE) or
                re.search(r"(?:^|[\s'\"])(?:~[/\\]|\.\.[/\\])",
                          active_source)):
            raise ToolError(
                "portable shell script contains a command-string, licence "
                "acceptance, or host/parent path escape"
            )
        # MSYS2 spells a Windows path such as D:\work as /d/work. Translate
        # those explicit drive mounts back before enforcing the same workspace
        # boundary; /mingw64 and /usr are private to the portable MSYS2 root.
        for match in re.finditer(
                r"(?i)(?<![A-Za-z0-9_])/(?:mnt/)?([A-Z])/([^\s'\"]+)",
                source):
            candidate = Path(
                f"{match.group(1)}:/{match.group(2)}").resolve()
            if not _is_inside(candidate, workroot):
                raise ToolError(
                    "portable shell script contains an MSYS drive path "
                    "outside the setup workspace"
                )
        for match in re.finditer(r"(?i)(?<![A-Za-z0-9])([A-Z]:[/\\][^\s'\"]+)",
                                 source):
            candidate = Path(match.group(1)).resolve()
            if not _is_inside(candidate, workroot):
                raise ToolError(
                    "portable shell script contains a Windows path outside "
                    "the setup workspace"
                )
        return

    # Build systems may compile, but their explicit test/run targets would
    # cross from installation into scientific execution.
    if command_key in {
            "make", "gmake", "mingw32-make", "ninja", "meson", "cmake",
            "cargo", "go"}:
        blocked_targets = {"test", "tests", "check", "run", "submit", "example", "examples"}
        if any(arg.lower().lstrip("-") in blocked_targets for arg in args):
            raise ToolError(
                "installation-only mode blocks build-system test/run targets; "
                "compile the software without executing its examples"
            )
        return

    # micromamba is a single-file, workspace-stageable package manager. Keep
    # both its cache/root and environment prefix inside this KI workspace, and
    # do not expose its generic model-execution facility in install-only mode.
    if command_key == "micromamba":
        operations = {arg.lower() for arg in args if not arg.startswith("-")}
        if len(args) == 1 and args[0] in _INSTALL_ONLY_PROBE_FLAGS:
            return
        if "run" in operations or not operations.intersection({
                "create", "install", "update", "list", "info", "search"}):
            raise ToolError(
                "installation-only micromamba may create/install/inspect an "
                "environment but may not run model commands"
            )

        def option_paths(names: set[str]) -> list[Path]:
            found: list[Path] = []
            for index, token in enumerate(args):
                value = ""
                if token in names and index + 1 < len(args):
                    value = args[index + 1]
                elif any(token.startswith(name + "=") for name in names):
                    value = token.split("=", 1)[1]
                if value:
                    candidate = Path(value)
                    found.append(
                        candidate.resolve() if candidate.is_absolute()
                        else (cwd / candidate).resolve())
            return found

        prefixes = option_paths({"-p", "--prefix"})
        roots = option_paths({"-r", "--root-prefix"})
        if operations.intersection({"create", "install", "update"}) and (
                not prefixes or not roots):
            raise ToolError(
                "micromamba create/install/update requires both a workspace "
                "--root-prefix and --prefix"
            )
        for candidate in [*prefixes, *roots]:
            if candidate != workroot and workroot not in candidate.parents:
                raise ToolError("micromamba prefix escapes the setup workspace")
        return

    # Package managers, compilers, source-control and read-only inspection
    # tools are installation operations rather than model invocations.
    if command_key in {
        "git", "pkg-config", "pip", "pip3", "uv", "rustc", "gcc", "g++",
        "clang", "clang++", "gfortran", "tar", "unzip", "curl", "wget",
        "7z", "7za", "7zr", "innoextract", "patch", "sed", "ls", "cp",
        "mv", "ln", "chmod", "ar", "ranlib", "dlltool", "gendef", "nm",
        "objdump", "strip",
        "file", "otool", "xcode-select", "brew",
    }:
        return

    # Source builds legitimately execute generators before compiling. They
    # are neither scientific runs nor example payloads; blocking a staged
    # flex/bison binary made an otherwise complete RHESSys build ask the user
    # for permission that the installation workflow had already granted.
    if command_key in _INSTALL_ONLY_CODEGEN_NAMES:
        return

    # Python is also used for small workspace inspection scripts and package
    # installation.  Do not let a generated script hide a model invocation.
    if command_key.startswith("python"):
        if len(args) == 1 and args[0] in _INSTALL_ONLY_PROBE_FLAGS:
            return
        if len(args) >= 2 and args[0] == "-m" and args[1] in {
                "pip", "ensurepip", "venv", "py_compile", "compileall"}:
            return
        if not args or args[0].startswith("-"):
            raise ToolError(
                "installation-only Python commands must install/compile a package "
                "or run a small workspace inspection script"
            )
        script = Path(args[0])
        script = script.resolve() if script.is_absolute() else (cwd / script).resolve()
        name = script.name.lower()
        try:
            source_text = script.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            raise ToolError(f"cannot inspect installation Python script: {e}") from e
        _guard_generated_dependency_shim(script, source_text)
        if name in _INSTALL_ONLY_PYTHON_CODEGEN:
            return
        if any(word in name for word in _INSTALL_ONLY_BUILD_NAMES):
            return
        if script.parent != workroot or not any(
                word in name for word in ("probe", "inspect", "check", "verify")):
            raise ToolError(
                "installation-only mode blocked this Python model/data command; "
                "only build helpers or root-level inspection probes may run"
            )
        source = source_text.lower()
        if any(token in source for token in (
                "subprocess", "os.system", "os.popen", "popen(", "runpy", "exec(", "eval(")):
            raise ToolError(
                "installation-only inspection probes cannot launch another process; "
                "invoke a permitted build command or use a --help/--version probe directly"
            )
        return

    if in_workspace:
        if any(word in command_key for word in _INSTALL_ONLY_BUILD_NAMES):
            return
        if len(args) == 1 and args[0] in _INSTALL_ONLY_PROBE_FLAGS:
            return
        raise ToolError(
            "installation-only mode blocked a model/example invocation. "
            "A built executable may only be probed with exactly one of "
            "--version, -v, --help, or -h"
        )


def _name_filter(raw, base_rel: str):
    """None (no pattern) or a test on a root-relative path, with list_ki_files' pattern rules:
    plain words must all be in the file name; with * ? or / a path glob (** crosses folders),
    read from ``base_rel`` when it does not already start there (web file tools, 2026-11-17)."""
    if raw is None or not str(raw).strip():
        return None
    pat, words, by_name, plain_path = _ki_clean_pattern(str(raw))
    pre = "" if base_rel in ("", ".") else base_rel.rstrip("/") + "/"
    if words:
        return lambda rel: all(_ki_word_in(w, rel.rsplit("/", 1)[-1].lower()) for w in words)
    if by_name:
        rx = _ki_glob_regex(pat)
        return lambda rel: bool(rx.match(rel.rsplit("/", 1)[-1]))
    if pre and not pat.lower().startswith(pre.lower()):
        pat = pre + pat
    if plain_path:
        rx_dir, rx_start = _ki_glob_regex(pat.rstrip("/") + "/**"), _ki_glob_regex(pat + "**")
        return lambda rel: bool(rx_dir.match(rel) or rx_start.match(rel))
    rx = _ki_glob_regex(pat)
    return lambda rel: bool(rx.match(rel))


def _capped_list(names: list[str], cap: int) -> str:
    out = "\n".join(names[:cap])
    if len(names) > cap:
        out += f"\n(showing {cap} of {len(names)} files: use pattern=... or subdir=... to narrow it)"
    return out


#: files the host keeps from the agent, by name, for search_files (see _user_only_file)
_USER_ONLY_GLOBS = ("setup-request*.json", "manual-download-details.json")


def _user_only_file(path: Path, project_root: Path) -> bool:
    """Request cards (current and archived) carry Baidu links and extraction codes for the
    user's eyes only; agents never read them."""
    return ((path.name.startswith("setup-request") and path.suffix == ".json") or
            (path.name == "manual-download-details.json" and path.parent.name == ".geoforge"))


def _valid_setup_request_payload(payload) -> bool:
    from . import setup
    return (isinstance(payload, dict)
            and all(isinstance(payload.get(key), str) and payload[key].strip()
                    for key in ("kind", "title", "message"))
            and payload["kind"] in setup.REQUEST_KINDS)


def _has_waiting_setup_request(workroot: Path) -> bool:
    """A real outstanding action, not a progress claim or a legacy default card."""
    from . import setup
    try:
        raw = json.loads((Path(workroot) / setup.REQUEST_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not _valid_setup_request_payload(raw) or raw.get("status", "waiting") != "waiting":
        return False
    # The UI's projection also excludes completed history and obsolete requests.
    current = setup.request(workroot, archive_obsolete=False)
    return bool(_valid_setup_request_payload(current) and current.get("status") == "waiting")


_KI_INSPECTION_TOOLS = frozenset({
    "read_ki_file", "list_ki_files", "search_diagnostics", "list_skills", "read_skill",
    "list_project_files", "read_project_file", "list_work_files", "read_work_file",
    "search_files",
})


def execute_tool(name: str, args: dict, ki, cfg, *, setup_mode: bool = False,
                 setup_context: dict | None = None,
                 project_mode: bool = False, flow=None) -> str:
    token = (_KI_CALL_DEADLINE.set(_ki_now() + _KI_FIND_SECONDS)
             if name in ("list_ki_files", "read_ki_file") else None)
    try:
        return _execute_tool_in_guard(name, args, ki, cfg, setup_mode=setup_mode,
                                      setup_context=setup_context, project_mode=project_mode, flow=flow)
    finally:
        if token is not None:
            _KI_CALL_DEADLINE.reset(token)


def _execute_tool_in_guard(name: str, args: dict, ki, cfg, *, setup_mode: bool = False,
                           setup_context: dict | None = None,
                           project_mode: bool = False, flow=None) -> str:
    from . import ki_guard
    from contextlib import ExitStack
    roots = [Path(ki.root).absolute()]
    for value in (setup_context or {}).get("managed_ki_roots", []):
        roots.append(Path(value).absolute())
    for selected in getattr(getattr(flow, "ctx", None), "selected_kis", []) or []:
        _, selected_root = flow.ki_root_for(selected, Path(ki.root))
        roots.append(Path(selected_root).absolute())
    roots = list(dict.fromkeys(roots))
    with ExitStack() as workers:
        for root in roots:
            workers.enter_context(ki_guard.worker(root))
        if name in {"write_work_file", "replace_work_text", "write_project_file"}:
            base = Path((setup_context or {}).get("project_root") or cfg.root) if name == "write_project_file" else Path(cfg.root)
            for root in roots:
                try:
                    ki_guard.reject_write(root, base / str(args.get("path") or ""))
                except ki_guard.KIIntegrityError as exc:
                    raise ToolError(str(exc)) from None
        return _guarded_execute_tool(name, args, ki, cfg, setup_mode=setup_mode,
                                     setup_context=setup_context, project_mode=project_mode,
                                     flow=flow, managed_roots=roots)


def _guarded_execute_tool(name: str, args: dict, ki, cfg, *, setup_mode: bool = False,
                         setup_context: dict | None = None,
                         project_mode: bool = False, flow=None, managed_roots=None) -> str:
    """One host integrity boundary, shared by every API provider."""
    from . import ki_guard
    if name in _KI_INSPECTION_TOOLS:
        # Draft/blocked KIs must remain inspectable for repair. The underlying
        # tool still enforces flow state, path containment and private files.
        return _execute_tool(name, args, ki, cfg, setup_mode=setup_mode,
                             setup_context=setup_context, project_mode=project_mode, flow=flow)
    roots = managed_roots or [Path(ki.root).absolute()]
    try:
        for root in roots:
            ki_guard.require_intact(root, required=(root / "SKILL.md").is_file())
    except ki_guard.KIIntegrityError as exc:
        raise ToolError(str(exc)) from None
    try:
        return _execute_tool(name, args, ki, cfg, setup_mode=setup_mode,
                             setup_context=setup_context, project_mode=project_mode, flow=flow)
    except ki_guard.KIIntegrityError as exc:
        raise ToolError(str(exc)) from None
    finally:
        failures = []
        for root in roots:
            try:
                # A tool may have spawned untracked children: copy only.
                draft = ki_guard.preserve_drift(root)
                if draft is not None:
                    failures.append(f"KI edit was not accepted. Active KI is blocked; changed bytes retained at {draft}. "
                                    "Original baseline preserved; stop workers before recovery and verify "
                                    "the candidate through KDT before explicit adoption.")
            except ki_guard.KIIntegrityError as exc:
                failures.append(str(exc))
        if failures:
            raise ToolError("\n".join(failures))


def _execute_tool(name: str, args: dict, ki, cfg, *, setup_mode: bool = False,
                 setup_context: dict | None = None,
                 project_mode: bool = False, flow=None) -> str:
    """Run one tool. Every path argument is confined to the KI package.

    ``flow`` (flowgate.FlowSession, plan v3 B4): when present, every call is re-checked
    against the project's flow state before it runs (the schema filter is not trusted on
    its own), writes obey ``flow.write_allowed``, model/tool runs and downloads write
    signed receipts, and agent progress reports cannot move the stage."""
    if setup_mode and flow is not None:
        # Project setup has the same command limits as standalone installation.
        # The host runs preflight and starts a separate, receipted execution turn.
        setup_context = {**(setup_context or {}), "installation_only": True}
    if flow is not None:
        from .flowgate import FlowDenied
        try:
            flow.check_tool(name)
        except FlowDenied as e:
            raise ToolError(str(e)) from None
    root = Path(ki.root).resolve()
    workroot = Path(cfg.root).resolve()
    provider_id = str((setup_context or {}).get("provider_id") or "")
    # During a direct-API installation turn the model setup workspace and the
    # chat project are deliberately separate.  Keep both roots explicit so an
    # agent can finish installation and then run/publish into the chat project
    # without weakening the setup command sandbox.
    project_root = Path(
        (setup_context or {}).get("project_root") or workroot
    ).resolve()
    turn_handle = (setup_context or {}).get("_handle")
    stop = turn_handle.stopped.is_set if turn_handle is not None else None
    turn_id = (setup_context or {}).get("_turn_id")
    from . import execution
    if ((stop is not None and stop()) or
            (not (flow is not None and getattr(flow, "readonly", False) is True) and
             execution.stop_requested(project_root, turn_id=turn_id))):
        raise ToolError("Stopped by the user; no further tool work may start in this turn.")
    progress_root = project_root
    if (bool((setup_context or {}).get("installation_only")) and name in {
            "run_preflight", "run_ki_tool", "run_calibration", "write_calibration_adapter",
            "write_project_data_tool", "run_project_data_tool",
            "create_project_plot", "publish_project_view", "fetch_data",
            "publish_setup_output"}):
        raise ToolError(
            f"{name} is unavailable during installation-only setup; use "
            "only a cheap executable startup or declared import probe"
        )

    def _inside(rel: str) -> Path:
        if Path(rel).is_absolute():
            raise ToolError(f"absolute paths are not accepted: {rel}")
        # Resolve then verify containment: a bare prefix check is defeated by
        # '..' and by symlinks, and this is the only place model-supplied paths
        # reach the filesystem.
        p = (root / rel).resolve()
        if p != root and root not in p.parents:
            raise ToolError(f"path escapes the KI package: {rel}")
        return p

    def _inside_work(rel: str) -> Path:
        if Path(rel).is_absolute():
            raise ToolError(f"absolute workspace paths are not accepted: {rel}")
        p = (workroot / rel).resolve()
        if p != workroot and workroot not in p.parents:
            raise ToolError(f"path escapes the setup workspace: {rel}")
        return p

    def _inside_project(rel: str) -> Path:
        if Path(rel).is_absolute():
            raise ToolError(f"absolute project paths are not accepted: {rel}")
        p = (project_root / rel).resolve()
        if p != project_root and project_root not in p.parents:
            raise ToolError(f"path escapes the chat project: {rel}")
        return p

    spill = (setup_context or {}).get("_spill")

    def _spilled(rel) -> Path | None:
        """"_tool_output/<name>": this turn's saved long output (filetools.Spill), never the project."""
        r = str(rel or "").replace("\\", "/").strip().strip("/")
        if spill is None or (r != _ft.SPILL_DIR and not r.startswith(_ft.SPILL_DIR + "/")):
            return None
        p = spill.resolve(r)
        if p is None or not p.exists():
            raise ToolError(f"no saved output {rel}; saved outputs last only for the turn that made them")
        return p

    def _ki_scoped(rel: str) -> tuple[Path, Path]:
        """(path, ki_root) for read/list tools — another SELECTED KI may be named (kimi desktop
        review #1: multi-KI chats must reach every selected KI through the typed tools)."""
        if intake_read_map is not None:
            try:
                return intake_read_map.resolve(args.get("ki"), rel)
            except (ValueError, OSError) as e:
                raise ToolError(f"Effective KI inspection unavailable: {e}") from None
        ki_root = root
        if flow is not None and args.get("ki"):
            from .flowgate import FlowDenied
            try:
                _n, ki_root = flow.ki_root_for(args.get("ki"), root)
            except FlowDenied as e:
                raise ToolError(str(e)) from None
            ki_root = Path(ki_root).resolve()
            if _ki_out_of_time(_KI_CALL_DEADLINE.get()):
                raise ToolError("could not look at this KI in time (it is slow to read): try again")
        if Path(rel).is_absolute():
            raise ToolError(f"absolute paths are not accepted: {rel}")
        p = (ki_root / rel).resolve()
        if p != ki_root and ki_root not in p.parents:
            raise ToolError(f"path escapes the KI package: {rel}")
        return p, ki_root

    intake_read_map = (setup_context or {}).get("intake_ki_read_map")
    if intake_read_map is not None:
        from .ki_intake import ReadMap
        if (not isinstance(intake_read_map, ReadMap) or flow is None
                or str(getattr(flow.state, "value", flow.state)) != "RESOLVING_KIS"):
            raise ToolError("Effective KI inspection is only available during read-only task intake")

    def _ki_text_arg(key: str) -> str:
        """A path-like argument as KI text: a string (missing = ""), "\\" read as "/";
        an absolute path (/x, C:\\x, \\\\server\\x) is refused before anything is trimmed."""
        value = args.get(key)
        if value is None:
            return ""
        if not isinstance(value, str):
            raise ToolError(f"{key} must be a string, e.g. {key}=\"docs\"")
        value = value.strip()
        slashed = value.replace("\\", "/")
        if (slashed.startswith("/") or Path(value).is_absolute() or PureWindowsPath(value).drive
                or (len(slashed) > 1 and slashed[1] == ":" and slashed[0].isalpha())):
            raise ToolError(f"absolute paths are not accepted: {value}")
        return slashed

    def _ki_view(rel: str) -> _KiView:
        """How hints name this KI: in intake without ki=, paths keep their catalogue prefix
        (e.g. Demo/); with ki=, every suggested call carries it."""
        ki_name = args.get("ki")
        if isinstance(ki_name, str) and ki_name:
            return _KiView(ki=ki_name)   # exactly as accepted: the flow looks names up as given
        if intake_read_map is not None:
            first = next((s for s in rel.split("/") if s not in ("", ".")), "")
            try:
                model = str(intake_read_map.entry(first).get("model") or first)
            except (ValueError, OSError, AttributeError):
                model = first
            return _KiView(prefix=model + "/" if model else "")
        return _KI_PLAIN_VIEW

    if name == "read_ki_file":
        start, count = _read_page_arguments(args, ki=True)
        rel = _ki_text_arg("path")
        if not rel.strip("/"):
            raise ToolError("path is empty; e.g. path='SKILL.md'")
        deadline = _ki_deadline(_KI_CALL_DEADLINE.get())   # the budget made when the call started
        if _ki_out_of_time(deadline):
            raise ToolError(f"could not look at {rel} in time (the KI is slow to read): try again")
        try:
            p, _r = _ki_scoped(rel)
            if _ki_out_of_time(deadline):
                raise ToolError(f"could not look at {rel} in time (the KI is slow to read): try again")
            if not p.is_file():
                raise ToolError(_ki_missing_file(rel, p, _r, _ki_view(rel), deadline))
        except (OSError, RuntimeError, ValueError) as e:  # link loop, NUL byte, no rights
            raise ToolError(f"cannot read {rel}: {getattr(e, 'strerror', None) or e}") from None
        return _read_text_page(p, start, count, relative_path=p.relative_to(_r).as_posix())

    if name == "list_ki_files":
        sub = _ki_text_arg("subdir").strip("/") or "."
        pattern = args.get("pattern")
        if pattern is not None and not isinstance(pattern, str):
            raise ToolError("pattern must be a string, e.g. pattern=\"docs/*.md\"")
        pattern = (pattern or "").strip()   # absolute patterns are refused in _ki_clean_pattern
        if intake_read_map is not None and not args.get("ki") and sub == ".":
            listing = "\n".join(f"{model}/SKILL.md" for model in intake_read_map.entries)
            if pattern:
                listing += ("\n(to find files by name inside one KI, name it: "
                            "list_ki_files(subdir=\"<KI>\", pattern=...) or ki=\"<KI>\")")
            return listing
        view = _ki_view(sub)
        deadline = _ki_deadline(_KI_CALL_DEADLINE.get())   # the budget made when the call started
        if _ki_out_of_time(deadline):
            return (f"Folder: {view.p('' if sub == '.' else sub + '/') or 'the top of the KI'}  "
                    "(not read: the time for this call ran out; list it again)")
        try:
            base, ki_root = _ki_scoped(sub)
            if _ki_out_of_time(deadline):
                return (f"Folder: {view.p('' if sub == '.' else sub + '/') or 'the top of the KI'}  "
                        "(not read: the time for this call ran out; list it again)")
            if base.is_file():
                raise ToolError(f"{sub} is a file, not a folder: read it with "
                                + view.call("read_ki_file", path=sub))
            if _ki_out_of_time(deadline):
                return (f"Folder: {view.p('' if sub == '.' else sub + '/') or 'the top of the KI'}  "
                        "(not read: the time for this call ran out; list it again)")
            if not base.is_dir():
                raise ToolError(_ki_missing_folder(sub, base, ki_root, view, deadline))
            if pattern:
                return _ki_find(pattern, base, ki_root, view, deadline)
            return _ki_list_folder(base, ki_root, view, deadline)
        except (OSError, RuntimeError, ValueError) as e:  # link loop, NUL byte, no rights
            raise ToolError(f"cannot read {sub}: {getattr(e, 'strerror', None) or e}") from None

    if name == "run_preflight":
        if bool((setup_context or {}).get("installation_only")):
            raise ToolError("Full preflight is outside installation-only scope; use the declared import and executable startup checks.")
        from . import install as _install
        if setup_mode:
            if args:
                raise ToolError("run_preflight accepts no overrides; the host owns the current setup binding")
            verify = (setup_context or {}).get("verify_software")
            if not callable(verify):
                raise ToolError("Host software verification is unavailable for this setup turn. "
                                "Continue through the Setup page; a KI-only check cannot establish readiness.")
            try:
                with _install.cancellation_context(project_root, stop=stop, turn_id=turn_id):
                    step = verify()
            except (OSError, ValueError, RuntimeError, _install.InstallStopped) as error:
                raise ToolError("Host software verification did not complete: " + str(error)) from None
            if not isinstance(step, _install.Step) or type(step.ok) is not bool:
                raise ToolError("Host software verification returned no valid verdict; setup remains unverified")
            if ((stop is not None and stop()) or execution.stop_requested(project_root, turn_id=turn_id)):
                raise ToolError("Stopped by the user; software verification was interrupted")
            return (f"{'PASS' if step.ok else 'FAIL'}\nHost software verification "
                    "(KI + manifest + runtime requirements; not scientific validation).\n" + step.detail)
        step = _install.run_preflight(ki, cfg.python, cfg, project=project_root,
                                      stop=stop, turn_id=turn_id)
        return (f"{'PASS' if step.ok else 'FAIL'}\nKI preflight diagnostic only; "
                "host software verification is still required.\n" + step.detail)

    if name == "search_diagnostics":
        kw = (args.get("keyword") or "").lower()
        if not kw:
            raise ToolError("keyword required")
        hits: list[str] = []
        try:
            diagnostic_roots = (intake_read_map.diagnostic_roots(args.get("ki"))
                                if intake_read_map is not None else [("", root)])
        except (ValueError, OSError) as e:
            raise ToolError(f"Effective KI inspection unavailable: {e}") from None
        for model, diagnostic_root in diagnostic_roots:
            for f in diagnostic_root.rglob("*"):
                if not f.is_file() or "diagnostic" not in str(f.relative_to(diagnostic_root)):
                    continue
                if diagnostic_root not in f.resolve().parents:
                    continue
                for i, line in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                    if kw in line.lower():
                        prefix = f"{model}/" if model else ""
                        hits.append(
                            f"{prefix}{f.relative_to(diagnostic_root).as_posix()}:{i}: {line.strip()[:200]}")
        return "\n".join(hits[:40]) or f"no diagnostics mention {kw!r}"

    if name in ("list_skills", "read_skill"):
        if name == "list_skills":
            q = (args.get("query") or "").lower()
            found = [item for item in skilllib.discover()
                     if not q or q in item["name"].lower()
                     or q in item["description"].lower()]
            return ("\n".join(f"{item['name']} — {item['description']}"
                              for item in found[:200]) or "no skills installed")
        try:
            return skilllib.read(args.get("name", ""))[:60000]
        except FileNotFoundError:
            raise ToolError(f"no skill named {args.get('name')!r}")

    if project_mode and name == "list_project_files":
        base = _inside_project(args.get("subdir") or ".")
        if not base.is_dir():
            raise ToolError(f"no such project directory: {args.get('subdir')}")
        keep = _name_filter(args.get("pattern"), base.relative_to(project_root).as_posix())
        names = []
        for f in sorted(base.rglob("*")):
            if not f.is_file() or "memory" in f.relative_to(project_root).parts or _user_only_file(f, project_root):
                continue
            if keep is not None and not keep(f.relative_to(project_root).as_posix()):
                continue
            try:
                names.append(
                    f"{f.relative_to(project_root).as_posix()} "
                    f"({f.stat().st_size} bytes)")
            except OSError:
                continue
        if keep is not None and not names:
            return f"no project files match {str(args.get('pattern')).strip()!r}"
        return _capped_list(names, 1000) or "(no project files yet)"

    if project_mode and name == "read_project_file":
        saved = _spilled(args.get("path"))
        if saved is not None:
            start, count = _read_page_arguments(args)
            return _read_text_page(saved, start, count,
                                   relative_path=str(args.get("path")).replace("\\", "/").strip("/"))
        paged = "start_line" in args or "line_count" in args
        if paged:
            start, count = _read_page_arguments(args)
        p = _inside_project(args.get("path") or "")
        if not p.is_file():
            raise ToolError(f"no such project file: {args.get('path')}")
        if _user_only_file(p, project_root):
            raise ToolError("that file is a request card for the user (it may hold a private download "
                            "link or code); its answer reaches you through the conversation")
        if paged:
            out = _read_text_page(p, start, count, relative_path=p.relative_to(project_root).as_posix())
            _ft.stamp(p)                         # edit_project_file needs a read first
            return out
        preview_limit = 120000
        with p.open("r", encoding="utf-8", errors="replace") as stream:
            preview = stream.read(preview_limit + 1)
        if "\x00" in preview or preview.startswith("SQLite format 3"):
            raise ToolError("this is a binary project file, not a text preview; "
                            "use a format-aware KI reader, or author a reviewed project-local reader with "
                            "write_project_data_tool during planning/replan if no suitable reader exists")
        _ft.stamp(p)                             # edit_project_file needs a read first
        if len(preview) > preview_limit:
            return preview[:preview_limit] + (
                "\n\n[TRUNCATED PREVIEW: first 120000 characters only. This does not "
                "establish full-file coverage or record counts; use a format-aware KI "
                "reader for complete dataset analysis.]"
            )
        return preview

    if project_mode and name == "write_project_file":
        p = _inside_project(args.get("path") or "")
        from . import ki_guard
        ki_guard.reject_write(root, p)
        content = args.get("content")
        if not isinstance(content, str):
            raise ToolError("content must be text")
        if len(content.encode("utf-8")) > 1_000_000:
            raise ToolError("write_project_file is limited to 1 MB; use a KI tool")
        rel = p.relative_to(project_root)
        writable = {"inputs", "runs", "outputs", "artifacts", "references"}
        calibration_write = (len(rel.parts) >= 2 and rel.parts[0] == "calibration"
                             and rel.parts[1] in {"cases", "kis"})
        if not rel.parts or (rel.parts[0] not in writable and not calibration_write):
            raise ToolError(
                "project writes must stay under inputs, runs, outputs, artifacts, "
                "references, calibration/cases, or calibration/kis")
        if flow is not None and not flow.write_allowed(p):
            # plan v3 B4: approval.json, flow-state.json, .geoforge/, the plan files outside
            # PLANNING, and anything under runs/ except logs/notes are never agent-writable
            raise ToolError(f"writing {rel.as_posix()} is not allowed in state "
                            f"{flow.state.value} (protected or outside the writable subtrees)")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        _ft.stamp(p)
        # Tool results are consumed by agents on every host. Keep project paths
        # in the API's portable slash form instead of leaking Windows `\\`
        # separators that are frequently copied into later JSON/tool calls.
        return f"wrote {rel.as_posix()} ({len(content.encode('utf-8'))} bytes)"

    if project_mode and name == "edit_project_file":
        p = _inside_project(args.get("path") or "")
        from . import ki_guard
        ki_guard.reject_write(root, p)
        rel = p.relative_to(project_root)
        old, new = args.get("old_string"), args.get("new_string")
        if not isinstance(old, str) or not isinstance(new, str):
            raise ToolError("old_string and new_string must be text")
        if not p.is_file():
            raise ToolError(f"no such project file: {args.get('path')} (create files with write_project_file)")
        writable = {"inputs", "runs", "outputs", "artifacts", "references"}
        calibration_write = (len(rel.parts) >= 2 and rel.parts[0] == "calibration"
                             and rel.parts[1] in {"cases", "kis"})
        if not rel.parts or (rel.parts[0] not in writable and not calibration_write):
            raise ToolError(
                "project writes must stay under inputs, runs, outputs, artifacts, "
                "references, calibration/cases, or calibration/kis")
        if flow is not None and not flow.write_allowed(p):
            raise ToolError(f"writing {rel.as_posix()} is not allowed in state "
                            f"{flow.state.value} (protected or outside the writable subtrees)")
        if _user_only_file(p, project_root):
            raise ToolError("that file is a request card for the user; it cannot be edited")
        if p.stat().st_size > 1_000_000:
            raise ToolError(f"{rel.as_posix()} is over 1 MB; edit_project_file is for small text files")
        try:
            _ft.check_seen(p, rel.as_posix())
            raw = p.read_bytes()
            if b"\0" in raw[:8192]:
                raise _ft.FileToolError(f"{rel.as_posix()} is not a text file")
            content = raw.decode("utf-8")
            updated, n, firsts = _ft.apply_edit(content, old, new, bool(args.get("replace_all")),
                                                rel.as_posix())
        except UnicodeDecodeError:
            raise ToolError(f"{rel.as_posix()} is not UTF-8 text; rewrite it with write_project_file") from None
        except _ft.FileToolError as e:
            raise ToolError(str(e)) from None
        if len(updated.encode("utf-8")) > 1_000_000:
            raise ToolError("the edited file would be over 1 MB; use a KI tool")
        p.write_text(updated, encoding="utf-8", newline="")
        _ft.stamp(p)
        what = f"{n} places" if n > 1 else f"line {firsts[0]}"
        return (f"edited {rel.as_posix()} ({what}). Now:\n"
                + _ft.edit_snippet(updated, firsts[0], new))

    if name == "search_files":
        where = str(args.get("where") or "ki").strip().lower()
        sub = str(args.get("path") or "").replace("\\", "/").strip().strip("/") or "."
        saved = _spilled(sub)
        skip_globs: tuple[str, ...] = ()
        if saved is not None:
            base, s_root, skip = saved, saved.parent.parent, ()
        elif where == "ki":
            base, s_root = _ki_scoped(sub)
            skip = ()
        elif where == "project" and project_mode:
            base, s_root, skip, skip_globs = _inside_project(sub), project_root, ("memory",), _USER_ONLY_GLOBS
            if base != project_root and "memory" in base.relative_to(project_root).parts:
                raise ToolError(f"no such folder or file: {sub}")   # hidden like list_project_files
        elif where == "work" and setup_mode:
            base, s_root, skip, skip_globs = _inside_work(sub), workroot, (), _USER_ONLY_GLOBS
        else:
            raise ToolError("where must be " + " or ".join(
                ["'ki'"] + (["'project'"] if project_mode else []) + (["'work'"] if setup_mode else [])))
        if not base.exists():
            raise ToolError(f"no such folder or file: {sub}")
        if base.is_file() and _user_only_file(base, project_root):
            raise ToolError("that file contains private user-only request details")
        try:
            return _ft.search(str(args.get("pattern") or ""), base, s_root,
                              include=str(args.get("include") or ""), skip_names=skip,
                              skip_globs=skip_globs)
        except _ft.FileToolError as e:
            raise ToolError(str(e)) from None

    if project_mode and name == "write_project_data_tool":
        from . import project_data_tools
        from .flowgate import FlowDenied
        if flow is None or flow.state.value not in {"PLANNING", "REPLAN_REQUIRED"}:
            raise ToolError("Project data source authoring is available only during planning or replan")
        required = {"ki", "name", "source", "purpose"}
        if not required <= set(args) or set(args) - required - {"output_formats"}:
            raise ToolError("Provide ki, name, source, purpose and optional output_formats only")
        if "output_formats" in args and (not isinstance(args["output_formats"], list) or not args["output_formats"]):
            raise ToolError("output_formats must be a nonempty list of explicit supported output contracts")
        if not isinstance(args["ki"], str) or not args["ki"]:
            raise ToolError("ki must explicitly name a selected model")
        try:
            selected_name, _ = flow.ki_root_for(args["ki"], root)
            format_args = {"output_formats": args["output_formats"]} if "output_formats" in args else {}
            return json.dumps(project_data_tools.write(project_root, selected_name, args["name"],
                                                       args["source"], args["purpose"], **format_args), ensure_ascii=False)
        except (FlowDenied, OSError, ValueError, TypeError, SyntaxError) as exc:
            raise ToolError(str(exc)) from None

    if project_mode and name in {"run_ki_tool", "run_project_data_tool"}:
        if any(key in args for key in ("stdin", "stdin_text")):
            raise ToolError("Native stdin comes only from the approved plan step; "
                            "do not supply stdin or stdin_text to an execution call")
        project_data = name == "run_project_data_tool"
        if project_data and flow is None:
            raise ToolError("Project data tools require a current approved Flow plan")
        if project_data and (set(args) - {"ki", "tool_path", "plan_step_id", "arguments", "cwd", "timeout_seconds"}
                             or any(not isinstance(args.get(k), str) or not args[k]
                                    for k in ("ki", "tool_path", "plan_step_id"))):
            raise ToolError("Provide selected ki, tool_path, plan_step_id and only the reviewed invocation fields")
        tool_ki_name, tool_root = getattr(ki, "name", root.name), root
        requested_tool_root = Path(ki.root)
        if flow is not None:
            from .flowgate import FlowDenied
            try:
                tool_ki_name, tool_root = flow.ki_root_for(args.get("ki"), root)
            except FlowDenied as e:
                raise ToolError(str(e)) from None
            requested_tool_root = Path(tool_root)
            tool_root = requested_tool_root.resolve()
        def _inside_tool_ki(rel: str, _root=tool_root) -> Path:
            # same containment rule as _inside, against the KI this call names (multi-KI runs)
            if Path(rel).is_absolute():
                hint = ""
                try:
                    candidate = Path(rel).resolve()
                    relative = candidate.relative_to(_root)
                    if candidate.suffix.casefold() == ".py" and is_ki_tool(_root, candidate):
                        hint = (f". For this shipped Python tool use tool_path={relative.as_posix()!r} "
                                "relative to the KI root (including tools/ when present). "
                                "Keep the approved plan and arguments unchanged.")
                except (OSError, ValueError, RuntimeError):
                    pass
                raise ToolError(f"absolute paths are not accepted: {rel}{hint}")
            p = (_root / rel).resolve()
            if p != _root and _root not in p.parents:
                raise ToolError(f"path escapes the KI package: {rel}")
            return p
        from ki_tools_common.flow.tools import is_declared_binary, is_ki_tool
        requested = str(args.get("tool_path") or "")
        binary = not project_data and is_declared_binary(tool_root, requested)
        if project_data:
            from . import project_data_tools
            from ki_tools_common.flow import project_tools
            try:
                script = project_tools.source_path(project_root, tool_ki_name, requested)
                _, approved_args, approved_cwd, approved_timeout = project_data_tools.invocation(
                    flow, tool_ki_name, script, args.get("plan_step_id"), args)
                args = {**args, "arguments": approved_args,
                        "cwd": approved_cwd.relative_to(project_root).as_posix(), "timeout_seconds": approved_timeout}
            except (FlowDenied, OSError, ValueError, TypeError) as exc:
                raise ToolError(str(exc)) from None
        elif binary:
            script = Path(requested).resolve()
            rel_script = script.name
        else:
            script = _inside_tool_ki(requested)
            try:
                rel_script = script.relative_to(tool_root)
            except ValueError:
                raise ToolError("tool escapes the selected KI")
            if script.suffix.casefold() != ".py" or not is_ki_tool(tool_root, script):
                raise ToolError("run_ki_tool accepts only shipped Python files below tools/ "
                                "or the model binary the KI declares")
        if flow is not None:
            try:
                flow.check_step_tool(args.get("plan_step_id"), tool_ki_name, script)
            except FlowDenied as exc:
                raise ToolError(str(exc)) from None
        from . import project_paths
        try:
            selected = getattr(getattr(flow, "ctx", None), "selected_kis", []) or []
            tool_cfg = project_paths.execution_config(
                project_root, tool_ki_name, requested_tool_root,
                fallback=cfg if len(selected) <= 1 else None)
        except (OSError, ValueError) as exc:
            raise ToolError(f"cannot resolve runtime for {tool_ki_name}: {exc}") from None
        arguments = args.get("arguments") or []
        if (not isinstance(arguments, list) or len(arguments) > 100 or
                not all(isinstance(x, str) and len(x) <= 4000 for x in arguments)):
            raise ToolError("arguments must be a list of short strings")
        cwd = _inside_project(args.get("cwd") or ".")
        if not cwd.is_dir():
            raise ToolError(f"project directory does not exist: {args.get('cwd')}")
        # The common execution seam checks argument confinement for API and
        # CLI together, after selecting and verifying this KI's launch config.
        timeout = max(1, min(int(args.get("timeout_seconds") or 600), 3600))
        from .execution import execute_ki_tool
        from .flowgate import FlowDenied
        try:
            result = execute_ki_tool(
                flow=flow, cfg=tool_cfg, project=project_root, ki=tool_ki_name, ki_root=requested_tool_root,
                tool=script, arguments=arguments, cwd=cwd, plan_step_id=args.get("plan_step_id"),
                python_tool=not binary, timeout=timeout, provider_id=provider_id,
                stop=stop, turn_id=turn_id, project_data_tool=project_data)
        except FlowDenied as e:
            raise ToolError(str(e)) from None
        headline = (f"exit_code={result.exit_code}" if result.exit_code is not None
                    else result.detail)
        if result.receipt_error and result.status != "timed_out":
            raise ToolError(f"{headline}\n[receipt NOT written: {result.receipt_error}]\n{result.output}")
        receipt = (f"[RECEIPT] {json.dumps(result.receipt, ensure_ascii=False)}\n"
                   if result.receipt else "")
        error = f"\n[receipt not written: {result.receipt_error}]" if result.receipt_error else ""
        detail = f"\n{result.detail}" if result.exit_code is not None and result.detail else ""
        return f"{headline}\n{receipt}{result.output}{detail}{error}"

    if project_mode and name == "write_calibration_adapter":
        from . import calibration as _calibration
        from .flowgate import FlowDenied
        if flow is None or flow.state.value not in {"PLANNING", "REPLAN_REQUIRED"}:
            raise ToolError("Calibration adapter preparation is available only during project planning")
        if set(args) != {"ki", "contract", "runner_source"} or not isinstance(args.get("ki"), str) or not args["ki"]:
            raise ToolError("Provide only the selected ki, contract and runner_source")
        try:
            selected_name, _ = flow.ki_root_for(args["ki"], root)
            return json.dumps(_calibration.write_adapter(project_root, selected_name,
                args["contract"], args["runner_source"]), ensure_ascii=False)
        except (FlowDenied, OSError, RuntimeError, TypeError, ValueError, SyntaxError) as exc:
            raise ToolError(str(exc)) from None

    if project_mode and name == "run_calibration":
        from . import calibration as _calibration
        calib_before = None
        calib_started = time.time()
        # Materialize missing adapter copies before resolving the bytes the
        # reviewer authorized. Existing project-owned adapters are preserved.
        _calibration.ensure_project(project_root, [ki])
        try:
            binding, adapter_snapshot = _calibration.prepare_invocation(project_root, ki.name, args)
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            raise ToolError(str(exc)) from None
        expected_approval = None
        approved_step = None
        calib_inputs = None
        if flow is not None:
            from . import flowgate as _fg
            from .flowgate import FlowDenied
            try:
                approved_step = flow.check_calibration_step(
                    args.get("plan_step_id"), ki.name, adapter_snapshot.runner_path, binding)
                expected_approval = flow.approval_id
                calib_inputs = flow.capture_step_inputs(approved_step,
                    [str(adapter_snapshot.contract_path), str(adapter_snapshot.runner_path)], project_root)
            except FlowDenied as e:
                raise ToolError(str(e)) from None
            calib_before = _fg._snapshot(project_root, subs=("inputs", "outputs", "artifacts", "runs/logs", "calibration/runs"))
        try:
            # Calibration dispatches through its own runner, rather than the
            # common KI-tool launcher. It needs the same exact-project check.
            from . import project_verification
            project_verification.require_current(project_root, ki.name, Path(ki.root))
            # The interpreter run_ki_tool would use for this KI; the worker
            # gives it to a contract that names its interpreter bare.
            from . import project_paths
            selected = getattr(getattr(flow, "ctx", None), "selected_kis", []) or []
            calibration_python = project_paths.execution_config(
                project_root, ki.name, root,
                fallback=cfg if len(selected) <= 1 else None).python
            result = _calibration.run_project(
                project=project_root,
                ki_name=ki.name,
                ki_path=root,
                obs_shape_by_var=binding["obs_shape_by_var"],
                algorithm=binding["algorithm"], budget=binding["budget"], seed=binding["seed"],
                determining_metric=binding["determining_metric"],
                expected_case_id=binding["expected_case_id"],
                stop=stop, turn_id=turn_id, adapter_snapshot=adapter_snapshot,
                approved_binding=binding if flow is not None else None,
                python=str(calibration_python) if calibration_python else None,
            )
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            raise ToolError(str(exc)) from None
        report = result.get("report") if isinstance(result.get("report"), dict) else {}
        summary = {
            "run_id": result.get("run_id"),
            "status": report.get("status"),
            "promotable": report.get("promotable"),
            "backend": report.get("backend"),
            "best_loss": report.get("best_loss"),
            "best_params": report.get("best_params"),
            "reason": report.get("reason"),
            "report_path": result.get("report_path"),
            "log_path": result.get("log_path"),
            "log_tail": result.get("log_tail"),
        }
        if flow is not None:
            from .flowgate import FlowDenied
            try:
                _kname = getattr(ki, "name", root.name)
                input_paths = [str(adapter_snapshot.contract_path), str(adapter_snapshot.runner_path)]
                for item in (flow.inventory or {}).get("items") or []:
                    if item.get("id") in (approved_step or {}).get("inputs", []):
                        input_paths.extend(str(p) for p in item.get("local_paths") or [])
                summary["receipt"] = flow.record_tool_run(
                    ki=_kname, ki_root=root,
                    command=["geoforge-calibration", _kname, binding["algorithm"],
                             "--budget", str(binding["budget"]), "--seed", str(binding["seed"]),
                             "--adapter", str(adapter_snapshot.runner_path)],
                    cwd=project_root, started_at=calib_started, finished_at=time.time(),
                    exit_code=0 if str(report.get("status") or "").lower() in ("ok", "success", "completed", "done") else 1,
                    before=calib_before, plan_step_id=args.get("plan_step_id"),
                    expected_approval_sha256=expected_approval,
                    input_arguments=input_paths,
                    input_snapshot=calib_inputs,
                    calibration_result=result,
                    stdout_tail=str(result.get("log_tail") or ""),
                    execution_status=("stopped" if report.get("status") in {"stopped", "interrupted"} else None))
            except FlowDenied as e:
                raise ToolError(str(e)) from None
        return json.dumps(summary, indent=2, ensure_ascii=False, default=str)

    if project_mode and name == "request_replan":
        if flow is None:
            raise ToolError("request_replan is available only in a flow-managed project")
        from .flowgate import FlowDenied
        try:
            return flow.request_replan(str(args.get("reason") or ""))
        except FlowDenied as e:
            raise ToolError(str(e)) from None

    if project_mode and name == "write_plan":
        if flow is None:
            raise ToolError("write_plan is available only in a flow-managed project")
        if args.get("_vendor_argument_error"):
            raise ToolError(
                f"write_plan arguments were not delivered intact: {args['_vendor_argument_error']}. "
                "Call write_plan twice: once with only plan, once with only data_inventory; "
                "GeoForge merges the two before validating.")
        plan_doc, inv_doc = args.get("plan"), args.get("data_inventory")
        for key, value in (("plan", plan_doc), ("data_inventory", inv_doc)):
            if isinstance(value, str):
                try:
                    value = json.loads(value)
                except json.JSONDecodeError as e:
                    raise ToolError(f"{key} is not valid JSON: {e}") from None
            if value is not None and not isinstance(value, dict):
                raise ToolError(f"{key} must be a JSON object")
            if key == "plan":
                plan_doc = value
            else:
                inv_doc = value
        # Two-call submission: keep the half that arrived until the other one comes.
        parts = getattr(flow, "pending_plan_parts", None) or {}
        if plan_doc is not None:
            parts["plan"] = plan_doc
        if inv_doc is not None:
            parts["data_inventory"] = inv_doc
        flow.pending_plan_parts = parts
        if "plan" not in parts or "data_inventory" not in parts:
            have = "plan" if "plan" in parts else "data_inventory"
            missing = "data_inventory" if have == "plan" else "plan"
            return (f"Received {have}; now call write_plan again with only {missing}. "
                    "Nothing is validated or written until both halves are in.")
        plan_doc, inv_doc = parts["plan"], parts["data_inventory"]
        flow.pending_plan_parts = {}
        errs = flow.write_plan(plan_doc, inv_doc)
        if errs:
            return "PLAN NOT WRITTEN — fix these and call write_plan again:\n- " + "\n- ".join(errs[:30])
        return ("Plan files written: runs/plan.json, runs/data-inventory.json. Stop here: GeoForge "
                "shows the plan to the user; execution starts in a separate session after approval.")

    if project_mode and name == "estimate_preparation":
        from . import obs_access, obs_prepare
        if flow is None:
            raise ToolError("Preparation estimates require a project session")
        if getattr(flow, "state", None) is not None and flow.state.value == "RESOLVING_KIS":
            used = getattr(flow, "intake_estimates", 0)
            if used >= INTAKE_ESTIMATE_CAP:
                raise ToolError(f"at most {INTAKE_ESTIMATE_CAP} data estimates during task "
                                "understanding; finish the intake before estimating more")
            flow.intake_estimates = used + 1
        try:
            return json.dumps(obs_prepare.record_estimate(flow.project, args), ensure_ascii=False)
        except (obs_access.ObsAccessError, TypeError, ValueError, OSError) as error:
            raise ToolError(str(error)) from None

    if project_mode and name in ("search_catalogue", "describe_dataset", "estimate_clip"):
        # Thin adapters over the legacy multi-mode handler (removed in step 2).
        if name == "describe_dataset":
            args = {"describe_dataset_id": str(args.get("dataset_id") or "")}
        elif name == "estimate_clip":
            if flow is not None and getattr(flow, "state", None) is not None \
                    and flow.state.value == "RESOLVING_KIS":
                used = getattr(flow, "intake_estimates", 0)
                if used >= INTAKE_ESTIMATE_CAP:
                    raise ToolError(f"at most {INTAKE_ESTIMATE_CAP} clip estimates during task "
                                    "understanding; finish the intake, estimate the rest in planning")
                flow.intake_estimates = used + 1
            args = {"subset_request": {k: v for k, v in args.items()
                                       if k in ("dataset_id", "bbox", "variables", "start", "end")}}
        else:
            args = dict(args)
            if args.get("parent_id"):
                args["resolve_dataset_id"] = args.pop("parent_id")
        name = "search_observation_data"

    if project_mode and name == "search_observation_data":
        from . import obs_access
        try:
            if sum((bool(args.get('describe_dataset_id')), bool(args.get('resolve_dataset_id')),
                    args.get('subset_request') is not None)) > 1:
                raise ValueError('Choose one of describe, resolve or subset estimate per call')
            if args.get('subset_request') is not None:
                from . import obs_subset
                if flow is None:
                    raise ValueError('Subset estimates require a project session')
                return json.dumps(obs_subset.estimate(flow.project, args['subset_request']), ensure_ascii=False)
            result = obs_access.search_catalogue(
                q=str(args.get("query") or ""),
                offset=int(args.get("offset") or 0),
                limit=int(args.get("limit") or 25),
                bbox=args.get("bbox") or None, start=args.get("start") or None,
                end=args.get("end") or None, variable=str(args.get("variable") or ""),
                category=str(args.get("category") or ""),
                describe_dataset_id=str(args.get("describe_dataset_id") or ""),
                resolve_dataset_id=str(args.get("resolve_dataset_id") or ""),
                time_step=str(args.get("time_step") or ""),
                delivery=str(args.get("delivery") or ""))
        except (obs_access.ObsAccessError, TypeError, ValueError) as error:
            raise ToolError(str(error)) from None
        return json.dumps(result, indent=2, ensure_ascii=False)

    if project_mode and name == "describe_download_target":
        if set(args) - {"url", "item_id", "filename"}:
            raise ToolError("describe_download_target accepts only url, item_id and optional filename")
        from . import flowgate
        flowgate.load()
        from ki_tools_common.flow.public_downloads import target
        try:
            return json.dumps(target(args.get("item_id"), args.get("url"), args.get("filename")),
                              ensure_ascii=False)
        except ValueError as error:
            raise ToolError(str(error)) from None

    if project_mode and name == "fetch_data":
        if flow is None:
            raise ToolError("fetch_data is available only in a flow-managed project")
        from .flowgate import FlowDenied
        try:
            info = flow.fetch(str(args.get("url") or ""), str(args.get("item_id") or ""),
                              filename=args.get("filename"), plan_step_id=args.get("plan_step_id"))
        except FlowDenied as e:
            raise ToolError(str(e)) from None
        except (OSError, ValueError) as e:
            raise ToolError(f"download failed: {e}") from None
        return "[RECEIPT] " + json.dumps(info, ensure_ascii=False)

    if project_mode and name == "create_project_plot":
        from .plotting import PlotError, _number, render_svg
        p = _inside_project(args.get("output_path") or "")
        rel = p.relative_to(project_root)
        if not rel.parts or rel.parts[0] != "artifacts" or p.suffix.lower() != ".svg":
            raise ToolError("plot output_path must be a .svg file below artifacts/")
        plot_args = dict(args)
        source_metadata = None
        if args.get("source_path"):
            source = _inside_project(args.get("source_path") or "")
            if not source.is_file() or source.suffix.lower() != ".csv":
                raise ToolError("plot source_path must be a project CSV file")
            x_column = str(args.get("x_column") or "")
            requested = args.get("series") or []
            if not isinstance(requested, list) or not 1 <= len(requested) <= 12:
                raise ToolError("series must contain between 1 and 12 data series")
            if not x_column or not all(
                    isinstance(item, dict) and item.get("y_column")
                    for item in requested):
                raise ToolError("CSV plots require x_column and y_column for every series")
            try:
                # Parse and hash the same bounded byte snapshot, including BOM/newlines.
                with source.open("rb") as handle:
                    source_bytes = handle.read(20_000_001)
                if len(source_bytes) > 20_000_000:
                    raise ToolError("plot CSV is larger than 20 MB")
                reader = csv.DictReader(io.StringIO(source_bytes.decode("utf-8-sig"), newline=""))
                headers = reader.fieldnames or []
                if (any(not column.strip() for column in headers)
                        or len(set(headers)) != len(headers)):
                    raise ToolError("plot CSV requires unique, nonempty column headers")
                rows = list(reader)
            except (OSError, UnicodeError, csv.Error) as e:
                raise ToolError(f"cannot read plot CSV: {e}") from None
            if not rows:
                raise ToolError("plot CSV has no data rows")
            columns = set(headers)
            y_columns = [str(item["y_column"]) for item in requested]
            missing = [column for column in [x_column, *y_columns]
                       if column not in columns]
            if missing:
                raise ToolError(f"plot CSV is missing columns: {', '.join(missing)}")
            if any(None in row or any(row[column] is None for column in [x_column, *y_columns])
                   for row in rows):
                raise ToolError("plot CSV has a malformed data row; use explicit blank cells for missing values")
            values = []
            try:
                for column in y_columns:
                    # Validate before sampling so invalid text/nonfinite values cannot hide.
                    values.append([None if not row[column].strip()
                                   else _number(row[column], f"CSV column {column}") for row in rows])
            except PlotError as e:
                raise ToolError(str(e)) from None
            # Keep the request and SVG bounded while preserving both endpoints.
            max_rows = max(2, 5000 // len(requested))
            source_row_count = len(rows)
            indices = list(range(source_row_count))
            if len(rows) > max_rows:
                indices = sorted({round(i * (len(rows) - 1) / (max_rows - 1))
                                  for i in range(max_rows)})
                if str(args.get("kind") or "line").lower() == "line" and any(
                        column[a] is not None and column[b] is not None
                        and any(value is None for value in column[a + 1:b])
                        for column in values for a, b in zip(indices, indices[1:])):
                    raise ToolError("plot sampling would hide a missing-value gap; use a shorter source CSV")
            built_series = []
            series_metadata = []
            for item, y_column, column_values in zip(requested, y_columns, values):
                sampled_values = [column_values[i] for i in indices]
                sampled_missing = sum(v is None for v in sampled_values)
                source_missing = sum(v is None for v in column_values)
                built_series.append({
                    "name": item.get("name") or y_column,
                    "axis": item.get("axis") or "left",
                    "x": [rows[i][x_column] for i in indices],
                    "y": sampled_values,
                })
                series_metadata.append({"y_column": y_column,
                    "axis": str(item.get("axis") or "left").lower(),
                    "source_valid_count": source_row_count - source_missing,
                    "source_missing_count": source_missing,
                    "valid_count": len(indices) - sampled_missing,
                    "missing_count": sampled_missing})
            plot_args["series"] = built_series
            source_metadata = {"schema_version": 1,
                "source_path": source.relative_to(project_root).as_posix(),
                "source_sha256": hashlib.sha256(source_bytes).hexdigest(),
                "source_bytes": len(source_bytes), "x_column": x_column,
                "source_row_count": source_row_count, "sampled_row_count": len(indices),
                "sampling": "none" if len(indices) == source_row_count else "uniform_endpoints",
                "sampled_source_row_indices": indices,
                "source_value_count": source_row_count * len(requested),
                "total_slots": len(indices) * len(requested),
                "valid_count": sum(row["valid_count"] for row in series_metadata),
                "missing_count": sum(row["missing_count"] for row in series_metadata),
                "source_valid_count": sum(row["source_valid_count"] for row in series_metadata),
                "source_missing_count": sum(row["source_missing_count"] for row in series_metadata),
                "series": series_metadata}
        try:
            summary = render_svg(plot_args, p, source_metadata=source_metadata)
        except (OSError, PlotError) as e:
            raise ToolError(str(e)) from None
        provenance = ("\n[PLOT_SOURCE] " + json.dumps(source_metadata, ensure_ascii=False)
                      if source_metadata is not None else "")
        return (f"{summary}{provenance}\nInclude it in the reply as: "
                f"![{args.get('title') or p.stem}]({rel.as_posix()})")

    if project_mode and name == "publish_project_view":
        from . import projectview as _projectview
        try:
            state = _projectview.publish(project_root, args, source="direct_api")
        except (OSError, TypeError, ValueError) as exc:
            raise ToolError(str(exc)) from None
        return ("Project View published. GeoForge will render it for this chat.\n" +
                json.dumps({
                    "title": state["title"],
                    "panels": len(state["panels"]),
                    "path": "artifacts/project-view.json",
                }, indent=2, ensure_ascii=False))

    if project_mode and not setup_mode and name == "request_user_action":
        from . import projectrun as _projectrun, setup as _setup
        if (flow is not None
                and flow.state.value in {"RESOLVING_KIS", "PLANNING", "REPLAN_REQUIRED"}):
            from .flowrun import request_planning_question
            try:
                doc = request_planning_question(project_root, args)
            except (OSError, ValueError) as exc:
                raise ToolError(str(exc)) from None
        else:
            doc = _setup.request_user(project_root, args)
        _projectrun.report(progress_root, {
            "status": "waiting_for_user", "summary": doc["title"],
            "blocker": doc,
        }, source="api_handoff")
        return "GeoForge will show this one request to the user:\n" + json.dumps(doc, indent=2)

    if (project_mode or setup_mode) and name == "report_project_progress":
        from . import projectrun as _projectrun
        payload = dict(args or {})
        if (setup_mode and payload.get("status") == "waiting_for_user"
                and not _has_waiting_setup_request(workroot)):
            raise ToolError("To pause setup, call request_user_action with the concrete kind, "
                            "title and message first. A progress report does not create a user request.")
        if flow is not None and "stage" in payload:
            payload.pop("stage")        # plan v3 B5: the flow owns the stage; agents report status/summary
        state = _projectrun.report(progress_root, payload, source="api")
        note = "" if flow is None else "\n(the stage is tracked by GeoForge from the plan/approval/receipts; only status and summary were taken from your report)"
        return "Project status updated:\n" + json.dumps(state, indent=2) + note

    if setup_mode and (setup_context or {}).get("lock_author") and name in {
            "run_builtin_setup", "write_work_file", "replace_work_text", "run_setup_command"}:
        raise ToolError(f"{name} is not available in repair mode: the agent authors a lock and submits it "
                        "with propose_lock; GeoForge proves and installs it. Use inspect_download to hash a release.")

    if setup_mode and name == "propose_lock":
        if not isinstance(args, dict) or set(args) != {"lock_yaml"} or not isinstance(args["lock_yaml"], str):
            raise ToolError("propose_lock accepts only lock_yaml")
        callback = (setup_context or {}).get("propose_lock")
        if not callable(callback):
            raise ToolError("propose_lock requires an active repair-mode setup")
        from . import install as _install
        try:
            with _install.cancellation_context(project_root, stop=stop, turn_id=turn_id):
                return json.dumps(callback(args["lock_yaml"]), ensure_ascii=False)[-60000:]
        except _install.InstallStopped as exc:
            return str(exc)

    if setup_mode and name == "inspect_download":
        if not isinstance(args, dict) or set(args) != {"url"}:
            raise ToolError("inspect_download accepts only url")
        callback = (setup_context or {}).get("inspect_download")
        if not callable(callback):
            raise ToolError("inspect_download requires an active repair-mode setup")
        try:
            return json.dumps(callback(args["url"]), ensure_ascii=False)
        except (ValueError, OSError) as exc:
            raise ToolError(str(exc)) from None

    if setup_mode and name == "request_ki_repair":
        from . import setup_repair_bridge
        if not isinstance(args, dict) or set(args) != {"issue"}:
            raise ToolError("request_ki_repair accepts only issue")
        callback = (setup_context or {}).get("request_ki_repair")
        if not callable(callback):
            raise ToolError("KI repair requires an active GUI setup repair capability")
        try:
            return json.dumps(callback(setup_repair_bridge.issue_argument(args["issue"])),
                              ensure_ascii=False)
        except (ValueError, OSError) as exc:
            raise ToolError(str(exc)) from None

    if setup_mode and name == "prepare_python_runtime":
        from . import setup_bridge
        if not isinstance(args, dict) or set(args) != {"version"}:
            raise ToolError("prepare_python_runtime accepts only version")
        callback = (setup_context or {}).get("prepare_python_runtime")
        if not callable(callback):
            raise ToolError("Python runtime preparation requires an active fresh GUI setup")
        try:
            version = setup_bridge.version_argument(args["version"])
            return json.dumps(callback(version), ensure_ascii=False)
        except (ValueError, OSError) as exc:
            raise ToolError(str(exc)) from None

    if setup_mode and name == "run_builtin_setup":
        callback = (setup_context or {}).get("run_builtin")
        if not callable(callback):
            raise ToolError("the built-in setup runner is unavailable")
        from . import install as _install
        try:
            with _install.cancellation_context(project_root, stop=stop, turn_id=turn_id):
                return str(callback())[-60000:]
        except _install.InstallStopped as exc:
            return str(exc)

    if setup_mode and name == "list_work_files":
        base = _inside_work(args.get("subdir") or ".")
        if not base.is_dir():
            raise ToolError(f"no such workspace directory: {args.get('subdir')}")
        keep = _name_filter(args.get("pattern"), base.relative_to(workroot).as_posix())
        names = _safe_relative_file_listing(
            base, workroot, 800,
            exclude=lambda f: _user_only_file(f, project_root) or (
                keep is not None and not keep(f.relative_to(workroot).as_posix())))
        if keep is not None and not names:
            return f"no workspace files match {str(args.get('pattern')).strip()!r}"
        return "\n".join(names) or "(empty)"

    if setup_mode and name == "read_work_file":
        start, count = _read_page_arguments(args)
        saved = _spilled(args.get("path"))
        if saved is not None:
            return _read_text_page(saved, start, count,
                                   relative_path=str(args.get("path")).replace("\\", "/").strip("/"))
        p = _inside_work(args.get("path") or "")
        if not p.is_file():
            raise ToolError(f"no such workspace file: {args.get('path')}")
        if _user_only_file(p, project_root):
            raise ToolError("that file contains private user-only request details")
        return _read_text_page(p, start, count, relative_path=p.relative_to(workroot).as_posix())

    if setup_mode and name == "write_work_file":
        p = _inside_work(args.get("path") or "")
        from . import ki_guard
        ki_guard.reject_write(root, p)
        relative_parts = {part.lower() for part in p.relative_to(workroot).parts}
        if (bool((setup_context or {}).get("installation_only")) and
                p.parent == workroot and p.name in {
                    "status.json", "installation-test.json",
                    ".geoforge-install.json",
                }):
            raise ToolError(
                f"{p.name} is GeoForge-owned verification state and cannot "
                "be written by the installation agent"
            )
        if (bool((setup_context or {}).get("installation_only")) and
                relative_parts.intersection({"site-packages", "dist-packages"})):
            raise ToolError(
                "installation agents may not write directly into site-packages; "
                "patch the official workspace source and rebuild/install it"
            )
        content = args.get("content")
        if not isinstance(content, str):
            raise ToolError("content must be text")
        if bool((setup_context or {}).get("installation_only")):
            _guard_generated_dependency_shim(p, content)
        if len(content.encode("utf-8")) > 250_000:
            raise ToolError("write_work_file is limited to 250 KB")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return (
            f"wrote {p.relative_to(workroot).as_posix()} "
            f"({len(content.encode('utf-8'))} bytes)"
        )

    if setup_mode and name == "replace_work_text":
        p = _inside_work(args.get("path") or "")
        from . import ki_guard
        ki_guard.reject_write(root, p)
        if not p.is_file():
            raise ToolError(f"no such workspace file: {args.get('path')}")
        relative_parts = {part.lower() for part in p.relative_to(workroot).parts}
        if (bool((setup_context or {}).get("installation_only")) and
                p.parent == workroot and p.name in {
                    "status.json", "installation-test.json",
                    ".geoforge-install.json",
                }):
            raise ToolError(
                f"{p.name} is GeoForge-owned verification state and cannot "
                "be written by the installation agent"
            )
        if (bool((setup_context or {}).get("installation_only")) and
                relative_parts.intersection({"site-packages", "dist-packages"})):
            raise ToolError(
                "installation agents may not patch site-packages in place; "
                "patch the official workspace source and rebuild/install it"
            )
        old, new = args.get("old"), args.get("new")
        if (not isinstance(old, str) or not old or
                not isinstance(new, str)):
            raise ToolError("old must be non-empty text and new must be text")
        try:
            expected = int(args.get("expected_count", 1))
        except (TypeError, ValueError) as error:
            raise ToolError("expected_count must be an integer") from error
        if expected < 1 or expected > 20:
            raise ToolError("expected_count must be 1..20")
        if len(old.encode("utf-8")) > 100_000 or len(new.encode("utf-8")) > 100_000:
            raise ToolError("replacement text is limited to 100 KB")
        raw = p.read_bytes()
        if len(raw) > 5_000_000:
            raise ToolError("replace_work_text is limited to files under 5 MB")
        try:
            text = raw.decode("utf-8", errors="strict")
        except UnicodeDecodeError as error:
            raise ToolError("replace_work_text requires a UTF-8 text file") from error
        updated = _replace_workspace_text(text, old, new, expected)
        p.write_text(updated, encoding="utf-8", newline="")
        return (
            f"replaced {expected} exact match(es) in "
            f"{p.relative_to(workroot).as_posix()}"
        )

    if setup_mode and name == "run_setup_command":
        argv = args.get("argv")
        if (not isinstance(argv, list) or not argv or len(argv) > 100 or
                not all(isinstance(x, str) and x and len(x) <= 4000 for x in argv)):
            raise ToolError("argv must be a non-empty list of short strings")
        executable = argv[0]
        allowed = {
            "git", "cmake", "make", "gmake", "mingw32-make", "ninja",
            "meson", "pkg-config", "micromamba",
            "python", "python3", "pip", "pip3", "uv", "cargo", "rustc", "go",
            "gcc", "g++", "clang", "clang++", "gfortran", "tar", "unzip",
            "7z", "7za", "7zr", "innoextract", "curl", "wget", "patch",
            "sed", "awk", "find", "ls", "cp", "mv", "ln", "ar", "ranlib",
            "dlltool", "gendef", "nm", "objdump", "strip",
            "chmod", "file", "otool", "xcode-select", "brew", "bison", "flex",
            "win_bison", "win_flex", "m4", "swig", "protoc", "cython", "f2py",
            "gcc", "g++", "cc", "c++", "clang", "clang++", "gfortran", "tar", "unzip", "mkdir",
            "curl", "wget", "patch", "sed", "awk", "find", "ls", "cp", "mv", "ln",
            "chmod", "file", "otool", "xcode-select", "brew", "which",
            "cat", "grep", "head", "tail", "uname", "sw_vers",
            "autoreconf", "autoconf", "automake", "aclocal", "libtoolize", "glibtoolize",
            "ar", "ranlib", "nm", "nf-config", "nc-config", "gdal-config",
            "mpicc", "mpicxx", "mpif90", "mpifort", "flex", "bison", "R", "Rscript", "julia", "octave", "octave-cli",
        }
        exe_path = Path(executable)
        executable_name = exe_path.name.lower()
        executable_key = (
            Path(executable_name).stem
            if Path(executable_name).suffix.lower() in {".exe", ".cmd", ".bat"}
            else executable_name
        )
        external_roots = []
        for raw in (setup_context or {}).get("existing_roots") or []:
            try:
                candidate = Path(str(raw)).expanduser().resolve(strict=False)
            except (OSError, RuntimeError):
                continue
            external_roots.append(candidate.parent if candidate.is_file() else candidate)
        # ``Path.is_absolute`` alone does not distinguish a Windows relative
        # executable (``binaries\\tools\\python.exe``) from a bare command.
        # Treat both native separators as paths before consulting the command
        # allowlist; otherwise a real workspace-local toolchain is rejected as
        # an unknown command exactly when the setup agent tries to use it.
        if exe_path.is_absolute() or "/" in executable or "\\" in executable:
            resolved = (workroot / exe_path).resolve() if not exe_path.is_absolute() else exe_path.resolve()
            cfg_python = Path(cfg.python).resolve()
            permitted_roots = [workroot, root,
                               Path(cfg.roles.get("binaries", workroot)).resolve(),
                               *external_roots]
            if resolved != cfg_python and not any(
                    resolved == base or base in resolved.parents for base in permitted_roots):
                # A workspace venv may use a different installed Python than cfg.python.
                # Validate its actual prefix, without dereferencing the launcher we execute.
                launcher = (workroot / exe_path) if not exe_path.is_absolute() else exe_path
                launcher = launcher.parent.resolve() / launcher.name
                workspace_venv = False
                if (workroot in launcher.parents and
                        re.fullmatch(r"python(?:\d+(?:\.\d+)*)?(?:\.exe)?", launcher.name)):
                    probe_env = {key: value for key, value in os.environ.items()
                                 if not any(secret in key.upper() for secret in
                                            ("API_KEY", "TOKEN", "SECRET", "PASSWORD", "CREDENTIAL"))}
                    from .paths import model_python_environment
                    probe_env = model_python_environment(probe_env)
                    try:
                        probe = subprocess.run(
                            [str(launcher), "-c", "import sys; print(sys.prefix)"],
                            capture_output=True, text=True, timeout=10, env=probe_env)
                        prefix = Path(probe.stdout.strip()).resolve()
                        workspace_venv = (probe.returncode == 0 and
                                          (prefix == workroot or workroot in prefix.parents))
                    except (OSError, subprocess.TimeoutExpired, ValueError):
                        pass
                if not workspace_venv:
                    hint = (f" Use the allowlisted tool name {exe_path.name!r} without an absolute path."
                            if exe_path.name in allowed else "")
                    raise ToolError(f"executable is outside the setup workspace: {executable}.{hint}")
            if (os.name == "nt" and resolved.suffix.lower() == ".exe" and
                    resolved.is_file()):
                try:
                    with resolved.open("rb") as executable_file:
                        pe_header = executable_file.read(2)
                except OSError as error:
                    raise ToolError(
                        f"cannot inspect Windows executable: {error}") from error
                if pe_header != b"MZ":
                    raise ToolError(
                        f"{resolved.name} is not a Windows PE executable (missing "
                        "MZ header); if the download endpoint returned an archive, "
                        "extract the real executable before running it"
                    )
            # Validate the resolved target, but execute the original venv path.
            # Dereferencing venv/bin/python here launches the base interpreter
            # without pyvenv.cfg and can send pip installs outside the workspace.
            argv[0] = str((workroot / exe_path).absolute()
                          if not exe_path.is_absolute() else exe_path)
        elif executable_key not in {item.lower() for item in allowed}:
            raise ToolError(f"command is not in the setup allowlist: {executable}")
        if executable_key == "brew" and len(argv) > 1 and argv[1] not in (
                "--prefix", "--version", "list", "info", "config"):
            raise ToolError("Homebrew changes require the user; create a permission request")

        cwd = _inside_work(args.get("cwd") or ".")
        if not cwd.is_dir():
            raise ToolError(f"command directory does not exist: {args.get('cwd')}")
        _guard_setup_preflight_route(argv, cwd, root, cfg.python)
        if (bool((setup_context or {}).get("installation_only"))
                or Path(argv[0]).name.lower() in {"r", "rscript", "julia", "octave", "octave-cli"}):
            _guard_installation_only_command(argv, cwd, workroot)
            _guard_local_dependency_shim_wheels(argv, cwd, workroot)
        # Reject path arguments that escape the workspace. This is not a
        # shell, but programs such as cp, curl and git still accept output
        # paths of their own. Compiler/system include flags are allowed only
        # for the conventional read-only roots they genuinely need.
        readable_system_roots = tuple(Path(p) for p in (
            "/usr", "/opt/homebrew", "/Library/Frameworks",
        ))

        def check_path_token(token: str) -> None:
            value = token.split("=", 1)[1] if token.startswith("-") and "=" in token else token
            if value.startswith(("http://", "https://", "git@")):
                return
            if not (value.startswith(("/", "./", "../")) or
                    "/" in value or "\\" in value):
                return
            candidate = Path(value)
            resolved = candidate.resolve() if candidate.is_absolute() else (cwd / candidate).resolve()
            allowed_workspace = any(
                resolved == base or base in resolved.parents
                for base in (workroot, root,
                             Path(cfg.roles.get("binaries", workroot)).resolve(),
                             *external_roots)
            )
            allowed_system = any(
                resolved == base or base in resolved.parents for base in readable_system_roots)
            if not allowed_workspace and not allowed_system:
                raise ToolError(f"command path escapes the setup workspace: {value}")

        for token in argv[1:]:
            check_path_token(token)
        if Path(argv[0]).name in ("python", "python3") or Path(argv[0]).resolve() == Path(cfg.python).resolve():
            if "-c" in argv:
                raise ToolError("inline Python is unavailable; write a workspace script and run it")
        timeout = max(1, min(int(args.get("timeout_seconds") or 300), 3600))
        # Some scientific executables ignore conventional --help/--version
        # flags and immediately enter their normal blocking input loop.  A
        # startup probe is only a load/response check, so never let one make
        # the Setup UI appear frozen for the normal five-minute command limit.
        if (bool((setup_context or {}).get("installation_only")) and
                len(argv) == 2 and argv[1] in _INSTALL_ONLY_PROBE_FLAGS):
            timeout = min(timeout, 20)
        extra_env = args.get("env") or {}
        if not isinstance(extra_env, dict):
            raise ToolError("env must be an object")
        safe_env = {}
        path_prefix: list[str] = []
        banned = {"HOME", "SHELL", "DYLD_INSERT_LIBRARIES", "PYTHONPATH", "PIP_REQUIRE_VIRTUALENV"}
        workspace_path_env = {
            "CONDA_PKGS_DIRS", "CONDA_ENVS_DIRS", "MAMBA_ROOT_PREFIX",
            "CONDA_PREFIX", "CONDARC", "MAMBARC", "MSYS2_ROOT",
            "PETSC_DIR", "TMP", "TEMP", "TMPDIR",
        }
        for key, value in extra_env.items():
            if (not re.fullmatch(r"[A-Z_][A-Z0-9_]{0,63}", str(key)) or
                    key in banned or not isinstance(value, str) or len(value) > 8000):
                raise ToolError(f"unsafe environment override: {key}")
            if key == "PATH":
                for entry in value.split(os.pathsep):
                    if not entry:
                        continue
                    candidate = Path(entry)
                    resolved = (candidate.resolve() if candidate.is_absolute()
                                else (cwd / candidate).resolve())
                    if not any(
                            resolved == base or base in resolved.parents
                            for base in (workroot, root,
                                         Path(cfg.roles.get(
                                             "binaries", workroot)).resolve(),
                                         *external_roots)):
                        raise ToolError(
                            f"PATH entry escapes the setup workspace: {entry}")
                    path_prefix.append(str(resolved))
                continue
            if key in workspace_path_env:
                for entry in value.split(os.pathsep):
                    if not entry:
                        continue
                    candidate = Path(entry)
                    resolved = (candidate.resolve() if candidate.is_absolute()
                                else (cwd / candidate).resolve())
                    if resolved != workroot and workroot not in resolved.parents:
                        raise ToolError(
                            f"environment path escapes the setup workspace: "
                            f"{key}={entry}")
            safe_env[key] = value
        if Path(argv[0]).name.lower() == "julia" and len(argv) > 2:
            from . import jpackage
            jpackage.guard(argv[1:], cwd, workroot)
            safe_env.update(jpackage.startup_env(jpackage.scoped(argv[8], cwd, workroot)))
        # A tool or build script must never inherit the API key that is driving
        # the agent. Keep the normal build environment, remove credentials.
        child_env = {
            key: value for key, value in os.environ.items()
            if not any(secret in key.upper() for secret in (
                "API_KEY", "TOKEN", "SECRET", "PASSWORD", "CREDENTIAL"))
        }
        from .paths import with_ki_tools_common
        child_env = with_ki_tools_common(cfg, child_env)
        if provider_id:
            from .settings import with_provider_proxy
            child_env = with_provider_proxy(provider_id, child_env)
        command_path = Path(argv[0]).resolve()
        if (os.name == "nt" and command_path.name.lower() == "pacman.exe"
                and workroot in command_path.parents
                and tuple(part.lower() for part in command_path.parts[-3:])
                    == ("usr", "bin", "pacman.exe")):
            # Portable pacman's post-install hooks need its own sh/coreutils.
            # A GUI-launched parent need not have any MSYS2 tools on PATH.
            path_prefix.insert(0, str(command_path.parent))
        if path_prefix:
            safe_env["PATH"] = os.pathsep.join(
                [*path_prefix, child_env.get("PATH", "")])
        pip_guard = "true"
        # Conda prefixes are isolated too, although pip does not call them venvs.
        # Permit that interpreter's pip only after checking its actual prefix.
        if len(argv) > 2 and argv[1:3] == ["-m", "pip"]:
            try:
                prefix_probe = subprocess.run(
                    [argv[0], "-c", "import sys; print(sys.prefix)"],
                    cwd=str(cwd), env=child_env, capture_output=True,
                    text=True, timeout=10)
                prefix = Path(prefix_probe.stdout.strip()).resolve()
                if prefix_probe.returncode == 0 and (prefix == workroot or workroot in prefix.parents):
                    pip_guard = "false"
            except (OSError, subprocess.TimeoutExpired, ValueError):
                pass
        from contextlib import nullcontext
        isolate_probe = (bool((setup_context or {}).get("installation_only"))
                         and Path(argv[0]).is_absolute() and len(argv) == 2
                         and argv[1] in _INSTALL_ONLY_PROBE_FLAGS)
        if isolate_probe:
            timeout = min(timeout, 25)
        from . import execution
        from .install import scratch_directory
        proc = None
        try:
            directory = (scratch_directory("startup-probe-", str(workroot))
                         if isolate_probe else nullcontext(str(cwd)))
            with directory as execution_cwd:
                # Its own session, tree-killed on timeout, ended by the chat's Stop.
                # (On Windows, run_process also closes stdin for every launch.)
                proc = execution.run_process(
                    argv, cwd=execution_cwd, env={**child_env, **safe_env, "PIP_REQUIRE_VIRTUALENV": pip_guard,
                                                "PYTHONDONTWRITEBYTECODE": "1"},
                    timeout=timeout, project=project_root,
                    stop=stop, turn_id=turn_id,
                    stdin=subprocess.DEVNULL if isolate_probe else None,
                )
        except OSError as e:
            # Only a failure before the launch is FAILED_TO_START; a probe that
            # ran keeps its collected result whatever its directory cleanup did.
            if proc is None:
                proc = execution.ProcessRun("not_launched", None, error=e)
        tail = (proc.stdout + proc.stderr)[-12000:]
        if proc.status == "not_launched":
            # A non-executable script, missing command, or platform launch
            # error is normal repair-loop evidence.  Let the model see it and
            # choose another invocation (usually ``python3 script.py``)
            # instead of aborting the entire API turn.
            return f"FAILED_TO_START: {type(proc.error).__name__}: {proc.error}"
        if proc.status == "timed_out":
            return f"TIMEOUT after {timeout}s\n{tail}"
        if proc.status == "stopped":
            return ("STOPPED by the user before the command started" if proc.process_started is False
                    else f"STOPPED by the user; the command and everything it started were signalled.\n{tail}")
        output = proc.stdout[-25000:] + "\n" + proc.stderr[-25000:]
        if isolate_probe:
            output = "Startup probe used an empty workspace directory (no bundled case inputs).\n" + output
        return f"exit_code={proc.returncode}\n{output}"

    if setup_mode and project_mode and name == "publish_setup_output":
        source = _inside_work(args.get("source") or "")
        destination = _inside_project(args.get("destination") or "")
        if not source.exists():
            raise ToolError(f"no such generated setup output: {args.get('source')}")
        source_rel = source.relative_to(workroot)
        destination_rel = destination.relative_to(project_root)
        if not source_rel.parts or source_rel.parts[0] not in {"outputs", "runs", "data"}:
            raise ToolError("published setup files must come from outputs, runs, or data")
        writable = {"inputs", "runs", "outputs", "artifacts", "references"}
        if not destination_rel.parts or destination_rel.parts[0] not in writable:
            raise ToolError("published files must stay in a project data folder")

        candidates = [source] if source.is_file() else list(source.rglob("*"))
        # A scientific run directory commonly links its executable and shared
        # model tables back into the same setup workspace.  Those links are
        # safe to publish as normal files when their targets remain inside the
        # workspace.  Keeping the links themselves would make the chat project
        # non-portable, while rejecting them prevented an otherwise successful
        # run from being archived at all.
        files: list[tuple[Path, Path]] = []
        link_count = 0
        for item in candidates:
            if item.is_symlink():
                try:
                    resolved = item.resolve(strict=True)
                except OSError as e:
                    raise ToolError(f"generated output contains a broken symbolic link: {item.name}") from e
                if resolved != workroot and workroot not in resolved.parents:
                    raise ToolError(
                        f"generated output link escapes the setup workspace: {item.name}")
                if not resolved.is_file():
                    raise ToolError(
                        f"generated output contains a symbolic directory: {item.name}")
                files.append((item, resolved))
                link_count += 1
            elif item.is_file():
                files.append((item, item))
        if len(files) > 2000:
            raise ToolError("generated output contains more than 2,000 files")
        total = sum(copy_source.stat().st_size for _, copy_source in files)
        if total > 512 * 1024 * 1024:
            raise ToolError("generated output is larger than the 512 MB publish limit")
        if source.is_file():
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(files[0][1], destination)
        else:
            destination.mkdir(parents=True, exist_ok=True)
            for item, copy_source in files:
                target = destination / item.relative_to(source)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(copy_source, target)
        link_note = (f", {link_count} internal links copied as files"
                     if link_count else "")
        return (
            f"published {source_rel.as_posix()} to {destination_rel.as_posix()} "
            f"({len(files)} files, {total} bytes{link_note})"
        )

    if setup_mode and name == "request_user_action":
        from . import projectrun as _projectrun, setup as _setup
        if not _valid_setup_request_payload(args):
            raise ToolError("request_user_action requires a supported kind and nonempty "
                            "string title and message; no user request was saved.")
        doc = _setup.request_user(workroot, args)
        _projectrun.report(progress_root, {
            "stage": "software", "status": "waiting_for_user",
            "summary": doc["title"], "blocker": doc,
        }, source="api_handoff")
        return "GeoForge is now waiting for the user:\n" + json.dumps(doc, indent=2)

    raise ToolError(f"unknown tool {name}")


# --- wire formats -----------------------------------------------------------

def provider_failure(label: str, error: str) -> str:
    """Name the provider error that ended an agent's work, and what the user can do."""
    match = re.match(r"HTTP (\d{3}) from \S+: (.*)", error, re.S)
    code = int(match.group(1)) if match else None
    said = error
    if match:
        said = f"HTTP {code}"
        try:
            reason = json.loads(match.group(2))["error"]["message"]
            said += f" {str(reason)[:200]}"
        except (ValueError, KeyError, TypeError):
            pass
    if code == 402:
        advice = "The account has no balance left. Top it up or choose another AI connection, then try again."
    elif code in (401, 403):
        advice = "The API key was refused. Check it in Settings, then try again."
    elif code == 429:
        advice = "The provider is limiting requests or its quota is used up. Wait, then try again."
    elif code is not None and code < 500:
        advice = "The provider rejected the request. Try again; if it repeats, choose another AI connection."
    else:
        advice = "The service is busy or unreachable. Try again later."
    return f"{label} could not continue ({said[:300]}). {advice}"


#: Idle keep-alive connections per provider host. A turn makes one provider call per step; reusing the
#: connection saves a TCP + TLS handshake (often 100-400 ms, more through a slow link) on every step.
_KEEPALIVE_LOCK = threading.Lock()
_KEEPALIVE_POOL: dict[tuple, list] = {}
_KEEPALIVE_MAX = 4


def _checkout_conn(scheme: str, host: str, port: int, timeout: float):
    """An idle connection to this host (reused=True) or a new one (reused=False)."""
    key = (scheme, host, port, os.getpid())
    with _KEEPALIVE_LOCK:
        idle = _KEEPALIVE_POOL.get(key) or []
        conn = idle.pop() if idle else None
    if conn is not None:
        conn.timeout = timeout
        try:
            if conn.sock is not None:
                conn.sock.settimeout(timeout)
            return conn, True
        except OSError:
            conn.close()
    if scheme == "https":
        return http.client.HTTPSConnection(host, port, context=tls.context(), timeout=timeout), False
    return http.client.HTTPConnection(host, port, timeout=timeout), False


def _return_conn(key: tuple, conn) -> None:
    with _KEEPALIVE_LOCK:
        idle = _KEEPALIVE_POOL.setdefault((*key, os.getpid()), [])
        if len(idle) < _KEEPALIVE_MAX:
            idle.append(conn)
            return
    conn.close()


class _PooledResponse:
    """An http.client response that gives its connection back for reuse once it was read to the
    end. read / readline / iteration / close / ``with`` behave like urllib's response, which is all
    _post, _sse_events and TurnHandle use. ``close`` from another thread (Stop) drops the connection."""

    def __init__(self, conn, response, key: tuple):
        self._conn, self._response, self._key = conn, response, key
        self.status = response.status
        self.headers = response.headers

    def __iter__(self):
        return iter(self._response)

    def read(self, *args):
        return self._response.read(*args)

    def readline(self, *args):
        return self._response.readline(*args)

    def close(self) -> None:
        conn, self._conn = self._conn, None
        if conn is None:
            return
        r = self._response
        # the whole body was read (readline leaves a fully read Content-Length body "open")
        done = r.isclosed() or (not r.chunked and r.length == 0)
        try:
            self._response.close()
        except Exception:  # noqa: BLE001 - closing is best-effort
            pass
        if done and not self._response.will_close:
            _return_conn(self._key, conn)
        else:
            conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def _open_urllib(url: str, headers: dict, body: bytes, proxy: str | None, timeout: float):
    """One request through urllib (a proxy, or an unusual URL): a fresh connection each time."""
    req = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Content-Type": "application/json", **headers},
    )
    # Only retry the provider response, before any returned tool is executed.
    # A transient disconnect must not discard a whole installation repair loop.
    for attempt in range(3):
        try:
            handlers = [
                urllib.request.ProxyHandler(
                    {"http": proxy, "https": proxy} if proxy else {}),
                urllib.request.HTTPSHandler(context=tls.context()),
            ]
            return urllib.request.build_opener(*handlers).open(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", "replace")[:800]
            if e.code not in {429, 502, 503, 504} or attempt == 2:
                raise ToolError(f"HTTP {e.code} from {url}: {err_body}") from None
        except urllib.error.URLError as e:
            if isinstance(e.reason, TimeoutError):
                raise ToolError(
                    f"no response from {url} within {timeout}s; the model was still generating "
                    "(not retried: a retry restarts the generation)") from None
            if isinstance(e.reason, ssl.SSLCertVerificationError) or attempt == 2:
                raise ToolError(f"cannot reach {url}: {e.reason}") from None
        except (http.client.RemoteDisconnected, http.client.IncompleteRead,
                ConnectionError) as e:
            if attempt == 2:
                raise ToolError(f"provider connection interrupted: {type(e).__name__}") from None
        time.sleep(2 ** attempt)
    raise ToolError(f"cannot reach {url}")  # unreachable; keeps the type checker honest


def _open(url: str, headers: dict, payload: dict, *, provider: str, timeout: float | None = None):
    """Open the provider request with the connection-level retries only.

    Without a proxy the connection is kept alive and reused by the next call of the turn (see
    _checkout_conn); through a proxy urllib opens a fresh one, as before. ``timeout`` overrides
    TIMEOUT (a model catalog entry's timeout_s)."""
    timeout = timeout or TIMEOUT
    body = json.dumps(payload).encode()
    from .settings import proxy_url_for
    proxy = proxy_url_for(provider)
    parts = urllib.parse.urlsplit(url)
    scheme = (parts.scheme or "").lower()
    if proxy or scheme not in {"http", "https"} or not parts.hostname:
        return _open_urllib(url, headers, body, proxy, timeout)
    host = parts.hostname
    port = parts.port or (443 if scheme == "https" else 80)
    target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    req_headers = {"Content-Type": "application/json", "Connection": "keep-alive", **headers}
    for attempt in range(3):
        fresh_retry = True
        error = ""
        while True:
            conn, reused = _checkout_conn(scheme, host, port, timeout)
            try:
                conn.request("POST", target, body=body, headers=req_headers)
                response = conn.getresponse()
                break
            except ssl.SSLCertVerificationError as e:
                conn.close()
                raise ToolError(f"cannot reach {url}: {e}") from None
            except (http.client.RemoteDisconnected, http.client.BadStatusLine,
                    ConnectionError) as e:
                conn.close()
                if reused and fresh_retry:
                    fresh_retry = False      # the server closed an idle connection: once more, new
                    continue
                response, error = None, f"provider connection interrupted: {type(e).__name__}"
                break
            except TimeoutError:
                conn.close()
                raise ToolError(
                    f"no response from {url} within {timeout}s; the model was still generating "
                    "(not retried: a retry restarts the generation)") from None
            except OSError as e:
                conn.close()
                response, error = None, f"cannot reach {url}: {e.strerror or e}"
                break
        if response is None:
            if attempt == 2:
                raise ToolError(error)
            time.sleep(2 ** attempt)
            continue
        if response.status >= 400:
            try:
                err_body = response.read().decode("utf-8", "replace")[:800]
            except (OSError, http.client.HTTPException):
                err_body = ""
            conn.close()
            if response.status not in {429, 502, 503, 504} or attempt == 2:
                raise ToolError(f"HTTP {response.status} from {url}: {err_body}")
            time.sleep(2 ** attempt)
            continue
        return _PooledResponse(conn, response, (scheme, host, port))
    raise ToolError(f"cannot reach {url}")  # unreachable; keeps the type checker honest


def _post(url: str, headers: dict, payload: dict, *, provider: str,
          wire: str | None = None, handle: TurnHandle | None = None,
          timeout: float | None = None, sink=None) -> dict:
    """POST to a provider and return the complete response document.

    With ``wire`` set the request streams and the chunks are reassembled into
    the same document shape the non-streaming API returns.  Streaming keeps
    the socket busy during a long generation (the read timeout then bounds
    silence between chunks, not the whole answer) and gives ``handle`` a
    response it can close to stop the turn.  ``sink(kind, text, has_tool_calls)``
    receives the answer text ("content"), reasoning ("thinking") and each tool
    call's name ("tool_preparing") as they arrive.  An OpenAI stream asks for
    ``usage`` in its last chunk (stream_options), which memory policies log.
    """
    timeout = timeout or TIMEOUT
    if wire is None:
        try:
            with _open(url, headers, payload, provider=provider, timeout=timeout) as r:
                return json.loads(r.read())
        except TimeoutError:
            raise ToolError(
                f"no response from {url} within {timeout}s; the model was still generating "
                "(not retried: a retry restarts the generation)") from None
    body = {**payload, "stream": True}
    if wire == "openai" and "stream_options" not in body:
        body["stream_options"] = {"include_usage": True}
    try:
        response = _open(url, headers, body, provider=provider, timeout=timeout)
    except ToolError as e:
        # A few OpenAI-compatible endpoints refuse stream_options: ask once more without it.
        if not (str(e).startswith("HTTP 400") and "stream_options" in str(e)
                and "stream_options" not in payload):
            raise
        body.pop("stream_options", None)
        response = _open(url, headers, body, provider=provider, timeout=timeout)
    if handle is not None:
        handle.attach(response)
    try:
        events = _sse_events(response, handle)
        return (_assemble_anthropic(events, sink) if wire == "anthropic"
                else _assemble_openai(events, sink))
    except AttributeError:
        # Stop closes HTTPResponse from another thread. urllib/http.client can
        # then dereference its cleared stream (for example None.peek) while
        # iterating. Only normalize this when Stop was actually requested.
        if handle is not None and handle.stopped.is_set():
            raise ToolError("stopped by the user") from None
        raise
    except (TimeoutError, http.client.IncompleteRead, ConnectionError,
            ValueError, OSError) as e:
        if handle is not None and handle.stopped.is_set():
            raise ToolError("stopped by the user") from None
        raise ToolError(f"provider stream interrupted: {type(e).__name__}: {e}") from None
    finally:
        if handle is not None:
            handle.detach()
        try:
            response.close()
        except Exception:  # noqa: BLE001
            pass


def _sse_events(response, handle: TurnHandle | None) -> Iterator[dict]:
    """Yield the JSON ``data:`` payloads of a server-sent-event stream."""
    started = time.time()
    for raw in response:
        if time.time() - started > STREAM_MAX_SECONDS:
            raise ToolError(
                f"provider response exceeded {STREAM_MAX_SECONDS}s without completing; "
                "the generation was stopped")
        line = raw.decode("utf-8", "replace").strip()
        if not line.startswith("data:"):
            continue          # comments / keep-alives are not progress
        if handle is not None:
            handle.last_chunk_at = time.time()
        data = line[5:].strip()
        if not data or data == "[DONE]":
            continue
        try:
            obj = json.loads(data)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            if obj.get("error"):
                err = obj["error"]
                raise ToolError(f"provider error: {err.get('message', err) if isinstance(err, dict) else err}")
            yield obj


def _assemble_openai(events: Iterator[dict], sink=None) -> dict:
    """Rebuild ``{"choices":[{"message": …}], "usage": …}`` from OpenAI-style deltas, handing
    each piece to ``sink`` as it arrives (see _post)."""
    text: list[str] = []
    calls: dict[int, dict] = {}
    announced: set[int] = set()
    usage: dict = {}
    finish = None
    for obj in events:
        if isinstance(obj.get("usage"), dict) and obj["usage"]:
            usage = obj["usage"]                       # the stream_options include_usage chunk
        choice = (obj.get("choices") or [{}])[0]
        delta = choice.get("delta") or {}
        if sink is not None:
            for key in ("reasoning_content", "reasoning"):
                if isinstance(delta.get(key), str) and delta[key]:
                    sink("thinking", delta[key], bool(calls))
                    break
        for tc in delta.get("tool_calls") or []:
            index = int(tc.get("index") or 0)
            slot = calls.setdefault(index, {
                "id": "", "type": "function", "function": {"name": "", "arguments": ""}})
            if tc.get("id"):
                slot["id"] = tc["id"]
            fn = tc.get("function") or {}
            if fn.get("name"):
                slot["function"]["name"] += fn["name"]
                if sink is not None and index not in announced:
                    announced.add(index)
                    sink("tool_preparing", slot["function"]["name"], True)
            if fn.get("arguments"):
                slot["function"]["arguments"] += fn["arguments"]
        if delta.get("content"):
            text.append(str(delta["content"]))
            if sink is not None:
                sink("content", str(delta["content"]), bool(calls))
        finish = choice.get("finish_reason") or finish
    # reasoning_content (DeepSeek) is deliberately dropped: the vendor rejects
    # it when echoed back in the next request.
    message: dict = {"role": "assistant", "content": "".join(text)}
    if calls:
        message["tool_calls"] = [calls[i] for i in sorted(calls)]
    return {"choices": [{"message": message, "finish_reason": finish}], "usage": usage}


def _assemble_anthropic(events: Iterator[dict], sink=None) -> dict:
    """Rebuild ``{"content": [...]}`` from Anthropic content-block events (``sink``: see _post)."""
    blocks: dict[int, dict] = {}
    partial: dict[int, list[str]] = {}
    stop_reason = None
    usage: dict = {}
    tools_seen = False
    for obj in events:
        kind = obj.get("type")
        if kind == "message_start":
            usage.update((obj.get("message") or {}).get("usage") or {})
        if kind == "content_block_start":
            index = int(obj.get("index") or 0)
            block = dict(obj.get("content_block") or {})
            if block.get("type") == "text":
                block["text"] = block.get("text") or ""
            if block.get("type") == "tool_use":
                tools_seen = True
                if sink is not None:
                    sink("tool_preparing", str(block.get("name") or ""), True)
            blocks[index] = block
            partial[index] = []
        elif kind == "content_block_delta":
            index = int(obj.get("index") or 0)
            delta = obj.get("delta") or {}
            block = blocks.setdefault(index, {"type": "text", "text": ""})
            if delta.get("type") == "text_delta":
                block["text"] = block.get("text", "") + str(delta.get("text") or "")
                if sink is not None and delta.get("text"):
                    sink("content", str(delta.get("text")), tools_seen)
            elif delta.get("type") == "thinking_delta" and sink is not None and delta.get("thinking"):
                sink("thinking", str(delta.get("thinking")), tools_seen)
            elif delta.get("type") == "input_json_delta":
                partial.setdefault(index, []).append(str(delta.get("partial_json") or ""))
        elif kind == "message_delta":
            stop_reason = (obj.get("delta") or {}).get("stop_reason") or stop_reason
            usage.update(obj.get("usage") or {})
        elif kind == "error":
            err = obj.get("error") or {}
            raise ToolError(f"provider error: {err.get('message', err)}")
    for index, block in blocks.items():
        if block.get("type") == "tool_use":
            raw = "".join(partial.get(index) or [])
            try:
                block["input"] = json.loads(raw) if raw.strip() else {}
            except json.JSONDecodeError:
                block["input"] = {"_vendor_argument_error": "invalid JSON arguments",
                                  "_raw_arguments": raw[:2000]}
    return {"content": [blocks[i] for i in sorted(blocks)], "stop_reason": stop_reason, "usage": usage}


def _cacheable_system(system: str) -> list[dict]:
    """The instruction block as one cacheable prefix.

    Tools and system render ahead of messages, so a single breakpoint here
    covers both. It matters more than one call per turn suggests: the agent
    loop below runs up to ``max_steps`` times for a single user message, and
    without this the same ~20KB KI catalogue was re-sent, and re-billed at full
    price, on every one of them.
    """
    return [{"type": "text", "text": system,
             "cache_control": {"type": "ephemeral"}}]


def _cached_messages(messages: list[dict]) -> list[dict]:
    """Messages with a rolling cache breakpoint on the newest turn.

    Each loop step resends the entire conversation. Marking the tail lets the
    next step read everything up to here from cache rather than paying for it
    again. Copied rather than mutated — ``messages`` is reused across steps and
    a breakpoint left behind on an old turn would pin the cache to stale text.
    """
    if not messages:
        return messages
    content = messages[-1].get("content")
    if isinstance(content, str):
        blocks: list = [{"type": "text", "text": content}]
    elif isinstance(content, list) and content:
        blocks = [dict(b) if isinstance(b, dict) else b for b in content]
    else:
        return messages
    if not isinstance(blocks[-1], dict):
        return messages
    blocks[-1]["cache_control"] = {"type": "ephemeral"}
    return [*messages[:-1], {**messages[-1], "content": blocks}]


def _wire_extras(timeout, sink) -> dict:
    """Only the options that are set, so a replaced _post (a test double, an older hook) that does
    not take them keeps working."""
    return {k: v for k, v in (("timeout", timeout), ("sink", sink)) if v is not None}


def _anthropic_turn(prov, model, system, messages, tools, key, handle=None, *,
                    post=None, timeout=None, sink=None):
    data = (post or _post)(prov.base_url,
                 {"x-api-key": key, "anthropic-version": "2023-06-01"},
                 {"model": model, "max_tokens": MAX_OUTPUT_TOKENS,
                  "system": _cacheable_system(system),
                  "messages": _cached_messages(messages), "tools": tools},
                 provider=f"api:{getattr(prov, 'name', 'anthropic')}",
                 wire="anthropic", handle=handle, **_wire_extras(timeout, sink))
    if handle is not None:
        handle.response_metadata = {"finish_reason": data.get("stop_reason")}
    text = "".join(b.get("text", "") for b in data.get("content", [])
                   if b.get("type") == "text")
    calls = [(b["id"], b["name"], b.get("input") or {})
             for b in data.get("content", []) if b.get("type") == "tool_use"]
    return text, calls, data.get("content", [])


def _openai_turn(prov, model, system, messages, tools, key, handle=None, *,
                 post=None, timeout=None, sink=None):
    oai_tools = [{"type": "function",
                  "function": {"name": t["name"], "description": t["description"],
                               "parameters": t["input_schema"]}} for t in tools]
    msgs = [{"role": "system", "content": system}, *messages]
    data = (post or _post)(prov.base_url, {"Authorization": f"Bearer {key}"},
                 {"model": model, "messages": msgs, "tools": oai_tools,
                  "max_tokens": MAX_OUTPUT_TOKENS},
                 provider=f"api:{getattr(prov, 'name', 'openai')}",
                 wire="openai", handle=handle, **_wire_extras(timeout, sink))
    if handle is not None:
        handle.response_metadata = {"finish_reason": (data.get("choices") or [{}])[0].get("finish_reason")}
    choice = (data.get("choices") or [{}])[0].get("message", {})
    text = choice.get("content") or ""
    calls = []
    for c in (choice.get("tool_calls") or []):
        # Preserve a valid call id/name even when the vendor truncates only
        # the JSON arguments.  Feeding a normal tool error back under that id
        # lets the model retry on the next step instead of dropping the whole
        # turn.  Missing structural fields still fail closed below.
        try:
            call_id = c["id"]
            function = c["function"]
            name = function["name"]
            raw_args = function.get("arguments") or "{}"
        except (KeyError, TypeError) as e:
            raise ToolError(f"vendor returned a malformed tool call: {e}") from None
        try:
            args = json.loads(raw_args)
            if not isinstance(args, dict):
                args = {}
        except json.JSONDecodeError as e:
            cut = (choice.get("finish_reason") == "length" or
                   (data.get("choices") or [{}])[0].get("finish_reason") == "length")
            args = {
                "_vendor_argument_error": (
                    f"the provider cut this tool call off at its output limit "
                    f"({len(str(raw_args))} characters received); send less in one call"
                    if cut else f"invalid JSON arguments: {e}"),
                "_raw_arguments": str(raw_args)[:2000],
            }
        calls.append((call_id, name, args))
    return text, calls, choice


_TEXT_TOOL_REQUEST = re.compile(
    r"\[\[GEOF_TOOL:[A-Za-z0-9_.-]+\]\]|"
    r"<invoke\s+name=[\"'][A-Za-z0-9_.-]+[\"'][^>]*>[\s\S]*?<parameter\b",
    re.I,
)


def _looks_like_text_tool_request(text: str) -> bool:
    """Detect providers printing tool syntax instead of making a tool call.

    Some OpenAI-compatible endpoints occasionally return an XML-like tool
    request in ``content`` with an empty structured ``tool_calls`` array. It
    must not be shown as if work happened: no tool was actually run.
    """
    return bool(_TEXT_TOOL_REQUEST.search(str(text or "")))


# States in which a turn must end with a handoff (a question card, an intake report or a
# plan), never with prose alone (FLOW-TARGET-2026-09-17 step 1).
_HANDOFF_STATES = {"RESOLVING_KIS", "PLANNING", "REPLAN_REQUIRED"}
_NUDGE = {
    "RESOLVING_KIS": (
        "Your turn ended without a handoff, so GeoForge cannot move on: a question written in "
        "prose shows the user no card and the project waits forever. Either call "
        "request_user_action now with that ONE question and its options, or call "
        "report_project_progress with selected_kis and an intake object with "
        "ready_for_planning=true and an empty missing list."),
    "PLANNING": (
        "Your turn ended without a planning handoff. If a decision is unresolved, call "
        "request_user_action with ONE question, its KI-supported default if known, and "
        "alternatives; then wait. Keep earlier answers. Only after all required decisions "
        "are settled, call write_plan with both final files for user review. Do not rush "
        "past unanswered questions or start downloading during planning."),
}
_NUDGE["REPLAN_REQUIRED"] = _NUDGE["PLANNING"]
_TRANSPORT_FAILURE = ("provider stream interrupted", "no response from", "cannot reach")


def _handoff_made(name: str, args: dict, out: str) -> bool:
    """Did this tool call end the agent's obligation for a handoff state?"""
    if out.startswith(("ERROR:", "DENIED", "PLAN NOT WRITTEN")):
        return False
    if name == "write_plan":
        return out.startswith("Plan files written")
    if name == "request_user_action":
        return True
    if name == "report_project_progress":
        intake = args.get("intake")
        # "Not ready, one question missing" is a handoff only when that question
        # was asked through request_user_action; a question in prose leaves the
        # project waiting with no card, which is the seam this rule closes.
        return (bool(args.get("selected_kis")) and isinstance(intake, dict)
                and intake.get("ready_for_planning") is True and not intake.get("missing"))
    return False


class _LiveText:
    """Which streamed answer text may be shown while the provider is still writing.

    A reply that also calls tools is scratch narration the chat does not show ("Let me look at
    ..."), and it is only known to be one when the first tool call arrives. So nothing is shown
    until the text is longer than such narration usually is (HOLD characters), nothing once a tool
    call or printed tool markup appears, and a possible start of markup at the end is held back."""

    HOLD = 300
    MARKS = ("[[geof_tool:", "<invoke", "```hc_")

    def __init__(self, emit: Callable[[str], None]):
        self.emit = emit
        self.buf = ""
        self.flushed = 0
        self.closed = False

    def __call__(self, kind: str, piece: str, has_tool_calls: bool) -> None:
        if kind == "tool_preparing" or has_tool_calls:
            self.closed = True
        if self.closed or kind != "content" or not piece:
            return
        self.buf += piece
        if not self.flushed and len(self.buf) < self.HOLD:
            return
        if any(mark in self.buf.lower() for mark in self.MARKS):
            self.closed = True
            return
        pending = self.buf[self.flushed:]
        safe = len(pending)
        tail = pending[-12:]
        for ch in ("`", "[", "<"):
            i = tail.find(ch)
            if i != -1:
                safe = min(safe, len(pending) - len(tail) + i)
        if safe > 0:
            self.flushed += safe
            self.emit(pending[:safe])


#: read-only tools whose calls in one provider reply may run at the same time (all are KI
#: inspection tools: no KI drift check, no writes, no receipts)
_PARALLEL_READ_TOOLS = frozenset({
    "read_ki_file", "list_ki_files", "search_diagnostics", "list_skills", "read_skill",
    "list_project_files", "read_project_file", "list_work_files", "read_work_file", "search_files",
})

#: kiss_cli.api.run takes ``turn_hooks`` (per-turn replacements for _openai_turn / _post /
#: execute_tool and a timeout), so a memory session never has to patch this module's globals.
TURN_HOOKS = True


def run(prov: ApiProvider, ki, cfg, system: str, task: str, **kw) -> Iterator[str]:
    """Drive one task to completion (see ``_run``). A tool result longer than
    ``filetools.SPILL_OVER`` characters is saved to a private folder for this turn (read back as
    ``_tool_output/<name>`` with the turn's read tool) and the model sees its start and end."""
    offered = {s["name"] for s in tool_schemas(
        ki, setup_mode=kw.get("setup_mode", False), project_mode=kw.get("project_mode", False),
        flow=kw.get("flow"))}
    page = "start_line, line_count"
    if kw.get("project_mode") and "read_project_file" in offered:
        spill = _ft.Spill("read_project_file", "project", search="search_files" in offered, page_args=page)
    elif kw.get("setup_mode") and "read_work_file" in offered:
        spill = _ft.Spill("read_work_file", "work", search="search_files" in offered, page_args=page)
    else:
        spill = _ft.Spill(None)               # no read tool to page it: results stay as they are
    try:
        yield from _run(prov, ki, cfg, system, task, spill=spill, **kw)
    finally:
        spill.close()


def _run(prov: ApiProvider, ki, cfg, system: str, task: str,
         *, model: str | None = None, max_steps: int | None = None,
         history: list[dict] | None = None,
         approve: Callable[[str, dict], bool] | None = None,
         setup_mode: bool = False,
         setup_context: dict | None = None,
         project_mode: bool = False,
         presentation: str = "chat",
         flow=None, handle: TurnHandle | None = None,
         spill: "_ft.Spill | None" = None,
         turn_hooks: dict | None = None) -> Iterator[str]:
    """Drive one task to completion, yielding text as it is produced.

    ``approve`` is the seam the CLI driver cannot offer: it is called before
    each tool runs and may refuse. Returning False denies that one call and
    tells the model why, rather than aborting the turn.
    """
    if flow is not None:
        flow.provider_succeeded = False
        flow.continuation_blocked = False
        flow.continuation_blocked_reason = None
    from . import provider_diagnostics
    handle = handle or TurnHandle()
    handle.provider_failure = None
    diagnostic_project = getattr(flow, 'project', None) if project_mode else None
    diagnostic_turn_id = (setup_context or {}).get('_turn_id')
    def diagnostic(event, **metadata):
        provider_diagnostics.record(diagnostic_project, event, provider=f'api:{prov.name}',
            state=getattr(getattr(flow, 'state', None), 'value', None),
            approval_id=getattr(flow, 'approval_id', None),
            turn_id=diagnostic_turn_id, **metadata)
    key = prov.key()
    if not key:
        diagnostic('turn_end', reason='missing_provider_key')
        yield f"[{prov.label}: set {prov.env_key} — get one at {prov.signup}]"
        handle.provider_failure = f"{prov.label} has no API key. Add it in Settings, then try again."
        return

    want = model or prov.default_model
    if prov.models and want not in prov.models and want not in prov.models.values():
        diagnostic('turn_end', reason='unsupported_provider_model')
        yield (f"[{prov.label} does not offer {want!r}; choose from "
               f"{list(prov.models)}]")
        return
    model_id = prov.models.get(want, want)
    tool_context = dict(setup_context or {})
    if setup_mode and flow is not None:
        tool_context["installation_only"] = True
    tool_context.setdefault("provider_id", f"api:{prov.name}")
    tool_context["_handle"] = handle
    if spill is not None:
        tool_context["_spill"] = spill
    hooks = turn_hooks or {}
    openai_turn = hooks.get("openai_turn") or _openai_turn
    anthropic_turn = hooks.get("anthropic_turn") or _anthropic_turn
    execute = hooks.get("execute_tool") or execute_tool
    wire_kw = {k: hooks[k] for k in ("post", "timeout") if hooks.get(k)}
    if "_turn_id" not in tool_context:
        from . import execution
        project = tool_context.get("project_root") or getattr(cfg, "root", None)
        if project is not None:
            tool_context["_turn_id"] = execution.current_turn_id(Path(project))
    diagnostic_turn_id = tool_context.get('_turn_id')
    diagnostic('turn_start', phase='setup' if setup_mode else 'project')
    tools = tool_schemas(
        ki, setup_mode=setup_mode, project_mode=project_mode, flow=flow,
        installation_only=bool(tool_context.get("installation_only")),
    )
    # Prior turns travel as REAL messages, not flattened into one user blob
    # with USER:/YOU: markers — the vendor's own multi-turn handling is the
    # thing that makes context work, and counterfeit markers cannot exist in a
    # role field.
    messages: list[dict] = []
    for m in history or []:
        role = "assistant" if m.get("role") == "assistant" else "user"
        body = str(m.get("text", ""))[:8000]
        if body:
            messages.append({"role": role, "content": body})
    messages.append({"role": "user", "content": task})
    text_tool_retries = 0
    transport_retries = 0
    nudged = False
    handoff = False
    step = 0

    # A scientific setup or model run is complete when the provider returns a
    # final response, asks the user for an external action, or reports a real
    # error.  Its length is not knowable in advance: compiling one model may
    # take five calls and another may legitimately take fifty.  A fixed turn
    # budget previously stopped DeepSeek halfway through a healthy Alpine3D
    # build.  ``None`` is therefore the normal contract.  ``max_steps`` remains
    # available only for small, explicitly bounded probes and unit tests.
    while max_steps is None or step < max_steps:
        if flow is not None and step:
            # A request_replan in the previous step changes what is allowed now.
            tools = tool_schemas(
                ki, setup_mode=setup_mode, project_mode=project_mode, flow=flow,
                installation_only=bool(tool_context.get("installation_only")))
        step += 1
        if handle is not None and handle.stopped.is_set():
            diagnostic('turn_end', reason='user_stopped', step=step)
            yield f"\n[{prov.label} stopped by the user]"
            return
        streamed = ""
        try:
            handle.response_metadata = {}
            turn_fn = anthropic_turn if prov.wire == "anthropic" else openai_turn
            # The provider call runs in a worker thread so the answer reaches the chat while it is
            # being written (see _LiveText); Stop still closes the response through ``handle``.
            chunks: queue.Queue = queue.Queue()
            box: dict = {}
            live = _LiveText(chunks.put)

            def _provider_call(turn_fn=turn_fn, live=live, chunks=chunks, box=box):
                try:
                    box["turn"] = turn_fn(prov, model_id, system, messages, tools, key,
                                          handle=handle, sink=live, **wire_kw)
                except BaseException as exc:  # noqa: BLE001 - re-raised in this generator
                    box["error"] = exc
                finally:
                    chunks.put(None)

            worker = threading.Thread(target=contextvars.copy_context().run, args=(_provider_call,),
                                      name="geoforge-provider-call", daemon=True)
            worker.start()
            shown: list[str] = []
            try:
                while True:
                    piece = chunks.get()
                    if piece is None:
                        break
                    shown.append(piece)
                    yield piece
            except GeneratorExit:
                handle.stop()                       # nobody reads the turn any more
                raise
            worker.join()
            streamed = "".join(shown)
            if "error" in box:
                raise box["error"]
            text, calls, raw = box["turn"]
        except ToolError as e:
            diagnostic('provider_error', error=str(e), step=step)
            if handle is not None and handle.stopped.is_set():
                yield f"\n[{prov.label} stopped by the user]"
                return
            if str(e).startswith(_TRANSPORT_FAILURE) and not transport_retries:
                # One retry: the failed call appended nothing, so the same request is
                # simply sent again. A second failure is reported as before.
                transport_retries += 1
                yield f"\n[{prov.label}: connection dropped; retrying once]\n"
                continue
            yield f"\n[{prov.label} failed: {e}]"
            handle.provider_failure = provider_failure(prov.label, str(e))
            return

        finish_reason = handle.response_metadata.get('finish_reason')
        diagnostic('provider_response', finish_reason=finish_reason, call_count=len(calls),
                   text_chars=len(text), step=step)
        def _unshown(t: str) -> str:
            """The part of ``t`` the live stream has not shown yet."""
            return t[len(streamed):] if streamed and t.startswith(streamed) else t
        if streamed and calls and presentation != "log":
            yield "\n\n"                           # narration was shown live: keep the next step apart
        if not calls and finish_reason in {'length', 'max_tokens'}:
            diagnostic('turn_end', reason='output_limit', step=step)
            if _unshown(text):
                yield _unshown(text)
            yield f"\n[{prov.label}: response reached its output limit; completion is not confirmed.]\n"
            return

        if not calls and _looks_like_text_tool_request(text):
            # Do not leak provider-specific pseudo XML into chat, and do not
            # pretend it ran. Give the model one clean chance to use the typed
            # tools that were already sent with the request.
            if text_tool_retries:
                diagnostic('turn_end', reason='unstructured_tool_request', step=step)
                yield (f"\n[{prov.label} returned a tool request as plain text. "
                       "Nothing in that request was run. Retry this message or "
                       "switch the AI connection.]\n")
                return
            text_tool_retries += 1
            if prov.wire == "anthropic":
                messages.append({"role": "assistant", "content": raw})
            else:
                messages.append(raw)
            messages.append({
                "role": "user",
                "content": ("Your previous response printed internal tool-call "
                            "markup as ordinary text, so no action ran. Use the "
                            "provided structured function tools now. Do not print "
                            "XML, <invoke>, or GEOF_TOOL markers."),
            })
            continue

        # A response which also invokes tools is normally scratch narration
        # ("Let me inspect...", "Now I will..."). Keep it in the provider's
        # internal history, but reserve the visible answer for the final
        # no-tool response. Forensic setup pages can still request log mode.
        if _unshown(text) and (not calls or presentation == "log"):
            yield _unshown(text)
        if not calls:
            state_name = getattr(getattr(flow, "state", None), "value", "")
            if (flow is not None and not getattr(flow, "readonly", False)
                    and state_name in _HANDOFF_STATES and not handoff and not nudged):
                # Prose is not a handoff. One nudge, then the turn ends and flowrun.after
                # reports the missing submission as today.
                nudged = True
                if prov.wire == "anthropic":
                    messages.append({"role": "assistant", "content": raw})
                else:
                    messages.append(raw)
                messages.append({"role": "user", "content": _NUDGE[state_name]})
                yield f"\n\n[GeoForge: the turn ended without a plan or a question; asking {prov.label} to finish it]\n\n"
                continue
            if flow is not None:
                flow.provider_succeeded = True
            diagnostic('turn_end', reason='provider_final', step=step,
                       blocked=bool(getattr(flow, 'continuation_blocked', False)))
            return

        results = []

        def _call(name, args):
            try:
                out = execute(name, args, ki, cfg, setup_mode=setup_mode,
                              setup_context=tool_context,
                              project_mode=project_mode, flow=flow)
                return out, getattr(out, "read_metadata", {})
            except ToolError as e:
                return f"ERROR: {e}", getattr(e, "read_metadata", {})

        def _marker(name, args):
            if presentation == "log":
                return f"\n`> {name}({', '.join(f'{k}={v!r}' for k, v in args.items())[:80]})`\n"
            return activity_marker(name)

        # Several read-only calls in one reply run at the same time (at most 4), in call order.
        prefetched: dict[int, tuple] = {}
        if (len(calls) > 1 and approve is None
                and all(name in _PARALLEL_READ_TOOLS and isinstance(args, dict)
                        and "_vendor_argument_error" not in args for _, name, args in calls)):
            if handle is not None and handle.stopped.is_set():
                yield f"\n[{prov.label} stopped by the user before {calls[0][1]}]"
                return
            for _, name, args in calls:
                yield _marker(name, args)
            with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(calls)),
                                                       thread_name_prefix="geoforge-read") as pool:
                futures = [pool.submit(contextvars.copy_context().run, _call, name, args)
                           for _, name, args in calls]
                prefetched = {i: f.result() for i, f in enumerate(futures)}
        for index, (call_id, name, args) in enumerate(calls):
            if index in prefetched:
                out, read_metadata = prefetched[index]
            else:
                read_metadata = {}
                if handle is not None and handle.stopped.is_set():
                    yield f"\n[{prov.label} stopped by the user before {name}]"
                    return
                yield _marker(name, args)
                if approve is not None and not approve(name, args):
                    out = "DENIED by the user. Do not retry; explain what you needed it for."
                else:
                    out, read_metadata = _call(name, args)
            handoff = handoff or _handoff_made(name, args, str(out))
            from . import execution_continuation
            blocker = execution_continuation.tool_result_blocker(name, str(out))
            if flow is not None and blocker:
                flow.continuation_blocked = True
                flow.continuation_blocked_reason = blocker
            diagnostic('tool_result', tool=name, reason=blocker or 'nonblocking',
                       blocked=bool(blocker), malformed_arguments='_vendor_argument_error' in args,
                       error=str(out) if str(out).startswith(('ERROR:', 'DENIED', 'FAIL', 'PLAN NOT WRITTEN')) else None,
                       step=step, **read_metadata)
            results.append((call_id, spill.shorten(name, out) if spill is not None else out))
            if (setup_mode and flow is None
                    and not str(out).startswith(("ERROR:", "DENIED", "FAIL"))
                    and (name == "request_user_action"
                         or (name == "write_work_file"
                             and (Path(cfg.root) / args["path"]).resolve()
                             == (Path(cfg.root) / "setup-request.json").resolve()))
                    and _has_waiting_setup_request(Path(cfg.root))):
                # A persisted setup action ends this turn, including later calls
                # in the same provider batch. Native CLI request files remain a
                # supported route; prose/progress alone cannot stop the job.
                yield f"\n[GeoForge: {prov.label} asked you a question; waiting for your answer]\n"
                diagnostic('turn_end', reason='waiting_for_user', step=step)
                return
            if name == "request_ki_repair" and setup_mode:
                try:
                    repair_queued = json.loads(out).get("queued") is True
                except (ValueError, TypeError, AttributeError):
                    repair_queued = False
                if repair_queued:
                    yield "\n[GeoForge: KI repair queued; handing this setup to the host KDT workflow]\n"
                    diagnostic('turn_end', reason='setup_ki_repair', step=step)
                    return
            if (name == "request_user_action" and flow is not None
                    and getattr(getattr(flow, "state", None), "value", "") in _HANDOFF_STATES
                    and not str(out).startswith(("ERROR:", "DENIED"))):
                # A question to the user ends the turn: the answer arrives as the next
                # message. Writing a plan on top of an unanswered question is not allowed.
                yield f"\n[GeoForge: {prov.label} asked you a question; waiting for your answer]\n"
                flow.provider_succeeded = True
                diagnostic('turn_end', reason='waiting_for_user', step=step)
                return

        if prov.wire == "anthropic":
            messages.append({"role": "assistant", "content": raw})
            messages.append({"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": cid, "content": out}
                for cid, out in results]})
        else:
            messages.append(raw)
            for cid, out in results:
                messages.append({"role": "tool", "tool_call_id": cid, "content": out})

    if max_steps is not None:
        diagnostic('turn_end', reason='step_limit', step=step)
        yield f"\n[stopped after {max_steps} steps without finishing]"
