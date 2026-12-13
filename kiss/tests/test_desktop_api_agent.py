"""Desktop port of the web API-agent upgrade (handoff 2026-12-06): live answer streaming, stream
usage, keep-alive connections, parallel read-only tool batches, long-output spill, the web file
tools, and per-turn memory hooks that never patch kiss_cli.api. Local fixture servers only."""
from __future__ import annotations

import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

KISS_ROOT = Path(__file__).resolve().parents[1]
if str(KISS_ROOT) not in sys.path:
    sys.path.insert(0, str(KISS_ROOT))

from kiss_cli import api  # noqa: E402
from kiss_cli import filetools as ft  # noqa: E402
from kiss_cli.catalog import KI  # noqa: E402
from geoforge_api_runtime import DesktopAgentSession, DesktopApiProvider  # noqa: E402


# --------------------------------------------------------------------------- fixtures

def content(text):
    return {"choices": [{"index": 0, "delta": {"content": text}, "finish_reason": None}]}


def finish(reason="stop"):
    return {"choices": [{"index": 0, "delta": {}, "finish_reason": reason}]}


def call(index, call_id, name, args):
    return {"choices": [{"index": 0, "delta": {"tool_calls": [{
        "index": index, "id": call_id, "type": "function",
        "function": {"name": name, "arguments": json.dumps(args)}}]}, "finish_reason": None}]}


def usage(prompt, completion):
    return {"choices": [], "usage": {"prompt_tokens": prompt, "completion_tokens": completion}}


class Server:
    """OpenAI-compatible fixture. A reply is a list of SSE data objects (sent one by one, ``gap``
    seconds apart), a callable(request body) returning such a list, or (status, text) for an error."""

    def __init__(self, replies, *, keep_alive=False, gap=0.0):
        self.replies = list(replies)
        self.requests: list[dict] = []
        self.connections = 0
        self.lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1" if keep_alive else "HTTP/1.0"

            def setup(self):
                super().setup()
                with outer.lock:
                    outer.connections += 1

            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                with outer.lock:
                    outer.requests.append(body)
                    reply = outer.replies.pop(0) if outer.replies else [content("{}"), finish()]
                if callable(reply):
                    reply = reply(body)
                if isinstance(reply, tuple):
                    status, text = reply
                    raw = text.encode()
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return
                lines = [f"data: {json.dumps(e)}\n\n".encode() for e in reply] + [b"data: [DONE]\n\n"]
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                if keep_alive:
                    self.send_header("Content-Length", str(sum(map(len, lines))))
                self.end_headers()
                for line in lines:
                    self.wfile.write(line)
                    self.wfile.flush()
                    if gap:
                        time.sleep(gap)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1/chat/completions"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def provider(url):
    return DesktopApiProvider(name="fixture", label="Fixture", wire="openai", base_url=url,
                              env_key="GEOFORGE_FIXTURE_KEY", models={"m": "m"}, default_model="m",
                              explicit_key="sk-fixture")


@pytest.fixture
def setup(tmp_path):
    ki_dir = tmp_path / "ki"
    ki_dir.mkdir()
    (ki_dir / "SKILL.md").write_text("# VIC\nUse 0.25 degree grid.\n", encoding="utf-8")
    proj = tmp_path / "project"
    (proj / "inputs").mkdir(parents=True)
    return KI("VIC", ki_dir), SimpleNamespace(root=proj, roles={}), proj


def visible(pieces):
    return [p for p in pieces if not p.startswith("\n[[GEOF_TOOL:")]


# --------------------------------------------------------------------------- streaming

def test_answer_streams_live_and_is_not_repeated(setup):
    ki, cfg, _ = setup
    answer = "".join(f"word{i:03d} " for i in range(200))
    srv = Server([[*(content(answer[i:i + 40]) for i in range(0, len(answer), 40)), finish()]], gap=0.02)
    try:
        seen = []
        for piece in api.run(provider(srv.url), ki, cfg, "sys", "task"):
            seen.append((time.monotonic(), piece))
    finally:
        srv.close()
    text = [p for _, p in seen]
    assert "".join(text) == answer                         # every word once, in order
    assert len(text) > 3                                   # it arrived in pieces, not at the end
    assert seen[-1][0] - seen[0][0] > 0.2                  # the first piece came well before the last


def test_narration_before_a_tool_call_stays_hidden(setup):
    ki, cfg, _ = setup
    srv = Server([
        [content("Let me read SKILL.md first."), call(0, "c1", "read_ki_file", {"path": "SKILL.md"}),
         finish("tool_calls")],
        [content("The grid is 0.25 degree."), finish()],
    ])
    try:
        out = "".join(visible(list(api.run(provider(srv.url), ki, cfg, "sys", "task"))))
    finally:
        srv.close()
    assert out == "The grid is 0.25 degree."
    assert "0.25 degree grid" in srv.requests[1]["messages"][-1]["content"]


