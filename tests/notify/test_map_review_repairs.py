"""Regression tests for the EARS-147 post-landing independent review."""
import asyncio
import json

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from earshot_maps import map_cli, map_mcp
from earshot_maps.map_api import host_app
from earshot_maps.map_config import MapConfigError, load_config
from earshot_relay import cli as relay_cli
from earshot_relay.config import ConfigError

from tests.notify.test_map_entrances import READER, WRITER, configured, path, proposal


def test_invalid_retry_of_applied_id_reports_its_receipt(tmp_path):
    service, _, _ = configured(tmp_path, "receipt-a")
    applied = service.submit(WRITER, "receipt-a", "main", "id1", "propose", proposal())
    assert applied["status"] == "applied" and applied["revision"] == 2
    retry = service.submit(WRITER, "receipt-a", "main", "id1", "propose", {"bad": True})
    assert retry["status"] == "applied" and retry["revision"] == 2
    assert retry["request_error"] == "invalid_intent"
    assert service.reconcile(WRITER, "receipt-a", "main", "id1")["status"] == "applied"
    # A fresh ID with a malformed intent is a definite refusal; nothing reserved.
    fresh = service.submit(WRITER, "receipt-a", "main", "id2", "propose", {"bad": True})
    assert fresh["status"] == "refused" and fresh["detail"] == "invalid_intent"
    assert service.reconcile(WRITER, "receipt-a", "main", "id2")["status"] == "unknown"


@pytest.mark.parametrize("field,value", [("installation", "one/two"), ("installation", ".."),
                                         ("map", "."), ("map", "a%2Fb"), ("map", "-lead"), ("installation", "x" * 129)])
def test_unroutable_identifiers_are_refused_at_load(tmp_path, field, value):
    _, _, _ = configured(tmp_path, "ok-id")
    conf = tmp_path / "map.json"
    data = json.loads(conf.read_text())
    data[field] = value
    conf.write_text(json.dumps(data))
    env = {"EARSHOT_MAP_TOKEN_AGENT": WRITER, "EARSHOT_MAP_TOKEN_READER": READER}
    with pytest.raises(MapConfigError, match=f"invalid {field}"):
        load_config(str(conf), env)


def _post(app, token, chunks, *, content_length=None):
    """Drive the ASGI app directly and count body chunks it actually consumed."""
    consumed = []
    sent = []
    queue = list(chunks)

    async def receive():
        if not queue:
            return {"type": "http.request", "body": b"", "more_body": False}
        chunk = queue.pop(0)
        consumed.append(len(chunk))
        return {"type": "http.request", "body": chunk, "more_body": bool(queue)}

    async def send(message):
        sent.append(message)

    headers = [(b"content-type", b"application/json")]
    if token:
        headers.append((b"authorization", b"Bearer " + token.encode()))
    if content_length is not None:
        headers.append((b"content-length", str(content_length).encode()))
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
             "scheme": "http", "path": path("stream-a") + "/submissions", "raw_path": b"",
             "query_string": b"", "headers": headers, "client": ("127.0.0.1", 1), "server": ("127.0.0.1", 80)}
    asyncio.run(app(scope, receive, send))
    status = next(m["status"] for m in sent if m["type"] == "http.response.start")
    return status, sum(consumed)


def test_unauthorized_streamed_body_is_not_buffered(tmp_path):
    service, _, _ = configured(tmp_path, "stream-a")
    app = host_app(service)
    big = [b"x" * 65536] * 64  # 4 MiB, chunked
    for token in ("x" * 40, READER):
        status, consumed = _post(app, token, big)
        assert status == 403 and consumed == 0
    status, consumed = _post(app, WRITER, big)
    assert status == 413 and consumed <= 1048576 + 65536
    status, consumed = _post(app, WRITER, big, content_length=4 * 1048576)
    assert status == 413 and consumed == 0
    # An authorized request that fits still works.
    body = json.dumps({"submission_id": "fits", "operation": "propose", "intent": proposal(), "proof": None}).encode()
    status, _ = _post(app, WRITER, [body[:10], body[10:]])
    assert status == 200
    assert service.reconcile(WRITER, "stream-a", "main", "fits")["status"] == "applied"


