"""Opt-in DNS-SD candidate advertisement; no configuration or enrollment authority."""
from __future__ import annotations

import argparse
import ipaddress
import re
import signal
import sys
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from urllib.parse import urlsplit

SERVICE_TYPE = "_earshot._tcp.local."
ANDROID_SERVICE_TYPE = "_earshot._tcp."
TXT_VERSION = b"1"
CAPABILITIES = b"pairing.v1"
MANUAL_FALLBACK = "Use manual HTTPS setup with the exact relay origin independently supplied by the owner."
DISPLAY_NAME = re.compile(r"[A-Za-z0-9 _()-]{1,63}")


class DiscoveryError(Exception):
    """A bounded error that must not echo untrusted or credential-bearing input."""


@dataclass(frozen=True)
class Candidate:
    display_name: str
    endpoint: str

    def __post_init__(self):
        if (not isinstance(self.display_name, str) or not DISPLAY_NAME.fullmatch(self.display_name)
                or self.display_name != self.display_name.strip()
                or not any(c.isalnum() for c in self.display_name)):
            raise DiscoveryError("display name must be 1-63 safe ASCII characters, with no outer spaces")
        # DNS TXT strings are at most 255 bytes, including the key and '='.
        if not isinstance(self.endpoint, str) or not self.endpoint.isascii() or len(self.endpoint) > 246:
            raise DiscoveryError("endpoint must fit one DNS-SD TXT string")
        from .control import ControlError
        from .pairing import origin

        try:
            origin(self.endpoint)
        except ControlError:
            raise DiscoveryError("endpoint must be a canonical HTTPS origin without credentials or paths") from None
        if not _discovery_host(urlsplit(self.endpoint).hostname):
            raise DiscoveryError("unsupported discovery host")

    def txt(self) -> dict[bytes, bytes]:
        return {b"v": TXT_VERSION, b"endpoint": self.endpoint.encode("ascii"), b"caps": CAPABILITIES}


def _discovery_host(host: str | None) -> bool:
    """Closed discovery subset only; never change the manual pairing origin codec."""
    if not host:
        return False
    if ":" in host:
        if not re.fullmatch(r"[0-9a-f:]+", host):
            return False
        try:
            address = ipaddress.IPv6Address(host)
        except ValueError:
            return False
        return address.ipv4_mapped is None and address.compressed == host
    if all(c in "0123456789." for c in host):
        try:
            return str(ipaddress.IPv4Address(host)) == host
        except ValueError:
            return False
    labels = host.split(".")
    return (all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels)
            and any(c in "abcdefghijklmnopqrstuvwxyz" for c in labels[-1])
            and (len(labels) == 1 or labels[-1][0] in "abcdefghijklmnopqrstuvwxyz")
            and not (len(labels) == 1 and re.fullmatch(r"0x[0-9a-f]+", host)))


def parse_candidate(display_name, properties) -> Candidate:
    """Closed v1 decoder for fixtures/consumers. A parsed candidate is still untrusted."""
    if (not isinstance(properties, dict) or set(properties) != {b"v", b"endpoint", b"caps"}
            or any(type(k) is not bytes or type(v) is not bytes for k, v in properties.items())
            or properties[b"v"] != TXT_VERSION or properties[b"caps"] != CAPABILITIES
            or len(properties[b"endpoint"]) > 246):
        raise DiscoveryError("unsupported discovery record")
    try:
        endpoint = properties[b"endpoint"].decode("ascii")
    except UnicodeError:
        raise DiscoveryError("unsupported discovery record") from None
    return Candidate(display_name, endpoint)


def _address(value):
    if not isinstance(value, str) or "%" in value:
        raise DiscoveryError("an explicit unicast interface IP address is required")
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        raise DiscoveryError("an explicit unicast interface IP address is required") from None
    if address.is_multicast or address.is_unspecified or value == "255.255.255.255":
        raise DiscoveryError("an explicit unicast interface IP address is required")
    return address


