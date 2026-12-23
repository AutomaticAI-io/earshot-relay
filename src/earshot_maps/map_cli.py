"""Map control CLI. Host uses this installed package without starting a relay."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import sys
from pathlib import Path
from urllib.parse import quote

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .map_config import load_config, open_service
from .map_consent import _payload, issue
from earshot_notify.store import RevisionStore


EXIT_UNKNOWN = 3
# Raised before any request byte can reach the server: a definite non-send.
_UNSENT = (httpx.ConnectError, httpx.ConnectTimeout, httpx.UnsupportedProtocol, httpx.InvalidURL)


def _unknown(a, reason):
    """A submit whose response was lost may have committed: never report failure."""
    return {"installation": a.installation, "map": a.map, "submission_id": a.submission_id,
            "operation": a.operation, "status": "unknown", "detail": reason,
            "reconcile": ("earshot map reconcile --url " + a.url + " --token-env " + a.token_env
                          + " --installation " + a.installation + " --map " + a.map
                          + " --submission-id " + a.submission_id)}


RECEIPT_STATUSES = frozenset({"applied", "refused", "not-applied", "unknown"})


def _receipt(result, submission_id):
    return (isinstance(result, dict) and result.get("submission_id") == submission_id
            and result.get("status") in RECEIPT_STATUSES)


def _parser():
    p = argparse.ArgumentParser(prog="earshot map")
    sub = p.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="serve host map HTTP and MCP on loopback")
    serve.add_argument("--config", required=True)
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8766)
    init = sub.add_parser("init", help="exclusively create a configured empty map store")
    init.add_argument("--config", required=True)
    init.add_argument("--submission-id", required=True)
    init.add_argument("--author", required=True)
    init.add_argument("--reason", required=True)
    event_init = sub.add_parser("event-init", help="initialize admission in an existing map store")
    event_init.add_argument("--config", required=True)
    event_init.add_argument("--event-config", required=True)
    serve.add_argument("--event-config", help="optional installation-local event configuration")
    issue_p = sub.add_parser("issue", help="operator-only interactive Ed25519 consent signer")
    issue_p.add_argument("--installation", required=True)
    issue_p.add_argument("--map", required=True)
    issue_p.add_argument("--binding-file", required=True)
    for name in ("active", "history", "reconcile", "submit", "mcp"):
        sp = sub.add_parser(name)
        sp.add_argument("--url", default="http://127.0.0.1:8766")
        sp.add_argument("--token-env", required=True, help="name of explicit process bearer-token environment variable")
        if name != "mcp":
            sp.add_argument("--installation", required=True)
            sp.add_argument("--map", required=True)
        if name == "reconcile":
            sp.add_argument("--submission-id", required=True)
        if name == "submit":
            sp.add_argument("--submission-id", required=True)
            sp.add_argument("--operation", choices=("propose", "approve", "reject", "undo"), required=True)
            sp.add_argument("--intent-file", required=True)
            sp.add_argument("--proof-file")
    return p


def main(argv=None):
    a = _parser().parse_args(argv)
    try:
        if a.command == "init":
            data, _, _ = load_config(a.config)
            RevisionStore.create(data["database"], data["installation"], a.submission_id, a.author, a.reason)
            print(json.dumps({"installation": data["installation"], "map": data["map"],
                              "submission_id": a.submission_id, "status": "applied", "revision": 1}))
            return 0
        if a.command in ("serve", "event-init"):
            from earshot_notify.event_config import open_events
            service = open_service(a.config)
            events = open_events(a.event_config, revisions=service.store, initialize=a.command == "event-init") if a.event_config else None
            if a.command == "event-init":
                print(json.dumps({"status": "initialized"}))
                return 0
            from .map_api import host_app
            import uvicorn
            uvicorn.run(host_app(service, events), host=a.host, port=a.port)
            return 0
        if a.command == "issue":
            # This command must run in a distinct operator-controlled environment.
            # The service and agents receive only the public key and returned signature.
            raw = os.environ.get("EARSHOT_MAP_SIGNING_KEY_PEM")
            if not raw:
                raise ValueError("operator signing key unavailable")
            binding = json.loads(Path(a.binding_file).read_text())
            if not isinstance(binding, dict) or binding.get("operation") not in ("approve", "undo"):
                raise ValueError("invalid consent binding")
            payload = _payload(a.installation, a.map, binding)
            digest = hashlib.sha256(payload).hexdigest()[:16]
            print(payload.decode("ascii"), file=sys.stderr)
            if not sys.stdin.isatty() or input(f"Type APPROVE {digest} to sign this exact binding: ") != f"APPROVE {digest}":
                raise ValueError("explicit operator confirmation required")
            key = serialization.load_pem_private_key(raw.encode(), password=None)
            if not isinstance(key, Ed25519PrivateKey):
                raise ValueError("Ed25519 private key required")
            print(issue(key, a.installation, a.map, binding))
            return 0
        token = os.environ.get(a.token_env)
        if not token:
            raise ValueError("explicit process credential unavailable")
        if a.command == "mcp":
            from .map_mcp import run_stdio
            run_stdio(a.url, token)
            return 0
        path = "/v1/maps/" + quote(a.installation, safe="") + "/" + quote(a.map, safe="")
        method = "GET"
        payload = None
        if a.command in ("active", "history"):
            path += "/" + a.command
        elif a.command == "reconcile":
            path += "/submissions/" + quote(a.submission_id, safe="")
        else:
            path += "/submissions"
            method = "POST"
            payload = {"submission_id": a.submission_id, "operation": a.operation,
                       "intent": json.loads(Path(a.intent_file).read_text()),
                       "proof": Path(a.proof_file).read_text().strip() if a.proof_file else None}
        try:
            with httpx.Client(base_url=a.url, headers={"Authorization": f"Bearer {token}"}, timeout=30) as c:
                response = c.request(method, path, json=payload)
            result = response.json()
        except _UNSENT:
            raise
        except (httpx.HTTPError, ValueError):
            if method != "POST":
                raise
            # Sent (or possibly sent) and no usable answer: outcome unknown.
            print(json.dumps(_unknown(a, "response_lost"), ensure_ascii=False))
            return EXIT_UNKNOWN
        if method == "POST" and response.status_code >= 500:
            result = {**_unknown(a, "server_error"), "server": result}
        elif method == "POST" and response.status_code < 400 and not _receipt(result, a.submission_id):
            # A success code without a usable receipt proves nothing.
            result = _unknown(a, "response_unreadable")
        elif not isinstance(result, dict):
            result = {"status": "error", "detail": "unexpected response"}
        print(json.dumps(result, ensure_ascii=False))
        if response.status_code < 400 and result.get("status", "applied") == "applied":
            return 0
        return EXIT_UNKNOWN if isinstance(result, dict) and result.get("status") == "unknown" else 1
    except (OSError, ValueError, EOFError, httpx.HTTPError) as exc:
        print(f"earshot map: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