def test_stream_keeps_usage_and_asks_for_it():
    srv = Server([[content("hi"), finish(), usage(11, 2)]])
    try:
        data = api._post(srv.url, {}, {"model": "m", "messages": []}, provider="api:fixture", wire="openai")
    finally:
        srv.close()
    assert data["usage"] == {"prompt_tokens": 11, "completion_tokens": 2}
    assert data["choices"][0]["message"]["content"] == "hi"
    assert srv.requests[0]["stream_options"] == {"include_usage": True}


def test_endpoint_refusing_stream_options_is_asked_again_without_it():
    srv = Server([(400, '{"error": {"message": "unknown field stream_options"}}'), [content("ok"), finish()]])
    try:
        data = api._post(srv.url, {}, {"model": "m", "messages": []}, provider="api:fixture", wire="openai")
    finally:
        srv.close()
    assert data["choices"][0]["message"]["content"] == "ok"
    assert "stream_options" in srv.requests[0] and "stream_options" not in srv.requests[1]


def test_calls_to_one_host_reuse_one_connection():
    srv = Server([[content(str(i)), finish()] for i in range(3)], keep_alive=True)
    try:
        got = [api._post(srv.url, {}, {"model": "m", "messages": []}, provider="api:fixture", wire="openai")
               ["choices"][0]["message"]["content"] for _ in range(3)]
    finally:
        srv.close()
    assert got == ["0", "1", "2"]
    assert srv.connections == 1


# --------------------------------------------------------------------------- tools

def test_read_only_calls_in_one_reply_run_together_in_call_order(setup):
    ki, cfg, _ = setup
    live = {"now": 0, "most": 0}
    lock = threading.Lock()

    def slow_read(name, args, *a, **k):
        with lock:
            live["now"] += 1
            live["most"] = max(live["most"], live["now"])
        time.sleep(0.4)
        with lock:
            live["now"] -= 1
        return f"{name}:{args['path']}"

    srv = Server([
        [call(i, f"c{i}", "read_ki_file", {"path": f"f{i}.md"}) for i in range(3)] + [finish("tool_calls")],
        [content("done"), finish()],
    ])
    try:
        started = time.monotonic()
        out = "".join(visible(list(api.run(provider(srv.url), ki, cfg, "sys", "task",
                                            turn_hooks={"execute_tool": slow_read}))))
        took = time.monotonic() - started
    finally:
        srv.close()
    assert out == "done"
    assert live["most"] >= 2 and took < 1.1                # 3 x 0.4 s one after another would be 1.2 s
    tool_msgs = [m for m in srv.requests[1]["messages"] if m["role"] == "tool"]
    assert [(m["tool_call_id"], m["content"]) for m in tool_msgs] == [
        (f"c{i}", f"read_ki_file:f{i}.md") for i in range(3)]


def test_long_tool_output_is_spilled_and_read_back(setup):
    ki, cfg, proj = setup
    big = "\n".join(f"row {i:05d}: diagnostic value" for i in range(3000))

    def execute(name, args, *a, **k):
        if name == "run_ki_tool":
            return big
        return api.execute_tool(name, args, *a, **k)

    def read_back(body):
        shown = [m for m in body["messages"] if m["role"] == "tool"][-1]["content"]
        assert len(shown) < 25_000 and "_tool_output/" in shown
        rel = shown.split("saved as ", 1)[1].split(". ", 1)[0]
        return [call(0, "c2", "read_project_file", {"path": rel, "start_line": 1000, "line_count": 2}),
                finish("tool_calls")]

    def answer(body):
        page = [m for m in body["messages"] if m["role"] == "tool"][-1]["content"]
        return [content("found" if "row 00999" in page else "missing: " + page[:200]), finish()]

    srv = Server([[call(0, "c1", "run_ki_tool", {"tool": "x"}), finish("tool_calls")], read_back, answer])
    try:
        out = "".join(visible(list(api.run(provider(srv.url), ki, cfg, "sys", "task", project_mode=True,
                                            setup_context={"project_root": str(proj)},
                                            turn_hooks={"execute_tool": execute}))))
    finally:
        srv.close()
    assert out == "found"