def service_info(info_type, candidate: Candidate, interface_address: str):
    """Serialize only public v1 fields and protocol-required DNS address/SRV data."""
    address = _address(interface_address)
    # Never let a library default reveal the machine hostname or enumerate its interfaces.
    return info_type(SERVICE_TYPE, f"{candidate.display_name}.{SERVICE_TYPE}",
                     addresses=[address.packed], port=urlsplit(candidate.endpoint).port or 443,
                     properties=candidate.txt(), server=f"earshot-{address.packed.hex()}.local.")


@contextmanager
def advertisement(*, enabled=False, endpoint=None, display_name=None, interface_address=None):
    """No imports, config reads or sockets when disabled. Never start a relay service."""
    if enabled is False:
        yield None
        return
    if enabled is not True:
        raise DiscoveryError("advertisement requires explicit opt-in")
    if not isinstance(display_name, str) or not isinstance(endpoint, str):
        raise DiscoveryError("explicit public endpoint and display name are required")
    candidate = Candidate(display_name, endpoint)
    address = _address(interface_address)
    try:
        from zeroconf import IPVersion, ServiceInfo, Zeroconf
    except ImportError:
        raise DiscoveryError("optional discovery support is unavailable; install earshot-relay[discovery]") from None
    except Exception:
        raise DiscoveryError("optional discovery support could not be loaded") from None
    try:
        info = service_info(ServiceInfo, candidate, str(address))
        registrar = Zeroconf(interfaces=[str(address)],
                             ip_version=IPVersion.V4Only if address.version == 4 else IPVersion.V6Only)
    except Exception:
        raise DiscoveryError("discovery is unavailable on the selected interface") from None
    try:
        try:
            # Refuse collisions rather than silently turn a display name into a new identity.
            registrar.register_service(info, allow_name_change=False)
        except Exception:
            raise DiscoveryError("discovery registration failed on the selected interface") from None
        yield candidate
    finally:
        # Registration may have sent some packets before raising. Attempt goodbye even then,
        # and always close local sockets if goodbye fails or the caller was cancelled.
        try:
            registrar.unregister_service(info)
        except Exception:
            raise DiscoveryError("discovery unregistration failed; local advertisement is stopping") from None
        finally:
            try:
                registrar.close()
            except Exception:
                raise DiscoveryError("discovery socket cleanup failed") from None


def cmd_advertise(args) -> int:
    if not args.enable:
        print(f"Nearby advertisement is off. {MANUAL_FALLBACK}")
        return 0
    stopped = threading.Event()
    cancelled = 0
    previous = {}

    def stop(signum, _frame):
        nonlocal cancelled
        cancelled = signum
        stopped.set()

    try:
        # Install before registration so SIGTERM during startup still unwinds cleanup.
        for sig in (signal.SIGINT, signal.SIGTERM):
            previous[sig] = signal.signal(sig, stop)
        with advertisement(enabled=True, endpoint=args.endpoint, display_name=args.display_name,
                           interface_address=args.interface_address):
            print(f"Nearby candidate advertised; discovery is not authorization. {MANUAL_FALLBACK}", flush=True)
            stopped.wait()
        return 128 + cancelled if cancelled else 0
    except DiscoveryError as exc:
        print(f"earshot-relay: {exc}. {MANUAL_FALLBACK}", file=sys.stderr)
        return 1
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def install(subparsers):
    parser = subparsers.add_parser(
        "advertise", help="opt-in nearby relay candidates (never authorization)",
        description="Advertise only a public display name, canonical HTTPS origin and pairing.v1 support. "
                    "No relay startup or credential/configuration reads. " + MANUAL_FALLBACK)
    parser.add_argument("--enable", action=argparse.BooleanOptionalAction, default=False,
                        help="explicitly opt in for this invocation only; default off")
    parser.add_argument("--endpoint", help="explicit canonical public HTTPS relay origin; no credentials or path")
    parser.add_argument("--display-name", help="public display name, 1-63 safe ASCII characters; no private data")
    parser.add_argument("--interface-address", help="explicit local unicast IP to advertise and use for mDNS; never all interfaces")
    parser.set_defaults(fn=cmd_advertise)
