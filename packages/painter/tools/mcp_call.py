"""Minimal MCP client for the live Painter adapter (no gateway needed).

    python tools/mcp_call.py list [filter]
    python tools/mcp_call.py describe <tool>
    python tools/mcp_call.py call <tool> '<json args>'
    python tools/mcp_call.py load <skill>

The endpoint is the registry entry of the Painter that tools/hidden_painter.py started
(its PID is in ~/.dcc-mcp/substance3d_painter/hidden_session.json), or --pid / --url.
It never falls back to "the newest Painter": the user may have their own Painter open,
and calls must not land in it.
"""

from __future__ import annotations

import argparse
import itertools
import json
import sys
import time
import urllib.request
from pathlib import Path

REGISTRY = Path.home() / ".dcc-mcp" / "registry-live" / "services.json"
HIDDEN_SESSION = Path.home() / ".dcc-mcp" / "substance3d_painter" / "hidden_session.json"
_ids = itertools.count(1)


def hidden_pid() -> int:
    try:
        return int(json.loads(HIDDEN_SESSION.read_text(encoding="utf-8"))["pid"])
    except (OSError, ValueError, KeyError, TypeError):
        raise SystemExit(
            "no hidden Painter session; start one with tools/hidden_painter.py start, or pass --pid/--url"
        ) from None


def endpoint(pid: int | None = None) -> str:
    target = pid if pid is not None else hidden_pid()
    entries = json.loads(REGISTRY.read_text(encoding="utf-8"))
    live = [
        e
        for e in entries
        if e.get("dcc_type") == "substance3d_painter" and int(e.get("pid") or e.get("runtime_pid") or 0) == target
    ]
    if not live:
        raise SystemExit(f"no live Painter adapter with PID {target} in the registry")
    entry = max(live, key=lambda e: e.get("last_heartbeat", {}).get("secs_since_epoch", 0))
    return f"http://{entry['host']}:{entry['port']}/mcp"


class Client:
    def __init__(self, url: str) -> None:
        self.url = url
        self.session: str | None = None
        result = self.rpc(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "mcp_call", "version": "0"},
            },
        )
        self.server = result
        self.notify("notifications/initialized")

    def _post(self, payload: dict) -> dict | None:
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        req = urllib.request.Request(self.url, json.dumps(payload).encode(), headers)
        with urllib.request.urlopen(req, timeout=600) as resp:
            self.session = resp.headers.get("Mcp-Session-Id") or self.session
            body = resp.read().decode("utf-8")
        if not body.strip():
            return None
        if body.lstrip().startswith("{"):
            return json.loads(body)
        # SSE: take the last data: line carrying a JSON-RPC response
        message = None
        for line in body.splitlines():
            if line.startswith("data:"):
                data = line[5:].strip()
                if data:
                    message = json.loads(data)
        return message

    def notify(self, method: str, params: dict | None = None) -> None:
        self._post({"jsonrpc": "2.0", "method": method, "params": params or {}})

    def rpc(self, method: str, params: dict | None = None) -> dict:
        reply = self._post({"jsonrpc": "2.0", "id": next(_ids), "method": method, "params": params or {}})
        if reply is None:
            raise RuntimeError(f"{method}: empty reply")
        if "error" in reply:
            raise RuntimeError(f"{method}: {reply['error']}")
        return reply["result"]

    def tools(self) -> list[dict]:
        out, cursor = [], None
        while True:
            res = self.rpc("tools/list", {"cursor": cursor} if cursor else {})
            out.extend(res.get("tools", []))
            cursor = res.get("nextCursor")
            if not cursor:
                return out

    def call(self, name: str, args: dict, *, wait: bool = True, timeout: float = 900) -> dict:
        res = self.rpc("tools/call", {"name": name, "arguments": args})
        poll = (res.get("structuredContent") or {}).get("core_poll")
        if not wait or not poll:
            return res
        started = time.monotonic()
        while time.monotonic() - started < timeout:
            time.sleep(1)
            status = self.rpc("tools/call", {"name": poll["tool"], "arguments": poll["arguments"]})
            body = status.get("structuredContent") or {}
            state = body.get("status")
            if state in {"completed", "failed", "cancelled", "interrupted"}:
                result = body.get("result")
                if isinstance(result, dict) and ("structuredContent" in result or "content" in result):
                    return result
                return {"structuredContent": body, "isError": state != "completed"}
        raise TimeoutError(f"job {poll['arguments'].get('job_id')} still running after {timeout}s")


def _print_result(res: dict) -> int:
    structured = res.get("structuredContent")
    if structured is not None:
        print(json.dumps(structured, indent=2, ensure_ascii=False))
    else:
        for item in res.get("content", []):
            print(item.get("text", item))
    return 1 if res.get("isError") else 0


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url")
    parser.add_argument("--pid", type=int, help="target this Painter PID instead of the hidden session")
    parser.add_argument("--load", action="append", default=[], help="skill to load first (repeatable)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_list = sub.add_parser("list")
    p_list.add_argument("filter", nargs="?", default="")
    p_desc = sub.add_parser("describe")
    p_desc.add_argument("tool")
    p_call = sub.add_parser("call")
    p_call.add_argument("tool")
    p_call.add_argument("args", nargs="?", default="{}")
    p_load = sub.add_parser("load")
    p_load.add_argument("skill")
    args = parser.parse_args(argv)
    client = Client(args.url or endpoint(args.pid))
    # Skills load per MCP session, and every invocation opens a new session.
    for skill in args.load:
        res = client.call("load_skill", {"skill_name": skill})
        if res.get("isError"):
            print(f"load_skill {skill} failed", file=sys.stderr)
    if args.cmd == "list":
        for tool in client.tools():
            if args.filter.lower() in tool["name"].lower():
                print(f"{tool['name']}: {(tool.get('description') or '').splitlines()[0][:110]}")
        return 0
    if args.cmd == "describe":
        for tool in client.tools():
            if tool["name"] == args.tool:
                print(json.dumps(tool, indent=2, ensure_ascii=False))
                return 0
        print("not found", file=sys.stderr)
        return 1
    if args.cmd == "load":
        return _print_result(client.call("load_skill", {"skill_name": args.skill}))
    return _print_result(client.call(args.tool, json.loads(args.args)))


if __name__ == "__main__":
    sys.exit(main())
