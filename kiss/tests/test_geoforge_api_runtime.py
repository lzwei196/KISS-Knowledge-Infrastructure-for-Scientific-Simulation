"""Cross-platform tests for kiss/geoforge_api_runtime against Desktop's kiss_cli.api."""
from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

KISS_ROOT = Path(__file__).resolve().parents[1]
if str(KISS_ROOT) not in sys.path:
    sys.path.insert(0, str(KISS_ROOT))

from kiss_cli import api  # noqa: E402
from kiss_cli import filetools as ft  # noqa: E402
from kiss_cli.catalog import KI  # noqa: E402
from geoforge_api_runtime import (  # noqa: E402
    DesktopAgentSession,
    list_desktop_models,
    resolve_desktop_provider,
)


class LocalOpenAIServer:
    def __init__(self, replies: list[dict]):
        self.replies = list(replies)
        self.requests: list[dict] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length))
                outer.requests.append(body)
                reply = outer.replies.pop(0) if outer.replies else {
                    "choices": [{"message": {"role": "assistant", "content": "{}"}, "finish_reason": "stop"}]
                }
                if body.get("stream"):
                    msg = reply["choices"][0]["message"]
                    fin = reply["choices"][0].get("finish_reason", "stop")
                    delta: dict = {}
                    if msg.get("content"):
                        delta["content"] = msg["content"]
                    if msg.get("reasoning_content"):
                        delta["reasoning_content"] = msg["reasoning_content"]
                    if msg.get("tool_calls"):
                        delta["tool_calls"] = [
                            {"index": idx, **tc} for idx, tc in enumerate(msg["tool_calls"])
                        ]
                    sse_lines = [
                        f"data: {json.dumps({'choices': [{'index': 0, 'delta': delta, 'finish_reason': fin}]})}\n\n",
                    ]
                    if reply.get("usage"):
                        sse_lines.append(f"data: {json.dumps({'choices': [], 'usage': reply['usage']})}\n\n")
                    sse_lines.append("data: [DONE]\n\n")
                    raw = "".join(sse_lines).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return
                raw = json.dumps(reply).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1/chat/completions"

    def close(self):
        self.server.shutdown()


def test_desktop_model_catalog_is_portable():
    entries = list_desktop_models()
    by_name = {e["name"]: e for e in entries}
    assert {"deepseek-chat", "deepseek-reasoner", "qwen3.8-27b", "qwen3.8-flash", "kimi-k3.1-pro", "glm-5.3"} <= set(by_name)
    assert by_name["qwen3.8-27b"]["thinking_levels"] == ["off", "low", "medium", "high"]
    assert by_name["qwen3.8-27b"]["scout_model"] == "qwen3.8-flash"
    _p, _m, extra_low, _h, _t = resolve_desktop_provider(api, "qwen3.8-27b", user_key="sk-test-0123456789abcdef", thinking_level="low")
    assert extra_low == {"enable_thinking": True, "thinking_budget": 2048}


def test_spill_shortens_and_resolves_within_turn(tmp_path):
    sp = ft.Spill("read_project_file", "project", search=True, tmp=tmp_path)
    try:
        big = "\n".join(f"row {i:05d}: diagnostic value" for i in range(2000))
        shortened = sp.shorten("run_ki_tool", big)
        assert "_tool_output/" in shortened
        rel = shortened.split("saved as ", 1)[1].split(". ", 1)[0]
        saved_file = sp.resolve(rel)
        assert saved_file is not None and saved_file.is_file()
        window = ft.read_window(saved_file, rel, 1000, 5, ft.SPILL_READ_BYTES)
        assert "row 00999" in window
    finally:
        sp.close()


def test_statemem_and_kimem_run_against_desktop_kiss_cli_api(tmp_path):
    ki_dir = tmp_path / "ki"
    ki_dir.mkdir()
    (ki_dir / "SKILL.md").write_text("# VIC\nUse 0.25 degree grid.\n", encoding="utf-8")
    proj = tmp_path / "project"
    proj.mkdir()
    sdir = tmp_path / "sessions"

    orig_hooks = (api._openai_turn, api._post, api.execute_tool, api.TIMEOUT)

    replies = [
        {"choices": [{"message": {
            "role": "assistant", "content": "", "reasoning_content": "reading SKILL",
            "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "read_ki_file", "arguments": '{"path": "SKILL.md"}'}}]
        }, "finish_reason": "tool_calls"}], "usage": {"prompt_tokens": 50, "completion_tokens": 12}},
        {"choices": [{"message": {"role": "assistant", "content": "Configured 0.25 deg."}, "finish_reason": "stop"}],
         "usage": {"prompt_tokens": 80, "completion_tokens": 8}},
        {"choices": [{"message": {"role": "assistant", "content": json.dumps({
            "supersede": [],
            "add": [{"content": "Grid resolution fixed at 0.25 deg.", "priority": "hard", "type": "decision", "scope": "run"}]
        })}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 90, "completion_tokens": 25}},
        {"choices": [{"message": {"role": "assistant", "content": "Resumed at 0.25 deg."}, "finish_reason": "stop"}],
         "usage": {"prompt_tokens": 110, "completion_tokens": 8}},
        {"choices": [{"message": {"role": "assistant", "content": '{"supersede": [], "add": []}'}, "finish_reason": "stop"}],
         "usage": {"prompt_tokens": 120, "completion_tokens": 6}},
    ]
    srv = LocalOpenAIServer(replies)
    try:
        models_json = tmp_path / "models.json"
        models_json.write_text(json.dumps({"models": {
            "qwen3.8-27b": {
                "label": "Qwen 27B",
                "base_url": srv.url,
                "model": "qwen3.8-27b",
                "env_key": "DASHSCOPE_API_KEY",
                "extra_body": {"enable_thinking": True},
                "helper_extra_body": {"enable_thinking": False},
                "timeout_s": 600,
            }
        }}), encoding="utf-8")
        prov, model_id, extra, helper_extra, timeout_s = resolve_desktop_provider(
            api, "qwen3.8-27b", user_key="sk-test-desktop-key", models_file=models_json
        )
        cfg = SimpleNamespace(root=proj, roles={})
        ki = KI("VIC", ki_dir)

        with DesktopAgentSession(api, sdir, policy="statemem", extra_body=extra, helper_extra_body=helper_extra, timeout_s=timeout_s) as s1:
            chunks1 = [c for c in s1.run(prov, ki, cfg, "System prompt", "Plan VIC", model=model_id, project_mode=True)
                       if not c.startswith("\n[[GEOF_TOOL:")]
            sid = s1.session_id
        assert "".join(chunks1) == "Configured 0.25 deg."
        assert (api._openai_turn, api._post, api.execute_tool, api.TIMEOUT) == orig_hooks
        assert srv.requests[0]["enable_thinking"] is True
        assert srv.requests[2]["enable_thinking"] is False

        with DesktopAgentSession(api, sdir, session_id=sid, policy="statemem", extra_body=extra, helper_extra_body=helper_extra, timeout_s=timeout_s) as s2:
            chunks2 = [c for c in s2.run(prov, ki, cfg, "System prompt", "Continue", model=model_id, project_mode=True)
                       if not c.startswith("\n[[GEOF_TOOL:")]
        assert "".join(chunks2) == "Resumed at 0.25 deg."
        assert "BINDING — THIS CONVERSATION" in srv.requests[3]["messages"][0]["content"]
        assert "0.25 deg" in srv.requests[3]["messages"][0]["content"]

        with DesktopAgentSession(api, sdir, policy="kimem_v_three") as sk:
            assert sk.policy.name == "kimem_v_three"
    finally:
        srv.close()
