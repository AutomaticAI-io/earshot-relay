"""Explicit operator consent envelopes, independent of authentication.

Only an operator-controlled process should hold a signing key. Services receive
public keys and verify the entire store-provided binding, including submission.
"""
from __future__ import annotations

import base64
import json

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey


def _payload(installation: str, map_name: str, binding: dict) -> bytes:
    return json.dumps(
        {"version": "earshot.map-consent.v1", "installation": installation,
         "map": map_name, "binding": binding},
        ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode("ascii")


def issue(private_key: Ed25519PrivateKey, installation: str, map_name: str, binding: dict) -> str:
    """Sign an operator-confirmed binding in an operator-only process.

    Calling this function does not establish the operator's confirmation: the
    issuing process must obtain that confirmation before signing. Never expose
    it to an agent or an HTTP/MCP service.
    """
    return base64.urlsafe_b64encode(private_key.sign(_payload(installation, map_name, binding))).decode("ascii")


def verifier(public_key: Ed25519PublicKey, map_name: str):
    """Build the trusted consent port for one configured map."""
    def verify(installation, binding, proof):
        if not isinstance(proof, str) or len(proof) != 88:
            return False
        try:
            signature = base64.b64decode(proof.encode("ascii"), altchars=b"-_", validate=True)
            public_key.verify(signature, _payload(installation, map_name, binding))
            return True
        except (ValueError, TypeError, UnicodeError, InvalidSignature):
            return False
    return verify
