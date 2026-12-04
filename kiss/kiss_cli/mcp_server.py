"""Dedicated stdio MCP entry point over GeoForge's versioned runtime service.

The host supplies one existing project via --project or GEOFORGE_PROJECT. No
Desktop GUI/CLI startup, credential lookup, automatic project creation or model
execution belongs in this adapter. Install the optional ``kiss-ki[mcp]`` extra.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import logging
import os
from pathlib import Path
import sys

from .runtime_service import RuntimeService, ServiceError, SCHEMA_VERSION, operation_schemas


SERVER_VERSION = "0.2.0"
_RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "schema_version": {"const": SCHEMA_VERSION}, "ok": {"type": "boolean"},
        "result": {"type": "object"},
        "error": {"type": "object", "properties": {"code": {"type": "string"}, "message": {"type": "string"}},
                  "required": ["code", "message"], "additionalProperties": False},
    },
    "required": ["schema_version", "ok"], "additionalProperties": False,
    "oneOf": [
        {"properties": {"ok": {"const": True}}, "required": ["result"], "not": {"required": ["error"]}},
        {"properties": {"ok": {"const": False}}, "required": ["error"], "not": {"required": ["result"]}},
    ],
}


class _Discard:
    """Suppress incidental library prints without storing private output."""

    def write(self, value):
        return len(value)

    def flush(self):
        pass


def create_server(service: RuntimeService):
    # Optional imports stay outside the ordinary Desktop startup/import path.
    import anyio
    from mcp.server import Server
    from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool, ToolAnnotations

    serial = anyio.Lock()

    async def list_tools(_context, _params):
        return ListToolsResult(tools=[Tool(
            name=row["name"], description=row["description"], input_schema=row["input_schema"],
            output_schema=_RESPONSE_SCHEMA,
            annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False,
                                        idempotent_hint=True, open_world_hint=False),
        ) for row in operation_schemas()])

    def invoke(name, arguments):
        # The dedicated process serializes reads, so these process-wide Python
        # stream redirects cannot overlap another service call. Wire I/O uses
        # the SDK's own streams. No raw diagnostics reach the host or model.
        with contextlib.redirect_stdout(_Discard()), contextlib.redirect_stderr(_Discard()):
            return service.call(name, arguments)

    async def call_tool(_context, params):
        async with serial:
            result = await anyio.to_thread.run_sync(
                invoke, params.name, params.arguments if params.arguments is not None else {})
        return CallToolResult(
            content=[TextContent(type="text", text=json.dumps(result, ensure_ascii=False, allow_nan=False))],
            structured_content=result, is_error=not result["ok"],
        )

    return Server(
        "geoforge", version=SERVER_VERSION, on_list_tools=list_tools, on_call_tool=call_tool,
        instructions=("Inspect capabilities first, then use the returned project_id. "
                      "This connection exposes read-only observations. Dependency detection is not "
                      "readiness; no operation approves, downloads or executes scientific work."),
    )


async def serve(service: RuntimeService) -> None:
    from mcp.server.stdio import stdio_server

    server = create_server(service)
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


class _Parser(argparse.ArgumentParser):
    def error(self, _message):
        # argparse's default diagnostic can echo arbitrary argument values.
        raise ServiceError("invalid_arguments")


def main(argv=None) -> int:
    parser = _Parser(prog="geoforge-mcp", description="Serve the selected GeoForge project over stdio MCP.")
    parser.add_argument("--project", help="Existing absolute project directory (or GEOFORGE_PROJECT).")
    try:
        args = parser.parse_args(argv)
        project = args.project if args.project is not None else os.environ.get("GEOFORGE_PROJECT")
        if not project:
            raise ServiceError("invalid_project")
        service = RuntimeService(Path(project))
    except ServiceError as error:
        print(f"geoforge-mcp: {error}", file=sys.stderr)
        return 2
    try:
        import anyio
        import mcp.server  # noqa: F401 -- fail before starting protocol I/O
    except ImportError:
        print("geoforge-mcp: Install the GeoForge runtime's optional mcp extra.", file=sys.stderr)
        return 2
    previous = logging.root.manager.disable
    try:
        # SDK parse/validation logs may contain input bytes. Public diagnostics
        # are the fixed startup errors here and the bounded service envelopes.
        logging.disable(logging.CRITICAL)
        anyio.run(serve, service)
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception:
        print("geoforge-mcp: The connection stopped unexpectedly.", file=sys.stderr)
        return 1
    finally:
        logging.disable(previous)


if __name__ == "__main__":
    raise SystemExit(main())