def _cli_submit(tmp_path, monkeypatch, capsys, error):
    intent = tmp_path / "intent.json"
    intent.write_text(json.dumps(proposal()))
    monkeypatch.setenv("EARSHOT_MAP_TOKEN_AGENT", WRITER)

    def request(self, *args, **kwargs):
        raise error

    monkeypatch.setattr(httpx.Client, "request", request)
    code = map_cli.main(["submit", "--url", "http://127.0.0.1:9", "--token-env", "EARSHOT_MAP_TOKEN_AGENT",
                         "--installation", "cli-a", "--map", "main", "--submission-id", "lost-id",
                         "--operation", "propose", "--intent-file", str(intent)])
    return code, capsys.readouterr()


def test_cli_lost_submit_response_is_unknown_with_reconcile_guidance(tmp_path, monkeypatch, capsys):
    code, out = _cli_submit(tmp_path, monkeypatch, capsys,
                            httpx.RemoteProtocolError("Server disconnected without sending a response."))
    assert code == map_cli.EXIT_UNKNOWN
    result = json.loads(out.out)
    assert result["status"] == "unknown" and result["submission_id"] == "lost-id"
    assert "reconcile" in result["reconcile"] and "--submission-id lost-id" in result["reconcile"]


def test_cli_unsent_submit_is_a_definite_error(tmp_path, monkeypatch, capsys):
    code, out = _cli_submit(tmp_path, monkeypatch, capsys, httpx.ConnectError("refused"))
    assert code == 1 and out.out == "" and "ConnectError" in out.err


@pytest.mark.parametrize("method,error,expected", [
    ("POST", httpx.RemoteProtocolError("lost"), "ambiguous"),
    ("POST", httpx.ReadTimeout("slow"), "ambiguous"),
    ("POST", httpx.ConnectError("refused"), "tool"),
    ("GET", httpx.RemoteProtocolError("lost"), "tool"),
])
def test_mcp_transport_failures_distinguish_unknown_from_unsent(method, error, expected):
    def handler(request):
        raise error

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://x") as client:
            await map_mcp._send(client, method, "/p", {})

    exc = map_mcp._Ambiguous if expected == "ambiguous" else ToolError
    with pytest.raises(exc):
        asyncio.run(go())


def test_mcp_server_error_on_submit_is_unknown():
    async def go():
        transport = httpx.MockTransport(lambda r: httpx.Response(503, text="down"))
        async with httpx.AsyncClient(transport=transport, base_url="http://x") as client:
            await map_mcp._send(client, "POST", "/p", {})

    with pytest.raises(map_mcp._Ambiguous):
        asyncio.run(go())


@pytest.mark.parametrize("explicit", ["   ", "file-empty"])
def test_map_stdio_never_falls_back_to_owner_token(tmp_path, monkeypatch, explicit):
    monkeypatch.setenv("EARSHOT_MAP_CONFIG", str(tmp_path / "map.json"))
    monkeypatch.setenv("EARSHOT_RELAY_TOKEN", "o" * 40)
    monkeypatch.delenv("EARSHOT_API_TOKEN", raising=False)
    monkeypatch.delenv("EARSHOT_API_TOKEN_FILE", raising=False)
    if explicit == "file-empty":
        empty = tmp_path / "token"
        empty.write_text("\n")
        monkeypatch.setenv("EARSHOT_API_TOKEN_FILE", str(empty))
    else:
        monkeypatch.setenv("EARSHOT_API_TOKEN", explicit)
    seen = []
    monkeypatch.setattr("earshot_relay.mcp_server.run_stdio", lambda url, token: seen.append(token))
    with pytest.raises(ConfigError):
        relay_cli.cmd_mcp(None)
    assert seen == []


