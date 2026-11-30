"""Run local tests with loopback-only, fixture-owned ports and no subprocess fallback.

Invoke with a clean environment and the existing uv environment's Python; see
 docs/verification/ears-66-local-checkpoint.md. This is not a provider IAM proof.
"""
from __future__ import annotations

import ipaddress
import os
from pathlib import Path
import runpy
import socket
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

assert os.environ.get("AWS_EC2_METADATA_DISABLED") == "true"
assert os.environ.get("AWS_ACCESS_KEY_ID") == "ears66-fixture"
assert os.environ.get("AWS_SECRET_ACCESS_KEY") == "ears66-fixture-secret"
assert Path.home().is_relative_to(Path("/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch"))
assert Path(os.environ["TMPDIR"]).is_relative_to(Path.home().parent)

allowed_ports = set()
_original_bind = socket.socket.bind
_original_connect = socket.socket.connect
_original_connect_ex = socket.socket.connect_ex
_original_getaddrinfo = socket.getaddrinfo


def bind(sock, address):
    if sock.family in (socket.AF_INET, socket.AF_INET6):
        host, port = address[:2]
        if not ipaddress.ip_address(host).is_loopback:
            raise AssertionError("non-loopback bind refused")
    result = _original_bind(sock, address)
    if sock.family in (socket.AF_INET, socket.AF_INET6):
        allowed_ports.add(sock.getsockname()[1])
    return result


def check(sock, address):
    if sock.family not in (socket.AF_INET, socket.AF_INET6):
        raise AssertionError("non-IP connect refused")
    host, port = address[:2]
    if host == "localhost":
        host = "127.0.0.1"
    if not ipaddress.ip_address(host).is_loopback or port not in allowed_ports:
        raise AssertionError("outbound/non-fixture connect refused")


def connect(sock, address):
    check(sock, address)
    return _original_connect(sock, address)


def connect_ex(sock, address):
    check(sock, address)
    return _original_connect_ex(sock, address)


def getaddrinfo(host, *args, **kwargs):
    if host not in ("localhost", "127.0.0.1", "::1", None, b"127.0.0.1"):
        raise AssertionError("outbound DNS refused")
    return _original_getaddrinfo(host, *args, **kwargs)


class NoProcesses(subprocess.Popen):
    def __init__(self, *args, **kwargs):
        raise AssertionError("subprocess fallback refused")


socket.socket.bind = bind
socket.socket.connect = connect
socket.socket.connect_ex = connect_ex
socket.getaddrinfo = getaddrinfo
_original_sendto = socket.socket.sendto


def sendto(sock, data, *args):
    check(sock, args[-1])
    return _original_sendto(sock, data, *args)


socket.socket.sendto = sendto
subprocess.Popen = NoProcesses
os.system = lambda *_: (_ for _ in ()).throw(AssertionError("shell fallback refused"))

if sys.argv[1:] == ["--generate-openapi"]:
    sys.argv = [str(ROOT / "scripts/gen_openapi.py")]
    runpy.run_path(str(ROOT / "scripts/gen_openapi.py"), run_name="__main__")
else:
    import pytest
    class IsolationSelection:
        def pytest_collection_modifyitems(self, config, items):
            excluded = []
            for item in list(items):
                # These suites intentionally launch subprocesses or probe a non-owned port.
                # Keep those boundaries blocked rather than permit possible host fallbacks.
                source = Path(str(item.path)).read_text()
                if ("subprocess." in source and item.path.name != "test_scoped_adapters.py"
                        and item.path.name != "test_scoped_service.py") or any(
                    marker in item.nodeid for marker in ("real_base_crash_gap", "documented_admin_fd",
                        "stdio_owner_legacy", "stdio_scoped", "unreachable_relay_exits_1",
                        "test_leadin_path_still_produces_ogg_opus", "test_gemini_pcm_request_and_decoded_audio",
                        "test_each_adapter_has_at_least_700_ms_decoded_leadin")
                ):
                    items.remove(item)
                    excluded.append(item)
            config.hook.pytest_deselected(items=excluded)
    raise SystemExit(pytest.main(sys.argv[1:], plugins=[IsolationSelection()]))
