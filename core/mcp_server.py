"""MCP server (stdio) that offers the desktop tool to another agent.

    python -m core.mcp_server --share-current-window

Nothing can be approved through this server: it has no confirmation screen, so
every step that would need a click on the assistant is refused. Screen sharing
stays off unless you add --share-current-window to the client's configuration.
Moving the mouse pauses and Esc twice stops, as in the app.
"""
from __future__ import annotations

import json
import sys

OPERATIONS = ["observe", "act", "plan", "arrange", "pause", "continue", "stop"]


def _tool() -> dict:
    from actions.desktop_agent import TOOL
    from core.providers.base import parameters_of
    schema = parameters_of(TOOL)
    schema["properties"]["operation"]["enum"] = OPERATIONS
    return {"name": TOOL["name"],
            "description": TOOL["description"] + " Steps that need the user's confirmation are refused here.",
            "inputSchema": schema}


def _call(arguments: dict) -> dict:
    from actions.desktop_agent import desktop_agent
    from core.agent_runtime import get_runtime
    operation = arguments.get("operation", "observe")
    if operation not in OPERATIONS:
        return {"content": [{"type": "text", "text": "That operation is not offered here."}], "isError": True}
    if operation in ("act", "plan"):
        get_runtime().begin_request()
    return {"content": [{"type": "text", "text": str(desktop_agent(arguments))}]}


def handle(request: dict) -> dict | None:
    """One JSON-RPC message in, one reply out (None for notifications)."""
    if "id" not in request:
        return None
    method, params = request.get("method"), request.get("params") or {}
    reply = {"jsonrpc": "2.0", "id": request["id"]}
    try:
        if method == "initialize":
            reply["result"] = {"protocolVersion": params.get("protocolVersion", "2025-06-18"),
                               "capabilities": {"tools": {}},
                               "serverInfo": {"name": "assistant-worker", "version": "1"}}
        elif method == "ping":
            reply["result"] = {}
        elif method == "tools/list":
            reply["result"] = {"tools": [_tool()]}
        elif method == "tools/call" and params.get("name") == "desktop_agent":
            reply["result"] = _call(params.get("arguments") or {})
        else:
            reply["error"] = {"code": -32601, "message": "Unknown method or tool."}
    except Exception as exc:
        reply["error"] = {"code": -32603, "message": f"{type(exc).__name__}: {exc}"[:300]}
    return reply


def main() -> None:
    out, sys.stdout = sys.stdout, sys.stderr  # stdout carries protocol messages only
    from core.agent_runtime import get_runtime
    from core.screen_context import ScreenScope
    from core.takeover import InputWatcher
    runtime = get_runtime()
    runtime.watcher = InputWatcher(lambda: runtime.control("pause"), lambda: runtime.control("stop"))
    if "--share-current-window" in sys.argv[1:]:
        runtime.set_scope(ScreenScope.WINDOW)
    sys.stdin.reconfigure(encoding="utf-8")
    out.reconfigure(encoding="utf-8")
    for line in sys.stdin:
        try:
            request = json.loads(line)
        except ValueError:
            continue
        if not isinstance(request, dict):
            continue
        reply = handle(request)
        if reply is not None:
            out.write(json.dumps(reply, ensure_ascii=False) + "\n")
            out.flush()


if __name__ == "__main__":
    main()