def test_map_stdio_uses_the_explicit_token(tmp_path, monkeypatch):
    monkeypatch.setenv("EARSHOT_MAP_CONFIG", str(tmp_path / "map.json"))
    monkeypatch.setenv("EARSHOT_RELAY_TOKEN", "o" * 40)
    monkeypatch.setenv("EARSHOT_API_TOKEN", "e" * 40)
    monkeypatch.delenv("EARSHOT_API_TOKEN_FILE", raising=False)
    seen = []
    monkeypatch.setattr("earshot_relay.mcp_server.run_stdio", lambda url, token: seen.append(token))
    relay_cli.cmd_mcp(None)
    assert seen == ["e" * 40]


# ---- round two (independent re-review of the first fix) ----

def _relay_map_submit(handler):
    from earshot_relay.mcp_server import Backend, build_mcp

    async def go():
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://x",
                                   headers={"Authorization": "Bearer " + WRITER})
        mcp = build_mcp(Backend(client), alarm_allowed=False, map_enabled=True)
        result = await mcp.call_tool("map_submit", {"installation": "a", "map_name": "main",
                                                    "submission_id": "s", "operation": "propose",
                                                    "intent": {}})
        await client.aclose()
        return json.loads(result.content[0].text)

    return asyncio.run(go())


@pytest.mark.parametrize("handler", [
    lambda r: httpx.Response(503, text="down"),
    lambda r: (_ for _ in ()).throw(httpx.RemoteProtocolError("lost")),
    lambda r: httpx.Response(200, json={}),
    lambda r: httpx.Response(200, json=[]),
])
def test_relay_mcp_ambiguous_or_unusable_submit_is_unknown(handler):
    result = _relay_map_submit(handler)
    assert result["status"] == "unknown" and result["submission_id"] == "s"


def test_reused_id_receipt_is_not_attributed_to_the_new_operation(tmp_path):
    service, _, _ = configured(tmp_path, "attr-a")
    assert service.submit(WRITER, "attr-a", "main", "same", "propose", proposal())["status"] == "applied"
    retry = service.submit(WRITER, "attr-a", "main", "same", "approve", {"bad": True})
    assert retry["status"] == "applied" and retry["revision"] == 2
    assert "operation" not in retry and retry["request_operation"] == "approve"


def test_receipt_evidence_needs_reconcile_permission(tmp_path):
    from earshot_maps.map_service import MapService
    service, _, _ = configured(tmp_path, "perm-a")
    assert service.submit(WRITER, "perm-a", "main", "held", "propose", proposal())["status"] == "applied"
    proposer = "p" * 40
    limited = MapService("perm-a", "main", service.store,
                         lambda cred, inst, m, op: cred == proposer and op == "propose")
    retry = limited.submit(proposer, "perm-a", "main", "held", "propose", {"bad": True})
    assert retry["status"] == "unknown" and "revision" not in retry


@pytest.mark.parametrize("payload", [{}, [], None, "ok", {"status": "applied"}])
def test_cli_success_code_without_receipt_is_unknown(tmp_path, monkeypatch, capsys, payload):
    intent = tmp_path / "intent.json"
    intent.write_text(json.dumps(proposal()))
    monkeypatch.setenv("EARSHOT_MAP_TOKEN_AGENT", WRITER)
    monkeypatch.setattr(httpx.Client, "request",
                        lambda self, method, url, **kw: httpx.Response(200, json=payload, request=httpx.Request(method, "http://x" + url)))
    code = map_cli.main(["submit", "--url", "http://127.0.0.1:9", "--token-env", "EARSHOT_MAP_TOKEN_AGENT",
                         "--installation", "cli-a", "--map", "main", "--submission-id", "rid",
                         "--operation", "propose", "--intent-file", str(intent)])
    assert code == map_cli.EXIT_UNKNOWN
    assert json.loads(capsys.readouterr().out)["status"] == "unknown"
