"""Socket-free real discovery.v1 serializer capture for a downstream codec join.

Run with an existing discovery-enabled environment's Python -I -B. This never
constructs Zeroconf, advertises, resolves a host, reads relay config or enrolls.
"""
from __future__ import annotations

import argparse
import base64
import ctypes.util
import hashlib
import json
from pathlib import Path
import socket
import subprocess
import sys


def capture(repo: Path, vectors: Path) -> dict:
    # ifaddr's optional native-library search may spawn ldconfig; serialization
    # needs neither interface enumeration nor that lookup.
    ctypes.util.find_library = lambda _: None
    sys.path.insert(0, str(repo / "src"))
    from earshot_relay import discovery
    import zeroconf

    doc = json.loads(vectors.read_text())
    assert doc["format"] == "earshot.discovery.v1.vectors"
    assert doc["service_type"] == discovery.SERVICE_TYPE
    rows = []
    for case in doc["cases"]:
        props = {k.encode("utf-8"): v.encode("utf-8") for k, v in case["txt"].items()}
        try:
            candidate = discovery.parse_candidate(case["display_name"], props)
            info = discovery.service_info(zeroconf.ServiceInfo, candidate, "192.0.2.10")
        except discovery.DiscoveryError:
            row = {"real_producer": False, "name": case["display_name"],
                   "attributes": {k.decode(): base64.b64encode(v).decode() for k, v in props.items()}}
        else:
            assert info.name.endswith("." + discovery.SERVICE_TYPE)
            row = {"real_producer": True, "name": info.name.removesuffix("." + discovery.SERVICE_TYPE),
                   "wire": base64.b64encode(info.text).decode()}
        rows.append({"id": case["id"], "expected": case["valid"],
                     "endpoint": case["txt"].get("endpoint"), **row})
    assert len({c["id"] for c in rows}) == len(rows)
    return {"format": doc["format"], "serializer": "zeroconf " + zeroconf.__version__,
            "vectors_sha256": hashlib.sha256(vectors.read_bytes()).hexdigest(), "cases": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--vectors", type=Path, required=True)
    args = parser.parse_args()
    # Deny even unrelated loopback, DNS and operational subprocesses before any
    # library or application imports. Nothing is registered on a real interface.
    def deny(*a, **kw):
        raise AssertionError("discovery serialization forbids network/process access")
    class DeniedSocket(socket.socket):
        def __init__(self, *a, **kw):
            deny()
    socket.socket = DeniedSocket
    for name in ("create_connection", "getaddrinfo", "gethostbyname", "gethostbyname_ex", "gethostbyaddr"):
        setattr(socket, name, deny)
    subprocess.Popen = deny
    print(json.dumps(capture(args.repo.resolve(), args.vectors.resolve()), sort_keys=True))


if __name__ == "__main__":
    main()
