"""Pairing routes have their own key proofs; never accept ordinary bearer fallback."""
from __future__ import annotations

import re

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from .api import check_workspace
from .compat import read_capped
from .control import ControlError, parse_contract
from .keys import ApiError
from .pairing import Pairing, VERSION, origin


def request_schema(action):
    properties = {
        "version": {"const": "speaker-test.v1" if action in ("send", "result", "report") else VERSION},
        "session": {"type": "string", "pattern": "^[A-Za-z0-9_-]{43}$"},
        "signing_key": {"type": "string", "pattern": "^[A-Za-z0-9_-]{43}$"},
        "encryption_key": {"type": "string", "pattern": "^[A-Za-z0-9_-]{43}$"},
        "signature": {"type": "string", "pattern": "^[A-Za-z0-9_-]{86}$"},
        "fingerprint": {"type": "string", "pattern": "^(?:[0-9a-f]{4}-){7}[0-9a-f]{4}$"},
        "device": {"type": "string", "pattern": "^[a-z0-9][a-z0-9_-]{0,63}$"},
        "enrollment": {"type": "string", "pattern": "^[A-Za-z0-9_-]{43}$"},
        "request_id": {"type": "string", "pattern": "^[0-9a-f]{32}$"},
        "status": {"enum": ["detected", "started", "finished", "skipped", "failed"]},
        "channel": {"type": "string", "pattern": "^[a-z0-9][a-z0-9_-]{0,31}$"},
    }
    fields = {"challenge": ["version", "session"],
              "claim": ["version", "session", "signing_key", "encryption_key", "signature"],
              "redeem": ["version", "session", "fingerprint", "signature"],
              "send": ["version", "device", "enrollment", "request_id", "signature"],
              "result": ["version", "device", "enrollment", "request_id", "signature"],
              "report": ["version", "device", "enrollment", "request_id", "status", "signature"]}[action]
    # `channel` is optional on send only (EARS-93): the signed follow choice of the phone.
    optional = ["channel"] if action == "send" else []
    return {"type": "object", "additionalProperties": False, "required": fields,
            "properties": {f: properties[f] for f in fields + optional}}


def validate_request(action, data):
    """Enforce the closed string-valued schemas shared with OpenAPI before dispatch."""
    schema = request_schema(action)
    if (not isinstance(data, dict) or not set(schema["required"]).issubset(data)
            or (not schema["additionalProperties"] and set(data) - schema["properties"].keys())):
        raise ControlError("invalid pairing request")
    for field, value in data.items():
        rule = schema["properties"][field]
        if "const" in rule and value != rule["const"]:
            raise ControlError("invalid pairing request")
        if "type" in rule and (rule["type"] != "string" or not isinstance(value, str)):
            raise ControlError("invalid pairing request")
        if "pattern" in rule and (not isinstance(value, str) or re.fullmatch(rule["pattern"], value) is None):
            raise ControlError("invalid pairing request")
        if "enum" in rule and value not in rule["enum"]:
            raise ControlError("invalid pairing request")


def wire_contract(action):
    return {"requestBody": {"required": True, "content": {"application/json": {"schema": request_schema(action)}}},
            "description": "Key-proof pairing protocol; no bearer fallback. See docs/device-pairing.md. "
                           "Requires the independently trusted configured HTTPS origin; redirects are forbidden."}


def install(app, relay):
    def dispatch(action, data):
        # Construction, lookup, schema/file checks and transactions all belong on
        # a worker: even an unknown ref can encounter a locked control database.
        pairing = Pairing(relay.control, initialize=False)
        if action in ("challenge", "claim", "redeem"):
            pairing.require_session(data["session"])
        else:
            pairing.require_device(data["device"], data["enrollment"])
        if action == "challenge":
            return pairing.discover(data["session"])
        if action == "claim":
            return pairing.claim(data["session"], data["signing_key"], data["encryption_key"], data["signature"])
        if action == "redeem":
            return pairing.redeem(data["session"], data["fingerprint"], data["signature"])
        if action == "report":
            return pairing.report(data["device"], data["enrollment"], data["request_id"], data["status"], data["signature"])
        if action == "send":
            return pairing.test(relay, data["device"], data["enrollment"], data["request_id"], data["signature"],
                                data.get("channel"))
        return pairing.result(relay, data["device"], data["enrollment"], data["request_id"], data["signature"])

    async def handle(request: Request, action: str):
        try:
            if relay.control is None or not relay.settings.public_url:
                raise ControlError("pairing unavailable")
            endpoint = origin(relay.settings.public_url)
            # Do not trust Forwarded/X-Forwarded-* headers. Terminate authenticated TLS here,
            # or use a separately reviewed TLS ingress that preserves a trusted ASGI https scope.
            if request.url.scheme != "https" or str(request.base_url).rstrip("/") != endpoint:
                raise ControlError("pairing requires the configured TLS origin")
            check_workspace(request, relay)
            if request.query_params or request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
                raise ControlError("invalid pairing request")
            data = parse_contract(await read_capped(request, 8192))
            validate_request(action, data)
            result = await run_in_threadpool(dispatch, action, data)
            return JSONResponse(result, headers={"Cache-Control": "no-store", "Pragma": "no-cache"})
        except (ControlError, OSError, ValueError, TypeError):
            raise ApiError(403, "pairing_refused", "pairing request refused") from None

    @app.post("/v1/pairing/challenge", tags=["pairing"], openapi_extra=wire_contract("challenge"))
    async def challenge(request: Request):
        return await handle(request, "challenge")

    @app.post("/v1/pairing/claim", tags=["pairing"], openapi_extra=wire_contract("claim"))
    async def claim(request: Request):
        return await handle(request, "claim")

    @app.post("/v1/pairing/redeem", tags=["pairing"], openapi_extra=wire_contract("redeem"))
    async def redeem(request: Request):
        return await handle(request, "redeem")

    @app.post("/v1/speaker-test/send", tags=["pairing"], openapi_extra=wire_contract("send"))
    async def send_test(request: Request):
        return await handle(request, "send")

    @app.post("/v1/speaker-test/report", tags=["pairing"], openapi_extra=wire_contract("report"))
    async def test_report(request: Request):
        return await handle(request, "report")

    @app.post("/v1/speaker-test/result", tags=["pairing"], openapi_extra=wire_contract("result"))
    async def test_result(request: Request):
        return await handle(request, "result")
