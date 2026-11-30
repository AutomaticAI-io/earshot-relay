"""Real HTTPS reference API for any pairing.v1 enrolled client's receipt outbox."""
from __future__ import annotations

import ssl

import httpx

from .control import ControlError, parse_contract
from .device_beacons import (DISCONNECT_PATH, MAX_BODY_BYTES, PATH, VERSION, proof_bytes,
                             response_for, validate)
from .pairing import canonical, encode, fingerprint, origin


class DeviceBeaconRefused(ControlError):
    def __init__(self, status_code):
        super().__init__("device receipt refused")
        self.status_code = status_code


class DeviceBeaconClient:
    """Retain prepared bodies in a protected durable outbox; never generate a new ID on retry.

    transcript + signing_key must be restored from the protected enrollment, NOT discovery.
    Network errors/5xx are retryable. This class never falls back to bearer or reader credentials.
    Call on the outbox worker only, not the playback path.
    """

    def __init__(self, transcript, signing_key, *, trusted_origin,
                 ca_file=None, transport=None, timeout: float = 5.0):
        if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or not 0 < timeout <= 15:
            raise ControlError("receipt timeout must be within 15 seconds")
        self.endpoint = origin(trusted_origin)
        if (not isinstance(transcript, dict) or transcript.get("endpoint") != self.endpoint
                or transcript.get("signing_key") != encode(signing_key.public_key().public_bytes_raw())):
            raise ControlError("enrollment binding mismatch")
        self.identity = {"version": VERSION, "workspace": transcript["workspace"], "device": transcript["device"],
                         "enrollment": transcript["session"], "fingerprint": fingerprint(transcript)}
        self.signing_key = signing_key
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        if ca_file:
            context.load_verify_locations(cafile=ca_file)
        else:
            context.load_default_certs()
        self.http = httpx.Client(base_url=self.endpoint, verify=context, trust_env=False,
                                 follow_redirects=False, timeout=timeout, transport=transport)

    def close(self):
        self.http.close()

    def prepare(self, *, receipt_id, channel, key, last_modified, phase, at, app_version, error=None, clock_skew_ms=None):
        """Return the complete signed immutable request for durable serialization before sending."""
        data = self.identity | {"route": self.endpoint + PATH, "receipt_id": receipt_id, "channel": channel,
                                "key": key, "last_modified": last_modified, "phase": phase, "at": at,
                                "app_version": app_version}
        if error is not None:
            data["error"] = error
        if clock_skew_ms is not None:
            data["clock_skew_ms"] = clock_skew_ms
        validate(data)
        data["signature"] = encode(self.signing_key.sign(proof_bytes(data)))
        if len(canonical(data)) > MAX_BODY_BYTES:
            raise ControlError("device receipt too large")
        return data

    def _post(self, data, *, disconnect=False):
        validate(data, disconnect=disconnect)
        path = DISCONNECT_PATH if disconnect else PATH
        if any(data.get(k) != v for k, v in self.identity.items()) or data["route"] != self.endpoint + path:
            raise ControlError("receipt binding mismatch")
        raw = canonical(data)
        if len(raw) > MAX_BODY_BYTES:
            raise ControlError("device receipt too large")
        with self.http.stream("POST", path, content=raw,
                              headers={"Content-Type": "application/json", "Accept-Encoding": "identity"}) as response:
            if response.status_code >= 500:
                response.raise_for_status()
            if response.status_code != 200 or response.headers.get("location"):
                raise DeviceBeaconRefused(response.status_code)
            # HTTPX iter_bytes decodes before yielding; enforce the wire cap without a decoder.
            if response.headers.get("content-encoding", "identity").strip().lower() != "identity":
                raise ControlError("encoded receipt acknowledgment refused")
            chunks, length = [], 0
            for chunk in response.iter_raw(chunk_size=1024):
                length += len(chunk)
                if length > MAX_BODY_BYTES:
                    raise ControlError("invalid receipt acknowledgment")
                chunks.append(chunk)
            result = parse_contract(b"".join(chunks))
        expected = {"version": VERSION, "device": data["device"], "disconnected": True} if disconnect else response_for(data)
        if not isinstance(result, dict) or result != expected or (disconnect and type(result.get("disconnected")) is not bool):
            raise ControlError("receipt acknowledgment mismatch")
        return result

    def post(self, prepared):
        """POST a restored/previously prepared body; 403/409/413 are permanent, never shared-token fallback."""
        return self._post(prepared)

    def report(self, **receipt):
        """One convenience attempt; durable clients should persist prepare() then use post()."""
        return self.post(self.prepare(**receipt))

    def disconnect(self):
        """Permanently stop this enrollment's ordinary receipt capability; retry identical proof after loss."""
        data = self.identity | {"route": self.endpoint + DISCONNECT_PATH}
        validate(data, disconnect=True)
        data["signature"] = encode(self.signing_key.sign(proof_bytes(data, disconnect=True)))
        return self._post(data, disconnect=True)
