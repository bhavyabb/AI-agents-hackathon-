"""Plain-Python MCP client for Natoma's streamable-HTTP gateway.

Mirrors the connection pattern in natoma-subconscious-starter/python/src/mcp.py
but without the LangChain dependency. Speaks MCP's JSON-RPC 2.0 over a single
HTTP POST per call (initialize once, then `tools/call`).

Usage:
    from app.natoma_mcp import NatomaMCP
    gh = NatomaMCP(url=settings.natoma_mcp_github_url, key=settings.natoma_mcp_github_key)
    result = await gh.call_tool("list_commits", {"owner": "x", "repo": "y", "perPage": 5})

If the URL or key is empty, `call_tool` raises NatomaUnavailable so callers can
fall back to the existing mock behavior. Each `call_tool` runs its own init
handshake — fine for a hackathon-scale call rate; cache the session for
production.
"""
import json
import uuid
from typing import Any, Optional

import httpx

from app.utils.logger import get_logger

logger = get_logger("natoma_mcp")


class NatomaUnavailable(RuntimeError):
    """Raised when an MCP is not configured (missing URL or key)."""


class NatomaMCPError(RuntimeError):
    """Raised when an MCP call returns an error result."""


def _parse_sse_or_json(body: str) -> dict:
    """Natoma's streamable-HTTP transport may reply as either plain JSON or
    SSE `event: message\\ndata: {...}\\n\\n` framing. Handle both."""
    s = body.strip()
    if not s:
        raise NatomaMCPError("empty MCP response")
    if s.startswith("{"):
        return json.loads(s)
    # SSE — find the first `data:` line and parse it.
    for line in s.splitlines():
        line = line.strip()
        if line.startswith("data:"):
            payload = line[len("data:"):].strip()
            if payload:
                return json.loads(payload)
    raise NatomaMCPError(f"unrecognised MCP response: {s[:200]}")


class NatomaMCP:
    """One MCP server connection. Thread-safe to instantiate, not to share sessions."""

    def __init__(self, url: str, key: str, name: str = "natoma") -> None:
        self.url = (url or "").strip()
        self.key = (key or "").strip()
        self.name = name

    @property
    def configured(self) -> bool:
        return bool(self.url and self.key)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.key}",
            "Content-Type":  "application/json",
            "Accept":        "application/json, text/event-stream",
            "MCP-Protocol-Version": "2025-06-18",
        }

    async def _rpc(
        self,
        client: httpx.AsyncClient,
        method: str,
        params: Optional[dict] = None,
        session_id: Optional[str] = None,
    ) -> tuple[dict, Optional[str]]:
        """Send a single JSON-RPC request. Returns (result, session_id_from_header)."""
        headers = self._headers()
        if session_id:
            headers["Mcp-Session-Id"] = session_id

        body = {
            "jsonrpc": "2.0",
            "id":      str(uuid.uuid4()),
            "method":  method,
        }
        if params is not None:
            body["params"] = params

        resp = await client.post(self.url, json=body, headers=headers)
        resp.raise_for_status()

        new_sid = resp.headers.get("Mcp-Session-Id") or resp.headers.get("mcp-session-id")
        text = resp.text
        if not text:
            return {}, new_sid

        parsed = _parse_sse_or_json(text)
        if "error" in parsed and parsed.get("error"):
            raise NatomaMCPError(f"{method} → {parsed['error']}")
        return parsed.get("result") or {}, new_sid

    async def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict:
        """Run the full MCP handshake and invoke one tool.

        Returns the parsed tool result. Tool responses typically look like:
          {"content": [{"type": "text", "text": "..."}], "isError": false}
        We return that raw shape; callers parse the inner content themselves.
        """
        if not self.configured:
            raise NatomaUnavailable(f"natoma MCP '{self.name}' is not configured")

        async with httpx.AsyncClient(timeout=60.0) as client:
            # 1. initialize
            init_result, session_id = await self._rpc(
                client,
                "initialize",
                params={
                    "protocolVersion": "2025-06-18",
                    "capabilities":    {},
                    "clientInfo":      {"name": "hiveops", "version": "0.1.0"},
                },
            )
            logger.info(
                f"natoma_mcp init name={self.name} "
                f"server={init_result.get('serverInfo', {}).get('name', '?')} "
                f"session={'yes' if session_id else 'no'}"
            )

            # 2. notifications/initialized (no response expected)
            try:
                notify_body = {"jsonrpc": "2.0", "method": "notifications/initialized"}
                notify_headers = self._headers()
                if session_id:
                    notify_headers["Mcp-Session-Id"] = session_id
                await client.post(self.url, json=notify_body, headers=notify_headers)
            except httpx.HTTPError:
                pass  # notification — failures are non-fatal

            # 3. tools/call
            call_result, _ = await self._rpc(
                client,
                "tools/call",
                params={"name": tool_name, "arguments": arguments},
                session_id=session_id,
            )
            if call_result.get("isError"):
                raise NatomaMCPError(f"tool {tool_name} returned error: {call_result}")
            logger.info(f"natoma_mcp call name={self.name} tool={tool_name} ok")
            return call_result

    async def list_tools(self) -> list[dict]:
        """List available tools — useful for discovery when you don't know names."""
        if not self.configured:
            raise NatomaUnavailable(f"natoma MCP '{self.name}' is not configured")
        async with httpx.AsyncClient(timeout=30.0) as client:
            _, session_id = await self._rpc(
                client,
                "initialize",
                params={
                    "protocolVersion": "2025-06-18",
                    "capabilities":    {},
                    "clientInfo":      {"name": "hiveops", "version": "0.1.0"},
                },
            )
            result, _ = await self._rpc(client, "tools/list", session_id=session_id)
            return result.get("tools") or []


def extract_text(tool_result: dict) -> str:
    """Concatenate text blocks from an MCP tool result for quick logging/display."""
    parts = []
    for c in tool_result.get("content") or []:
        if c.get("type") == "text":
            parts.append(c.get("text", ""))
        elif c.get("type") == "resource":
            # GitHub MCP returns file contents inside a `resource` block
            res = c.get("resource") or {}
            if "text" in res:
                parts.append(res["text"])
    return "\n".join(parts)


def extract_resource_text(tool_result: dict) -> Optional[str]:
    """Pull the first resource-text block from an MCP tool result, if any."""
    for c in tool_result.get("content") or []:
        if c.get("type") == "resource":
            res = c.get("resource") or {}
            if "text" in res:
                return res["text"]
    return None


def extract_json(tool_result: dict) -> Any:
    """Many MCP tools return their JSON payload as a text block. Try to parse it."""
    raw = extract_text(tool_result)
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw
