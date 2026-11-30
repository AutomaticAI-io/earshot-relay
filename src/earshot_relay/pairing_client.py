"""Reference device exchange for pairing.v1 (not an Android integration)."""
from __future__ import annotations

import ssl

import httpx
from cryptography.hazmat.primitives.asymmetric import ed25519, x25519

from .control import ControlError
from .pairing import (VERSION, encode, fingerprint, open_envelope, origin, proof_bytes)


class PairingClient:
    def __init__(self, locator, *, trusted_origin, expected_workspace, expected_device, expected_channels,
                 signing_key=None, encryption_key=None, transport=None, ca_file=None):
        # trusted_origin/workspace/channel binding MUST come from independent owner configuration,
        # never from discovery, the locator itself or its advertised fingerprint.
        self.endpoint = origin(trusted_origin)
        if (not isinstance(locator, dict) or set(locator) != {"version", "endpoint", "session"}
                or locator["version"] != VERSION or locator["endpoint"] != self.endpoint):
            raise ControlError("untrusted pairing locator")
        self.locator = locator
        self.workspace = expected_workspace
        self.device = expected_device
        self.channels = expected_channels
        self.signing_key = signing_key or ed25519.Ed25519PrivateKey.generate()
        self.encryption_key = encryption_key or x25519.X25519PrivateKey.generate()
        # Do not let SSLKEYLOGFILE disclose enrollment TLS sessions.
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        if ca_file:
            context.load_verify_locations(cafile=ca_file)
        else:
            context.load_default_certs()
        self.http = httpx.Client(base_url=self.endpoint, verify=context, trust_env=False,
                                 follow_redirects=False, timeout=15, transport=transport)
        self.transcript = None

    def close(self):
        self.http.close()

    def _post(self, action, **body):
        response = self.http.post("/v1/pairing/" + action,
                                  json={"version": VERSION, "session": self.locator["session"], **body})
        if response.status_code != 200 or response.headers.get("location"):
            raise ControlError("pairing exchange refused")
        return response.json()

    def claim(self):
        base = self._post("challenge")
        fields = {"version", "session", "endpoint", "workspace", "device", "channels", "challenge", "created_at", "expires_at"}
        if (not isinstance(base, dict) or set(base) != fields or base["version"] != VERSION
                or base["session"] != self.locator["session"] or base["endpoint"] != self.endpoint
                or base["workspace"] != self.workspace or base["device"] != self.device
                or base["channels"] != self.channels or base["expires_at"] - base["created_at"] != 300):
            raise ControlError("pairing binding mismatch")
        transcript = dict(base, signing_key=encode(self.signing_key.public_key().public_bytes_raw()),
                          encryption_key=encode(self.encryption_key.public_key().public_bytes_raw()))
        reply = self._post("claim", signing_key=transcript["signing_key"], encryption_key=transcript["encryption_key"],
                           signature=encode(self.signing_key.sign(proof_bytes("claim", transcript))))
        own_fingerprint = fingerprint(transcript)
        if reply != {"transcript": transcript, "fingerprint": own_fingerprint}:
            raise ControlError("pairing transcript mismatch")
        self.transcript = transcript
        return own_fingerprint

    def redeem(self, *, compared_owner_fingerprint):
        if self.transcript is None or compared_owner_fingerprint != fingerprint(self.transcript):
            raise ControlError("transcript comparison failed")
        envelope = self._post("redeem", fingerprint=compared_owner_fingerprint,
                              signature=encode(self.signing_key.sign(proof_bytes("redeem", self.transcript))))
        return open_envelope(self.encryption_key, self.transcript, envelope)
