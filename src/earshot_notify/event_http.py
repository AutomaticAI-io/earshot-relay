"""ASGI event ingress shared by the independently configured host and relay."""
from __future__ import annotations

import anyio
from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.requests import ClientDisconnect

from .admission import EVENT_BYTES
from fastapi.security import HTTPBearer
bearer_scheme = HTTPBearer(auto_error=False, scheme_name="EventBearer")
from .event_door import MEDIA_TYPE, admit_event, check_media


async def receive_event(request: Request, principal, service):
    def reply(status, code):
        return JSONResponse({"code": code}, status_code=status, headers={"Connection": "close"})
    if principal is None:
        return reply(401, "unauthorized")
    if service is None:
        return reply(503, "temporarily_unavailable")
    bad_media = check_media(request.headers.getlist("content-type"))
    if bad_media:
        return reply(bad_media.status, bad_media.code)
    lengths = request.headers.getlist("content-length")
    transfers = request.headers.getlist("transfer-encoding")
    if len(lengths) > 1 or len(transfers) > 1 or (lengths and transfers):
        return reply(400, "invalid")
    declared = None
    if lengths:
        value = lengths[0]
        if not value.isascii() or not value.isdigit() or len(value) > 10:
            return reply(400, "invalid")
        declared = int(value)
        if declared > EVENT_BYTES:
            return reply(413, "too_large")
    elif transfers:
        if transfers[0].strip().lower() != "chunked":
            return reply(400, "invalid")
    else:
        return reply(411, "invalid")
    chunks = []
    size = 0
    try:
        with anyio.fail_after(5):
            async for chunk in request.stream():
                size += len(chunk)
                if size > EVENT_BYTES:
                    return reply(413, "too_large")
                chunks.append(chunk)
    except (TimeoutError, ClientDisconnect, OSError):
        return reply(400, "invalid")
    if declared is not None and declared != size:
        return reply(400, "invalid")
    result = await anyio.to_thread.run_sync(admit_event, b"".join(chunks), principal, service.authorize, service.store)
    return reply(result.status, result.code)


OPENAPI = {"requestBody": {"required": True, "content": {MEDIA_TYPE: {"schema": {
    "type": "object", "required": ["id", "source", "type", "time", "subject", "correlationid", "data"]}}}}}
RESPONSES = {code: {"description": description} for code, description in {
    202: "Durably admitted or equivalent retry; not delivery", 400: "Invalid",
    401: "Missing or invalid credential", 403: "Source not authorized", 409: "Conflict",
    411: "Length required", 413: "Too large", 415: "Unsupported media or version",
    503: "Backpressure or temporarily unavailable"}.items()}
