"""Closed, capped HTTPS device-beacon routes with enrolled key proof only."""
from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from .api import check_workspace
from .compat import read_capped
from .control import ControlError, parse_contract
from .device_beacons import (DISCONNECT_PATH, IDENTITY_FIELDS, MAX_BODY_BYTES, OPTIONAL_FIELDS,
                             PATH, REPORT_FIELDS, TIMESTAMP, VERSION, ReceiptConflict)
from .keys import ApiError

NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}


def request_schema(*, disconnect=False):
    props = {
        "version": {"type": "string", "const": VERSION},
        "workspace": {"type": "object", "additionalProperties": False,
                      "required": ["id", "endpoint", "bucket", "region"], "properties": {
                          k: {"type": "string", "minLength": 1, "maxLength": 512, "pattern": "^[ -~]+$"}
                          for k in ("id", "endpoint", "bucket", "region")}},
        "device": {"type": "string", "pattern": "^[a-z0-9][a-z0-9_-]{0,63}$"},
        "enrollment": {"type": "string", "pattern": "^[A-Za-z0-9_-]{43}$"},
        "fingerprint": {"type": "string", "pattern": "^(?:[0-9a-f]{4}-){7}[0-9a-f]{4}$"},
        "route": {"type": "string", "minLength": 1, "maxLength": 2048, "pattern": "^[ -~]+$"},
        "signature": {"type": "string", "pattern": "^[A-Za-z0-9_-]{86}$"},
        "receipt_id": {"type": "string", "pattern": "^[0-9a-f]{32}$"},
        "channel": {"type": "string", "pattern": "^[a-z0-9][a-z0-9_-]{0,31}$"},
        "key": {"type": "string", "minLength": 1, "maxLength": 512, "pattern": "^[ -~]+$"},
        "last_modified": {"type": "string", "format": "date-time", "pattern": "^" + TIMESTAMP.pattern + "$", "description": "Exact listing generation; UTC millisecond timestamp in [2000,2100)."},
        "at": {"type": "string", "format": "date-time", "pattern": "^" + TIMESTAMP.pattern + "$", "description": "Original report time; UTC millisecond timestamp in [2000,2100)."},
        "phase": {"type": "string", "enum": ["detected", "started", "finished", "failed", "missed"]},
        "app_version": {"type": "string", "minLength": 1, "maxLength": 80, "pattern": "^[ -~]+$"},
        "error": {"type": "string", "minLength": 1, "maxLength": 300, "pattern": "^[ -~]+$"},
        "clock_skew_ms": {"type": "integer", "minimum": -86_400_000, "maximum": 86_400_000},
    }
    required = (IDENTITY_FIELDS if disconnect else REPORT_FIELDS) | {"signature"}
    fields = required if disconnect else required | OPTIONAL_FIELDS
    return {"type": "object", "additionalProperties": False, "required": sorted(required),
            "properties": {k: props[k] for k in sorted(fields)}}


def wire_contract(*, disconnect=False):
    request = request_schema(disconnect=disconnect)
    if disconnect:
        response = {"type": "object", "additionalProperties": False,
                    "required": ["version", "device", "disconnected"], "properties": {
                        "version": {"type": "string", "const": VERSION},
                        "device": request["properties"]["device"], "disconnected": {"type": "boolean", "const": True}}}
    else:
        fields = ["version", "receipt_id", "device", "channel", "key", "last_modified", "phase"]
        response = {"type": "object", "additionalProperties": False, "required": fields,
                    "properties": {k: request["properties"][k] for k in fields}}
    return {"requestBody": {"required": True, "content": {"application/json": {"schema": request}}},
            "responses": {"200": {"description": "Durably accepted; identical retry returns the original acknowledgment. "
                                                  "Uncompressed JSON acknowledgment, at most 8192 raw bytes; "
                                                  "Content-Encoding absent or identity only; clients request Accept-Encoding: identity.",
                                   "content": {"application/json": {"schema": response}}},
                          "403": {"description": "device_beacon_refused; no enrolled proof/binding or capability inactive."},
                          "409": {"description": "device_beacon_conflict; identity reuse or non-monotonic progress."},
                          "413": {"description": "too_large; body exceeds 8192 bytes, declared or streamed."}},
            "description": "device-beacon.v1: direct authenticated TLS at the configured canonical origin; no bearer fallback. "
                           "Unavailable for noncanonical legacy public URLs without preventing ordinary relay startup. "
                           "Closed JSON, maximum 8192 bytes. See docs/device-pairing.md for exact signing bytes and generations."}


def install(app, relay):
    async def handle(request, *, disconnect=False):
        try:
            if relay.device_beacons is None:
                raise ControlError("device receipts unavailable")
            endpoint = relay.device_beacons.endpoint
            if request.url.scheme != "https" or str(request.base_url).rstrip("/") != endpoint:
                raise ControlError("configured TLS origin required")
            try:
                check_workspace(request, relay)
            except ApiError:
                raise ControlError("workspace mismatch") from None
            if request.query_params or request.headers.get("content-type", "").split(";", 1)[0].strip() != "application/json":
                raise ControlError("invalid device beacon")
            data = parse_contract(await read_capped(request, MAX_BODY_BYTES))
            fn = relay.device_beacons.disconnect if disconnect else relay.device_beacons.record_report
            result = await run_in_threadpool(fn, data)
            if not disconnect:
                relay.signal.notify()
            return JSONResponse(result, headers=NO_STORE)
        except ReceiptConflict:
            return JSONResponse({"error": {"code": "device_beacon_conflict", "message": "device receipt conflicts with recorded progress"}},
                                status_code=409, headers=NO_STORE)
        except (ControlError, OSError, ValueError, TypeError):
            return JSONResponse({"error": {"code": "device_beacon_refused", "message": "device receipt refused"}},
                                status_code=403, headers=NO_STORE)
        except ApiError as exc:
            if exc.status != 413:
                raise
            return JSONResponse({"error": {"code": exc.code, "message": exc.message}}, status_code=413, headers=NO_STORE)

    @app.post(PATH, tags=["pairing"], openapi_extra=wire_contract())
    async def report(request: Request):
        return await handle(request)

    @app.post(DISCONNECT_PATH, tags=["pairing"], openapi_extra=wire_contract(disconnect=True))
    async def disconnect(request: Request):
        return await handle(request, disconnect=True)
