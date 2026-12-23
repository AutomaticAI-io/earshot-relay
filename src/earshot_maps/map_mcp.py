"""MCP map tools, always forwarding the caller's real REST credential."""
from __future__ import annotations

import contextvars
from urllib.parse import quote

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings

current_map_token = contextvars.ContextVar("map_caller_token", default=None)
_UNSENT = (httpx.ConnectError, httpx.ConnectTimeout, httpx.UnsupportedProtocol, httpx.InvalidURL)


class _Ambiguous(Exception):
    """A mutation was (or may have been) sent and no usable answer came back."""


async def _send(client, method, path, headers, **kwargs):
    try:
        response = await client.request(method, path, headers=headers, **kwargs)
    except _UNSENT:
        raise ToolError("map service unavailable") from None
    except httpx.HTTPError:
        if method == "POST":
            raise _Ambiguous("response_lost") from None
        raise ToolError("map service unavailable") from None
    if method == "POST" and response.status_code >= 500:
        raise _Ambiguous("server_error")
    if response.status_code >= 400:
        raise ToolError("map request refused")
    try:
        data = response.json()
    except ValueError:
        data = None
    if not isinstance(data, dict):
        if method == "POST":
            raise _Ambiguous("response_unreadable")
        raise ToolError("map service returned an unexpected response")
    return data


def _path(installation, map_name):
    return "/v1/maps/" + quote(installation, safe="") + "/" + quote(map_name, safe="")


def install_tools(mcp, call):
    @mcp.tool(description="Read this installation's active approved sound map.")
    async def map_active(installation: str, map_name: str) -> dict:
        return await call("GET", _path(installation, map_name) + "/active")

    @mcp.tool(description="Read this installation's immutable map revision history.")
    async def map_history(installation: str, map_name: str) -> dict:
        return await call("GET", _path(installation, map_name) + "/history")

    @mcp.tool(description="Read-only exact submission reconciliation; unknown is never a failed edit.")
    async def map_reconcile(installation: str, map_name: str, submission_id: str) -> dict:
        return await call("GET", _path(installation, map_name) + "/submissions/" + quote(submission_id, safe=""))

    @mcp.tool(description="Submit one proposal, rejection, selective approval or compensating undo. Approval and undo need separately issued operator proof. Never blindly retry an unknown submission.")
    async def map_submit(installation: str, map_name: str, submission_id: str,
                         operation: str, intent: dict, proof: str | None = None) -> dict:
        try:
            result = await call("POST", _path(installation, map_name) + "/submissions",
                                json={"submission_id": submission_id, "operation": operation,
                                      "intent": intent, "proof": proof})
            if not (isinstance(result, dict) and result.get("submission_id") == submission_id
                    and result.get("status") in ("applied", "refused", "not-applied", "unknown")):
                raise _Ambiguous("response_unreadable")
            return result
        except _Ambiguous as exc:
            # Possibly committed: report unknown and how to reconcile, never failure.
            return {"installation": installation, "map": map_name, "submission_id": submission_id,
                    "operation": operation, "status": "unknown", "detail": str(exc),
                    "reconcile": "map_reconcile with this exact submission_id; never resubmit it"}


def build_host_mcp(_app):
    mcp = MCPServer("earshot-host-maps", log_level="WARNING")
    backend = {"app": None}

    async def call(method, path, **kwargs):
        token = current_map_token.get()
        if not token:
            raise ToolError("caller credential unavailable")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=backend["app"]),
                                     base_url="http://earshot-host.internal") as client:
            return await _send(client, method, path, {"Authorization": f"Bearer {token}"}, **kwargs)

    install_tools(mcp, call)
    starlette = mcp.streamable_http_app(streamable_http_path="/mcp", json_response=True,
        stateless_http=True, transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))
    mcp._map_backend = backend
    return mcp, list(starlette.routes)


def bind_host_backend(mcp, app):
    mcp._map_backend["app"] = app


def run_stdio(api_url, token):
    if not token:
        raise ValueError("explicit map process credential required")
    mcp = MCPServer("earshot-maps", log_level="WARNING")

    async def call(method, path, **kwargs):
        async with httpx.AsyncClient(base_url=api_url, timeout=30) as client:
            return await _send(client, method, path, {"Authorization": f"Bearer {token}"}, **kwargs)

    install_tools(mcp, call)
    mcp.run(transport="stdio")
