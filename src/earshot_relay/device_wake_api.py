"""Protected wake registration route."""
from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from .api import check_workspace
from .compat import read_capped
from .control import ControlError, parse_contract
from .device_beacon_api import request_schema as beacon_schema
from .device_wake import PATH, VERSION, validate
from .keys import ApiError


def wire_contract():
    base = beacon_schema(disconnect=True)
    props = base["properties"] | {
        "version": {"type": "string", "const": VERSION},
        "endpoint": {"type": ["string", "null"], "maxLength": 2048, "description": "HTTPS push URL or null to remove."},
        "sequence": {"type": "integer", "minimum": 1, "maximum": 9223372036854775807},
        "channels": {"type": "array", "maxItems": 128, "uniqueItems": True,
                     "items": {"type": "string", "pattern": "^[a-z0-9][a-z0-9_-]{0,31}$"},
                     "description": "Omitted means all public writes; empty means none."},
    }
    schema = {"type": "object", "additionalProperties": False,
              "required": sorted(set(base["required"]) | {"endpoint", "sequence"}), "properties": props}
    return {"requestBody": {"required": True, "content": {"application/json": {"schema": schema}}},
            "description": "Enrolled-key proof only; direct configured HTTPS origin. See docs/device-wake.md for signing and replay rules.",
            "responses": {"200": {"description": "Registration committed; not proof of hint delivery."},
                          "403": {"description": "Wake request refused."}, "413": {"description": "Body exceeds 8192 bytes."}}}


def install(app, relay):
    @app.post(PATH, tags=["pairing"], openapi_extra=wire_contract())
    async def register(request: Request):
        headers = {"Cache-Control": "no-store", "Pragma": "no-cache"}
        try:
            registry = relay.device_wake
            if registry is None or request.url.scheme != "https" or str(request.base_url).rstrip("/") != registry.endpoint:
                raise ControlError("wake unavailable")
            check_workspace(request, relay)
            if request.query_params or request.headers.get("content-type", "").split(";", 1)[0].strip() != "application/json":
                raise ControlError("invalid wake request")
            data = parse_contract(await read_capped(request, 8192))
            validate(data)
            result = await run_in_threadpool(registry.register, data)
            return JSONResponse(result, headers=headers)
        except ApiError as exc:
            if exc.status == 413:
                return JSONResponse({"error": {"code": exc.code, "message": exc.message}}, status_code=413, headers=headers)
            return JSONResponse({"error": {"code": "device_wake_refused", "message": "device wake request refused"}}, status_code=403, headers=headers)
        except (ControlError, OSError, ValueError, TypeError):
            return JSONResponse({"error": {"code": "device_wake_refused", "message": "device wake request refused"}}, status_code=403, headers=headers)
