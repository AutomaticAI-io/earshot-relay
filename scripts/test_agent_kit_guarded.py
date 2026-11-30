"""Run scoped onboarding proofs with a clean environment and fixture-only networking.

Invoke with an existing dev environment's python -I -B, not a shared uv sync.
Before invocation supply env -i with: PATH=/usr/bin:/bin, a new private HOME,
TMPDIR, XDG_CACHE_HOME, AWS_ACCESS_KEY_ID=fixture,
AWS_SECRET_ACCESS_KEY=fixture-secret, AWS_EC2_METADATA_DISABLED=true, NO_PROXY=*.
HERMES_HOME may be supplied only as another private directory under the same scratch.
All directories must be under the active session's private scratch root, not /tmp.
Optional --repo tests a frozen archive; optional trailing pytest arguments select
additional tests under the same boundary. No operational subprocesses are allowed.
"""
from __future__ import annotations

import argparse
import ipaddress
import os
import socket
import subprocess
import sys
from pathlib import Path
from typing import NoReturn


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--basetemp", type=Path, required=True)
    args, tests = parser.parse_known_args()
    required = {"AWS_ACCESS_KEY_ID": "fixture", "AWS_SECRET_ACCESS_KEY": "fixture-secret",
                "AWS_EC2_METADATA_DISABLED": "true", "NO_PROXY": "*"}
    # CPython may coerce the empty environment's locale at startup.
    allowed = {*required, "HOME", "HERMES_HOME", "TMPDIR", "XDG_CACHE_HOME", "PATH", "LC_CTYPE"}
    if (os.environ.get("LC_CTYPE", "C.UTF-8") != "C.UTF-8"
            or set(os.environ) - allowed or any(os.environ.get(k) != v for k, v in required.items())):
        parser.error("use the documented clean environment with explicit fake credentials")
    for name in ("HOME", "TMPDIR", "XDG_CACHE_HOME", *(["HERMES_HOME"] if "HERMES_HOME" in os.environ else [])):
        p = Path(os.environ[name])
        if not p.is_absolute() or not p.is_dir() or p.stat().st_mode & 0o077 or "/tmp/" in str(p):
            parser.error("private HOME/TMPDIR/cache directories are required outside /tmp")
    if not args.basetemp.is_relative_to(Path(os.environ["TMPDIR"])) or args.basetemp.exists():
        parser.error("basetemp must be a NEW child of private TMPDIR")

    listeners = {}
    original_socket = socket.socket
    original_getaddrinfo = socket.getaddrinfo
    denied = []

    def loopback(host):
        try:
            return ipaddress.ip_address(host).is_loopback
        except ValueError:
            return host == "localhost"

    def deny(*a, **kw) -> NoReturn:
        denied.append("operational boundary")
        raise RuntimeError("guard refused operational boundary")

    class GuardedSocket(original_socket):
        def bind(self, address):
            if self.family in (socket.AF_INET, socket.AF_INET6):
                if not loopback(address[0]) or address[1] != 0:
                    deny()
            elif self.family != socket.AF_UNIX:
                deny()
            return super().bind(address)

        def listen(self, *a):
            result = super().listen(*a)
            if self.family in (socket.AF_INET, socket.AF_INET6):
                host, port, *_ = self.getsockname()
                if not loopback(host):
                    deny()
                listeners[id(self)] = port
            return result

        def connect(self, address):
            if self.family not in (socket.AF_INET, socket.AF_INET6) or not loopback(address[0]) or address[1] not in listeners.values():
                deny()
            return super().connect(address)

        def connect_ex(self, address):
            if self.family not in (socket.AF_INET, socket.AF_INET6) or not loopback(address[0]) or address[1] not in listeners.values():
                deny()
            return super().connect_ex(address)

        def sendto(self, *a, **kw):
            deny()

        def sendmsg(self, *a, **kw):
            deny()

        def close(self):
            listeners.pop(id(self), None)
            return super().close()

    def getaddrinfo(host, port, *a, **kw):
        if not loopback(host):
            deny()
        return original_getaddrinfo(host, port, *a, **kw)

    class DeniedPopen(subprocess.Popen):
        def __init__(self, *a, **kw):
            deny()

    socket.socket = GuardedSocket
    socket.getaddrinfo = getaddrinfo
    socket.gethostbyname = socket.gethostbyname_ex = socket.gethostbyaddr = deny
    # http.server calls getfqdn after binding; resolve only literal loopback locally,
    # without a reverse DNS query or allowing any other resolver boundary.
    socket.getfqdn = lambda host="": host if loopback(host) else deny()
    subprocess.Popen = DeniedPopen
    os.system = os.popen = deny
    for name in dir(os):
        if name.startswith(("exec", "spawn", "posix_spawn")):
            setattr(os, name, deny)
    # Prove the guard refuses destinations before importing application/tests.
    for address in (("127.0.0.1", 9), ("203.0.113.1", 443)):
        try:
            with socket.socket() as probe:
                probe.connect(address)
        except RuntimeError:
            pass
        else:
            raise AssertionError("network guard self-check failed")
    for action in (lambda: socket.getaddrinfo("fixture.invalid", 443),
                   lambda: subprocess.Popen(["/bin/true"]), lambda: os.system("true")):
        try:
            action()
        except RuntimeError:
            pass
        else:
            raise AssertionError("operational guard self-check failed")
    assert len(denied) == 5
    denied.clear()
    print("GUARD self-check: PASS (external IP, unrelated loopback, DNS, subprocess, shell refused)", flush=True)
    repo = args.repo.resolve()
    sys.path[:0] = [str(repo / "src"), str(repo)]
    os.chdir(repo)
    import faulthandler
    import pytest
    faulthandler.dump_traceback_later(45)
    print("GUARD active: clean HOME; fake S3; metadata disabled; fixture-created loopback listeners only; subprocess denied", flush=True)
    result = pytest.main(["-q", "-p", "no:cacheprovider", "--basetemp", str(args.basetemp),
                          *(tests or ["tests/test_agent_kit.py"])])
    faulthandler.cancel_dump_traceback_later()
    print(f"GUARD denied attempts after self-check: {len(denied)}; pytest exit: {result}", flush=True)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