@pytest.mark.skipif(ft.ripgrep() is None, reason="ripgrep not available")
def test_search_finds_project_text_but_never_request_cards(setup):
    ki, cfg, proj = setup
    (proj / "inputs" / "a.txt").write_text("x = 1\nTIME_STEP = 3600\n", encoding="utf-8")
    (proj / "inputs" / "setup-request.json").write_text('{"code": "TIME_STEP secret"}', encoding="utf-8")
    out = api.execute_tool("search_files", {"pattern": "time_step", "where": "project"}, ki, cfg,
                           project_mode=True, setup_context={"project_root": str(proj)})
    assert "inputs/a.txt\nLine 2: TIME_STEP = 3600" in out
    assert "secret" not in out and "setup-request" not in out
    with pytest.raises(api.ToolError):
        api.execute_tool("search_files", {"pattern": "x", "path": "inputs/setup-request.json",
                                          "where": "project"}, ki, cfg,
                         project_mode=True, setup_context={"project_root": str(proj)})


def test_edit_needs_a_read_first_and_keeps_crlf(setup):
    ki, cfg, proj = setup
    from kiss_cli import ki_guard
    ki_guard.enroll(ki.root)                                 # writes need the KI's host baseline
    target = proj / "inputs" / "run.cfg"
    target.write_bytes(b"a = 1\r\nb = 2\r\n")
    ctx = {"project_root": str(proj)}
    edit = {"path": "inputs/run.cfg", "old_string": "b = 2", "new_string": "b = 3"}
    with pytest.raises(api.ToolError, match="read"):
        api.execute_tool("edit_project_file", edit, ki, cfg, project_mode=True, setup_context=ctx)
    api.execute_tool("read_project_file", {"path": "inputs/run.cfg"}, ki, cfg, project_mode=True,
                     setup_context=ctx)
    out = api.execute_tool("edit_project_file", edit, ki, cfg, project_mode=True, setup_context=ctx)
    assert out.startswith("edited inputs/run.cfg (line 2)")
    assert target.read_bytes() == b"a = 1\r\nb = 3\r\n"


def test_flow_policy_offers_the_new_file_tools():
    from ki_tools_common.flow import policy
    assert all("search_files" in tools for tools in policy.API_TOOLS_BY_STATE.values())
    assert "edit_project_file" in policy.API_TOOLS_BY_STATE[policy.State.EXECUTING]
    assert "edit_project_file" not in policy.API_TOOLS_BY_STATE[policy.State.PLANNING]


# --------------------------------------------------------------------------- memory sessions

def test_two_memory_sessions_at_once_keep_their_own_records(setup, tmp_path):
    ki, cfg, _ = setup
    original = (api._openai_turn, api._post, api.execute_tool, api.TIMEOUT)
    servers = [Server([[content(f"answer {n}"), finish(), usage(10 + n, 1)]], gap=0.15) for n in range(2)]
    results: dict[int, str] = {}
    during: list[tuple] = []
    both_in = threading.Barrier(2)

    def turn(n):
        with DesktopAgentSession(api, tmp_path / f"s{n}", policy="raw_append") as sess:
            both_in.wait()
            pieces = []
            for piece in sess.run(provider(servers[n].url), ki, cfg, "sys", f"task {n}"):
                pieces.append(piece)
                during.append((api._openai_turn, api._post, api.execute_tool, api.TIMEOUT))
            results[n] = "".join(pieces)
            results[f"dir{n}"] = sess.session_dir / sess.session_id

    threads = [threading.Thread(target=turn, args=(n,)) for n in range(2)]
    try:
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
    finally:
        for s in servers:
            s.close()
    assert results[0] == "answer 0" and results[1] == "answer 1"
    assert all(hooks == original for hooks in during)       # the module was never patched
    for n in range(2):
        rows = [json.loads(line) for line in (results[f"dir{n}"] / "calls.jsonl").read_text().splitlines()]
        assert len(rows) == 1 and rows[0]["usage"]["prompt_tokens"] == 10 + n


# --------------------------------------------------------------------------- chat memory (gui)

def helper(text):
    """A memory helper call's reply: plain JSON, as helper calls do not stream."""
    return 200, json.dumps({"choices": [{"message": {"content": text}}], "usage": {}})


def _chat(srv, ki, cfg, proj, task, history):
    from kiss_cli import agent_memory
    return "".join(visible(list(agent_memory.run(
        api, proj, provider(srv.url), ki, cfg, "sys", task, history=history, project_mode=True,
        setup_context={"project_root": str(proj)}))))


