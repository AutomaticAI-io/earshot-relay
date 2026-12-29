"""Authenticated map HTTP routes; usable by a host without a relay."""
from __future__ import annotations

import json
import sqlite3
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi import Depends
from pydantic import BaseModel

from earshot_notify.event_http import bearer_scheme


class JournalDelivery(BaseModel):
    state: str
    evidence: str
    device_identity: str
    device_outcome: str


class JournalOccurrence(BaseModel):
    occurrence_id: str
    revision: int
    state: str
    disposition: str
    late_count: int
    delivery: JournalDelivery

from .map_config import WRITE
from .map_service import AccessDenied

LIMIT = 1048576
from earshot_notify.store import Corrupt, UnknownOutcome


def _token(request):
    value = request.headers.get("authorization", "")
    parts = value.split()
    return parts[1] if len(parts) == 2 and parts[0].lower() == "bearer" else None


def install(app: FastAPI, service, event_service=None):
    router = APIRouter(prefix="/v1/maps", tags=["maps"])

    def call(request, method, installation, map_name, *args):
        try:
            return getattr(service, method)(_token(request), installation, map_name, *args)
        except AccessDenied:
            raise HTTPException(403, "request not permitted") from None
        except Corrupt:
            raise HTTPException(503, "map store integrity failure") from None
        except (UnknownOutcome, OSError, sqlite3.Error):
            # No implication that a write failed or a revision is unchanged.
            if method == "submit":
                return {"installation": installation, "map": map_name,
                        "submission_id": args[0], "operation": args[1], "status": "unknown"}
            if method == "reconcile":
                return {"installation": installation, "map": map_name,
                        "submission_id": args[0], "status": "unknown"}
            raise HTTPException(503, "map store unavailable") from None
        except (ValueError, TypeError):
            raise HTTPException(400, "invalid map request") from None

    @router.get("/{installation}/{map_name}/occurrences/{occurrence_id}",
                response_model=JournalOccurrence, dependencies=[Depends(bearer_scheme)],
                description="Requires the map principal's explicit journal operation. Transport acceptance does not establish device playback.",
                responses={403: {"description": "Not authorized"}, 404: {"description": "Occurrence absent"},
                           503: {"description": "Journal unavailable"}})
    def journal(installation: str, map_name: str, occurrence_id: str, request: Request):
        # Authorize before opening the event store or revealing whether it exists.
        try:
            service._scope(_token(request), installation, map_name, "journal")
        except Exception:
            raise HTTPException(403, "request not permitted") from None
        import os
        from earshot_notify.admission import AdmissionError
        from earshot_notify.journal import occurrence
        try:
            if event_service is None:
                raise ValueError("event service unavailable")
            revisions = event_service.store.revisions
            if (revisions.installation != service.installation or
                    os.path.realpath(revisions.path) != os.path.realpath(service.store.path)):
                raise ValueError("store mismatch")
            result = occurrence(event_service.store, occurrence_id)
        except AdmissionError as exc:
            if exc.code == 'invalid':
                raise HTTPException(400, "invalid occurrence") from None
            raise HTTPException(503, "journal unavailable") from None
        except Exception:
            raise HTTPException(503, "journal unavailable") from None
        if result is None:
            raise HTTPException(404, "occurrence absent")
        return JSONResponse(result, headers={"Cache-Control": "no-store"})

    @router.get("/{installation}/{map_name}/active")
    def active(installation: str, map_name: str, request: Request):
        return call(request, "active", installation, map_name)

    @router.get("/{installation}/{map_name}/history")
    def history(installation: str, map_name: str, request: Request):
        return call(request, "history", installation, map_name)

    @router.get("/{installation}/{map_name}/submissions/{submission_id}")
    def reconcile(installation: str, map_name: str, submission_id: str, request: Request):
        return call(request, "reconcile", installation, map_name, submission_id)

    @router.post("/{installation}/{map_name}/submissions", openapi_extra={"requestBody": {
        "required": True, "content": {"application/json": {"schema": {
            "type": "object", "additionalProperties": False,
            "required": ["submission_id", "operation", "intent", "proof"],
            "properties": {
                "submission_id": {"type": "string"},
                "operation": {"type": "string", "enum": ["propose", "approve", "reject", "undo"]},
                "intent": {"type": "object", "description": "Exact operation intent from docs/notify-revisions.md"},
                "proof": {"type": ["string", "null"], "description": "Operator Ed25519 signature for approve/undo"},
            }}}}}})
    async def submit(installation: str, map_name: str, request: Request):
        # Authorize the scope before reading any body byte, then stream with a
        # hard cap: an unauthenticated client must not make us buffer anything.
        token = _token(request)
        if (installation != service.installation or map_name != service.map_name
                or not any(service.authorize(token, installation, map_name, op) is True for op in WRITE)):
            raise HTTPException(403, "request not permitted")
        declared = request.headers.get("content-length")
        if declared is not None:
            if not declared.isdigit():
                raise HTTPException(400, "invalid map request")
            if int(declared) > LIMIT:
                raise HTTPException(413, "map request too large")
        chunks, size = [], 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > LIMIT:
                raise HTTPException(413, "map request too large")
            chunks.append(chunk)
        raw = b"".join(chunks)
        try:
            def unique(pairs):
                out = {}
                for key, value in pairs:
                    if key in out:
                        raise ValueError("duplicate key")
                    out[key] = value
                return out
            body = json.loads(raw, object_pairs_hook=unique,
                              parse_constant=lambda _: (_ for _ in ()).throw(ValueError("invalid number")))
            if not isinstance(body, dict) or set(body) != {"submission_id", "operation", "intent", "proof"}:
                raise ValueError()
            if not isinstance(body["submission_id"], str) or not isinstance(body["operation"], str):
                raise ValueError()
        except (ValueError, UnicodeError, TypeError):
            raise HTTPException(400, "invalid map request") from None
        return call(request, "submit", installation, map_name, body["submission_id"],
                    body["operation"], body["intent"], body["proof"])

    app.include_router(router)


def host_app(service, event_service=None):
    from mcp.server.transport_security import TransportSecuritySettings
    from .map_mcp import build_host_mcp
    mcp, routes = build_host_mcp(None)

    @asynccontextmanager
    async def lifespan(_):
        async with mcp.session_manager.run():
            yield

    app = FastAPI(title="Earshot host map control", lifespan=lifespan)
    install(app, service, event_service)
    from earshot_notify.event_http import OPENAPI, RESPONSES, receive_event, bearer_scheme
    from fastapi import Depends

    @app.post("/events", status_code=202, openapi_extra=OPENAPI, responses=RESPONSES,
              dependencies=[Depends(bearer_scheme)])
    async def events(request: Request):
        try:
            principal = service.event_principal(_token(request))
        except Exception:
            principal = None
        return await receive_event(request, principal, event_service)

    @app.middleware("http")
    async def auth(request, next_call):
        token = _token(request)
        if token is None:
            return JSONResponse({"detail": "bearer credential required"}, status_code=401)
        # The route applies operation-specific authorization. MCP forwards this exact token.
        if request.url.path == "/mcp":
            from .map_mcp import current_map_token
            marker = current_map_token.set(token)
            try:
                return await next_call(request)
            finally:
                current_map_token.reset(marker)
        return await next_call(request)

    # Build the in-process MCP backend after the app exists.
    from .map_mcp import bind_host_backend
    bind_host_backend(mcp, app)
    app.router.routes.extend(routes)
    return app
