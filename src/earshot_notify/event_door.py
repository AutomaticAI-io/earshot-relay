"""Transport-independent event ingress primitives.

Authentication and HTTP framing remain the responsibility of each transport.
This module never starts a service or enables delivery.
"""
from __future__ import annotations

from dataclasses import dataclass

from earshot_notify.admission import AdmissionError, EVENT_BYTES
from earshot_notify.errors import ContractError
from earshot_notify.event import parse_event

MEDIA_TYPE = "application/vnd.earshot.event.v1+json"


@dataclass(frozen=True)
class DoorResult:
    status: int
    code: str


def check_media(values):
    """Only the unparameterized v1 media type is implemented."""
    if len(values) != 1 or values[0].strip().lower() != MEDIA_TYPE:
        return DoorResult(415, "unsupported")
    return None


def admit_event(body, principal, authorize_source, store):
    """Authorize the parsed source before passing the original bytes to admission.

    `principal` must be produced by the calling transport's authentication
    boundary. Policy checks must return singleton True; exceptions fail closed.
    The response contains no payload, identifier, or exception text.
    """
    if principal is None:
        return DoorResult(401, "unauthorized")
    if not isinstance(body, bytes):
        return DoorResult(400, "invalid")
    if len(body) > EVENT_BYTES:
        return DoorResult(413, "too_large")
    try:
        event = parse_event(body)
    except ContractError as exc:
        if exc.code == "unsupported_version":
            return DoorResult(415, "unsupported")
        return DoorResult(400, "invalid")
    except Exception:
        return DoorResult(400, "invalid")
    try:
        if authorize_source(principal, event.source) is not True:
            return DoorResult(403, "forbidden")
    except Exception:
        return DoorResult(503, "temporarily_unavailable")
    try:
        result = store.admit(body, kind="raw", provenance="http")
    except AdmissionError as exc:
        code = exc.code
        if code == "invalid":
            return DoorResult(400, "invalid")
        if code == "unsupported":
            return DoorResult(415, "unsupported")
        if code == "too_large":
            return DoorResult(413, "too_large")
        if code == "conflict":
            return DoorResult(409, "conflict")
        if code in ("backpressure", "capacity_repair_required"):
            return DoorResult(503, "backpressure")
        return DoorResult(503, "temporarily_unavailable")
    except Exception:
        return DoorResult(503, "temporarily_unavailable")
    if not isinstance(result, dict) or result.get("status") not in ("admitted", "retry"):
        return DoorResult(503, "temporarily_unavailable")
    return DoorResult(202, result["status"])