def test_chat_memory_keeps_tool_work_and_picks_up_other_agents_turns(setup, monkeypatch):
    from kiss_cli import settings
    ki, cfg, proj = setup
    monkeypatch.setattr(settings, "api_memory_policy", lambda data=None: "statemem")
    ledger = '{"supersede": [], "add": [{"content": "Use a 0.25 degree grid.", "priority": "hard"}]}'
    srv = Server([
        [call(0, "c1", "read_ki_file", {"path": "SKILL.md"}), finish("tool_calls")],
        [content("Grid is 0.25 degree."), finish()],
        helper(ledger),                                           # StateMem: end of turn 1
        helper('{"supersede": [], "add": []}'),                  # StateMem: the CLI agent's turn
        [content("Still 0.25."), finish()],
        helper('{"supersede": [], "add": []}'),                  # StateMem: end of turn 2
    ])
    earlier = [{"id": "m1", "role": "user", "text": "earlier question"},
               {"id": "m2", "role": "assistant", "text": "earlier answer"}]
    try:
        assert _chat(srv, ki, cfg, proj, "What grid?", earlier) == "Grid is 0.25 degree."
        later = earlier + [{"id": "m3", "role": "user", "text": "What grid?"},
                           {"id": "m4", "role": "assistant", "text": "Grid is 0.25 degree."},
                           {"id": "m5", "role": "user", "text": "cli question"},
                           {"id": "m6", "role": "assistant", "text": "cli answer"}]
        assert _chat(srv, ki, cfg, proj, "And now?", later) == "Still 0.25."
    finally:
        srv.close()
    sent = srv.requests[4]["messages"]
    texts = [m.get("content") for m in sent]
    assert "earlier question" in texts and "cli answer" in texts       # chat before memory + other agent
    assert texts.count("What grid?") == 1                              # its own turn is not repeated
    assert any(m.get("tool_calls") for m in sent)                      # turn 1's tool work is remembered
    assert any("Use a 0.25 degree grid." in str(m.get("content")) for m in sent), [(m["role"], str(m.get("content"))[:80]) for m in sent]
    assert len(srv.requests) == 6                                      # no encoder call per old turn
    assert (proj / "memory" / "api" / "chat.json").is_file()


def test_engine_default_memory_keeps_the_text_history(setup, monkeypatch):
    from kiss_cli import settings
    ki, cfg, proj = setup
    monkeypatch.setattr(settings, "api_memory_policy", lambda data=None: "engine_default")
    srv = Server([[content("ok"), finish()]])
    try:
        assert _chat(srv, ki, cfg, proj, "now", [{"id": "m1", "role": "user", "text": "before"}]) == "ok"
    finally:
        srv.close()
    assert [m.get("content") for m in srv.requests[0]["messages"]][1:] == ["before", "now"]
    assert not (proj / "memory" / "api").exists()


def test_catalog_models_become_providers_with_settings_keys():
    from kiss_cli import settings
    bailian = api.PROVIDERS["bailian"]
    assert bailian.env_key == "DASHSCOPE_API_KEY" and "qwen3.8-27b" in bailian.models
    assert api.PROVIDERS["moonshot"].models == {"kimi-k3.1-pro": "kimi-k3.1-pro"}
    assert api.CATALOG_MODELS[("deepseek", "deepseek-reasoner")]["timeout_s"] == 900
    assert {p.env_key for p in api.PROVIDERS.values()} <= set(settings.KEY_NAMES)


def test_execution_turns_label_remembered_turns_as_history(setup, monkeypatch):
    """execution_context labels earlier chat as history in execution turns; memory keeps that."""
    from kiss_cli import execution_context, settings
    ki, cfg, proj = setup
    monkeypatch.setattr(settings, "api_memory_policy", lambda data=None: "statemem")
    srv = Server([
        [call(0, "c1", "read_ki_file", {"path": "SKILL.md"}), finish("tool_calls")],
        [content("OLD CLAIM: all done"), finish()],
        helper('{"supersede": [], "add": []}'),
        [content("Checked again."), finish()],
        helper('{"supersede": [], "add": []}'),
    ])
    turn1 = [{"id": "m1", "role": "user", "text": "Run it"},
             {"id": "m2", "role": "assistant", "text": "OLD CLAIM: all done"}]
    try:
        assert _chat(srv, ki, cfg, proj, "Run it", []) == "OLD CLAIM: all done"
        labelled = execution_context.historical_messages(turn1)
        assert _chat(srv, ki, cfg, proj, "Continue", labelled) == "Checked again."
    finally:
        srv.close()
    sent = srv.requests[3]["messages"]
    said = [m for m in sent[1:-1] if m["role"] in ("user", "assistant") and m.get("content")]
    assert said and all(m["content"].startswith("[HISTORICAL CONVERSATION]") for m in said)
    assert any(m["role"] == "tool" and "# VIC" in m["content"] for m in sent)     # tool work kept as is
    assert sent[-1]["content"] == "Continue"
    doc = json.loads(next((proj / "memory" / "api" / "sessions").glob("*.json")).read_text(encoding="utf-8"))
    assert not any("[HISTORICAL CONVERSATION]" in str(m.get("content")) for m in doc["raw_messages"])
