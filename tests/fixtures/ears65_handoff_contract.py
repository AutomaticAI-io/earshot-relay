"""Exact read-only EARS-65 producer contract excerpts for interoperability tests.

Source commit: 48bd3abf31308cb83d92af70d37f2ce23e6eb624
Source path: tools/provision/minio_setup.py
Only endpoint_url and expected_handoffs are copied, byte-for-byte; no provider
administration code is imported or executed. Regenerate only when that versioned
producer contract changes deliberately. These fixture values never contact S3.
"""
from urllib.parse import urlsplit


class Refusal(Exception):
    pass


def endpoint_url(value):
    if not isinstance(value, str):
        raise Refusal("explicit endpoint required")
    try:
        url = urlsplit(value)
        port = url.port
    except ValueError:
        raise Refusal("invalid endpoint") from None
    if url.scheme not in ("http", "https") or not url.hostname or url.username is not None or url.password is not None or url.path not in ("", "/") or url.query or url.fragment:
        raise Refusal("endpoint must be an origin without credentials, path or query")
    if port == 0:
        raise Refusal("endpoint port must be between 1 and 65535")
    if url.scheme == "http" and url.hostname not in ("127.0.0.1", "::1"):
        raise Refusal("HTTP is allowed only on explicit loopback IP addresses")
    if url.netloc.endswith(":"):
        raise Refusal("endpoint port must be between 1 and 65535")
    host = url.hostname.lower()
    if ":" in host:
        host = f"[{host}]"
    return f"{url.scheme}://{host}" + (f":{port}" if port else "")


def expected_handoffs(spec, endpoint, state):
    outputs = {}
    for label, identity in state["identities"].items():
        outputs[f"{label}.json"] = {"version": 1, "provider": "minio", "workspace": spec["workspace"], "endpoint": endpoint, "region": "us-east-1", "bucket": spec["bucket"], "role": "reader" if identity["reader"] else "writer", "device": label[7:] if identity["reader"] else None, "channels": identity["channels"], "access_key": identity["access_key"], "secret_key": identity["secret_key"]}
    return outputs
