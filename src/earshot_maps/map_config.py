"""Explicit, single-installation map configuration. No ambient relay owner fallback."""
from __future__ import annotations

import hmac
import json
import os
import re
from pathlib import Path

from cryptography.hazmat.primitives import serialization

from .map_consent import verifier
from .map_service import MapService
from earshot_notify.store import RevisionStore

READ = frozenset({"active", "history", "reconcile"})
WRITE = frozenset({"propose", "reject", "approve", "undo"})
OPS = READ | WRITE | {"event", "journal"}
# Installation and map names are URL path segments on every transport; reject
# anything (slashes, dot segments, percent signs) that would not round-trip.
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")


class MapConfigError(ValueError):
    pass


def load_config(path: str | None = None, environ=None):
    e = os.environ if environ is None else environ
    path = path or e.get("EARSHOT_MAP_CONFIG")
    if not path:
        raise MapConfigError("EARSHOT_MAP_CONFIG is required")
    try:
        data = json.loads(Path(path).read_text())
        if not isinstance(data, dict) or set(data) != {"installation", "map", "database", "public_key", "principals"}:
            raise MapConfigError("invalid map configuration fields")
        for field in ("installation", "map", "database", "public_key"):
            if not isinstance(data[field], str) or not data[field]:
                raise MapConfigError(f"invalid {field}")
        for field in ("installation", "map"):
            if not IDENTIFIER.fullmatch(data[field]):
                raise MapConfigError(f"invalid {field}: use 1-128 of A-Z a-z 0-9 . _ - starting with a letter or digit")
        if not isinstance(data["principals"], list) or not data["principals"]:
            raise MapConfigError("principals required")
        values = []
        seen = set()
        for p in data["principals"]:
            if not isinstance(p, dict) or set(p) != {"name", "token_env", "operations"}:
                raise MapConfigError("invalid principal")
            if not isinstance(p["name"], str) or not p["name"] or p["name"] in seen:
                raise MapConfigError("duplicate principal")
            seen.add(p["name"])
            if not isinstance(p["token_env"], str) or not p["token_env"].startswith("EARSHOT_MAP_TOKEN_"):
                raise MapConfigError("token_env must name EARSHOT_MAP_TOKEN_* variable")
            token = e.get(p["token_env"])
            if not isinstance(token, str) or len(token) < 32 or len(token) > 512:
                raise MapConfigError(f"{p['token_env']} is unavailable")
            if not isinstance(p["operations"], list) or not p["operations"] or set(p["operations"]) - OPS:
                raise MapConfigError("invalid operations")
            values.append((token, frozenset(p["operations"])))
        if len({token for token, _ in values}) != len(values):
            raise MapConfigError("duplicate credential")
        public = serialization.load_pem_public_key(Path(data["public_key"]).read_bytes())
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        if not isinstance(public, Ed25519PublicKey):
            raise MapConfigError("Ed25519 public key required")
        return data, values, public
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
        if isinstance(exc, MapConfigError):
            raise
        raise MapConfigError("map configuration unavailable or invalid") from exc


def open_service(path: str | None = None, environ=None, *, sound_available=None, device_available=None):
    data, values, public = load_config(path, environ)
    def authorize(credential, installation, map_name, operation):
        if installation != data["installation"] or map_name != data["map"] or operation not in OPS:
            return False
        if not isinstance(credential, str):
            return False
        return any(hmac.compare_digest(credential, token) and operation in allowed for token, allowed in values)
    ports = {"verify_consent": verifier(public, data["map"])}
    if sound_available is not None:
        ports["sound_available"] = sound_available
    if device_available is not None:
        ports["device_available"] = device_available
    store = RevisionStore(data["database"], data["installation"], **ports)
    service = MapService(data["installation"], data["map"], store, authorize)
    def event_principal(credential):
        if not isinstance(credential, str):
            return None
        for principal, (token, operations) in zip(data["principals"], values):
            if hmac.compare_digest(credential, token) and "event" in operations:
                return principal["name"]
        return None
    service.event_principal = event_principal
    return service
