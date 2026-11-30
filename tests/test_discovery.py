"""Nearby discovery is public candidate data, never enrollment or trust."""
from __future__ import annotations

import builtins
import json
import signal
import socket
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from earshot_relay import discovery
from earshot_relay.cli import build_parser, main

ENDPOINT = "https://relay.example.invalid"
ARGS = ["advertise", "--enable", "--endpoint", ENDPOINT,
        "--display-name", "Kitchen relay", "--interface-address", "192.0.2.10"]


def forbidden(*args, **kwargs):
    raise AssertionError("unexpected network/config/credential boundary")


@pytest.fixture(autouse=True)
def no_private_configuration(monkeypatch):
    # Import the existing admin alias before patching its source, so a lazy first
    # parser build cannot leave a captured fixture sentinel in another test file.
    from earshot_relay import admin, config

    monkeypatch.setattr(config, "load_settings", forbidden)
    monkeypatch.setattr(admin, "load_settings", forbidden)
    monkeypatch.setattr("earshot_relay.cli._client", forbidden)


@pytest.fixture
def registrar(monkeypatch):
    events = []
    faults = {}

    class ServiceInfo:
        def __init__(self, type_, name, **kwargs):
            self.type, self.name, self.kwargs = type_, name, kwargs
            self.properties = kwargs["properties"]
            self.text = b"".join(bytes([len(k + b"=" + v)]) + k + b"=" + v
                                 for k, v in self.properties.items())
            events.append(("info", self))

    class Zeroconf:
        def __init__(self, **kwargs):
            events.append(("open", kwargs))
            if faults.get("open"):
                raise OSError("private backend detail")

        def register_service(self, info, **kwargs):
            events.append(("register", info, kwargs))
            if faults.get("register"):
                raise RuntimeError("private backend detail")

        def unregister_service(self, info):
            events.append(("unregister", info))
            if faults.get("unregister"):
                raise RuntimeError("private backend detail")

        def close(self):
            events.append(("close",))
            if faults.get("close"):
                raise RuntimeError("private backend detail")

    module = SimpleNamespace(ServiceInfo=ServiceInfo, Zeroconf=Zeroconf,
                             IPVersion=SimpleNamespace(V4Only="v4-only", V6Only="v6-only"))
    monkeypatch.setitem(sys.modules, "zeroconf", module)
    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr("earshot_relay.config.load_settings", forbidden)
    monkeypatch.setattr("earshot_relay.cli._client", forbidden)
    return events, faults


def test_wire_contract_and_exact_registration(registrar):
    events, _ = registrar
    with discovery.advertisement(enabled=True, endpoint=ENDPOINT, display_name="Kitchen relay",
                                 interface_address="192.0.2.10") as candidate:
        assert candidate == discovery.Candidate("Kitchen relay", ENDPOINT)
        assert [e[0] for e in events] == ["info", "open", "register"]
        info = events[0][1]
        assert info.type == "_earshot._tcp.local."
        assert info.name == "Kitchen relay._earshot._tcp.local."
        assert info.kwargs == {"addresses": [b"\xc0\x00\x02\x0a"], "port": 443,
                               "properties": {b"v": b"1", b"endpoint": ENDPOINT.encode(), b"caps": b"pairing.v1"},
                               "server": "earshot-c000020a.local."}
        assert events[1] == ("open", {"interfaces": ["192.0.2.10"], "ip_version": "v4-only"})
        assert events[2] == ("register", info, {"allow_name_change": False})
        assert discovery.parse_candidate(candidate.display_name, info.properties) == candidate
        assert info.text == (b"\x03v=1\x26endpoint=https://relay.example.invalid\x0fcaps=pairing.v1")
    assert [e[0] for e in events] == ["info", "open", "register", "unregister", "close"]
    assert events[3][1] is info


def test_explicit_ipv6_interface_and_nondefault_https_port(registrar):
    events, _ = registrar
    with discovery.advertisement(enabled=True, endpoint="https://[2001:db8::20]:9443", display_name="Relay",
                                 interface_address="2001:db8::10"):
        info = events[0][1]
        assert info.kwargs["addresses"] == [bytes.fromhex("20010db8000000000000000000000010")]
        assert info.kwargs["port"] == 9443
        assert info.kwargs["server"] == "earshot-20010db8000000000000000000000010.local."
        assert events[1] == ("open", {"interfaces": ["2001:db8::10"], "ip_version": "v6-only"})


@pytest.mark.parametrize("failure", [KeyboardInterrupt, RuntimeError])
def test_cancellation_and_consumer_error_always_unregister_close(registrar, failure):
    events, _ = registrar
    with pytest.raises(failure):
        with discovery.advertisement(enabled=True, endpoint=ENDPOINT, display_name="Relay",
                                     interface_address="192.0.2.10"):
            raise failure()
    assert [e[0] for e in events][-2:] == ["unregister", "close"]


@pytest.mark.parametrize("fault", ["open", "register", "unregister", "close"])
def test_backend_errors_are_safe_and_close_even_after_partial_registration(registrar, fault):
    events, faults = registrar
    faults[fault] = True
    with pytest.raises(discovery.DiscoveryError) as error:
        with discovery.advertisement(enabled=True, endpoint=ENDPOINT, display_name="Relay",
                                     interface_address="192.0.2.10"):
            pass
    assert "private backend detail" not in str(error.value)
    if fault != "open":
        assert [e[0] for e in events][-2:] == ["unregister", "close"]


@pytest.mark.parametrize("name", [None, True, 5, b"Relay", [], "", " ", " Relay", "Relay ", "a" * 64,
                                   "a.b", "a/b", "a\\b", "a@b", "a=b", "a\nnext", "a\rnext", "a\tname",
                                   "a\x00b", "a\x7fb", "a\x85b", "a\u202eb", "Rélay", "📻", "a\ud800b"])
def test_rejects_unsafe_or_oversized_display_name(name):
    with pytest.raises(discovery.DiscoveryError):
        discovery.Candidate(name, ENDPOINT)


@pytest.mark.parametrize("endpoint", [None, True, 5, b"https://relay.example.invalid", [], "", "http://relay.invalid",
    "http://127.0.0.1", "https://relay.example.invalid/", "https://RELAY.example.invalid", "HTTPS://relay.example.invalid",
    "https://relay.example.invalid:443", "https://relay.example.invalid:09443", "https://relay.example.invalid:0",
    "https://relay.example.invalid:65536", "https://relay.example.invalid:", "https://user:private@relay.example.invalid",
    "https://relay.example.invalid?token=private", "https://relay.example.invalid#private", "https://relay.example.invalid/path",
    "https://relay.example.invalid\nprivate", "https://relay.example.invalid\t", "https://relay.example.invalid\\@evil.invalid",
    "https://ré lay.invalid", "https://[::1", "https://relay.example.invalid/%2e", "https://" + "a" * 239])
def test_rejects_noncanonical_origin_or_oversized_txt(endpoint):
    with pytest.raises(discovery.DiscoveryError):
        discovery.Candidate("Relay", endpoint)


def test_bounds_are_bytes_and_pairing_validator_remains_authoritative(monkeypatch):
    # Valid 63-byte DNS labels, not a single oversized label, fill endpoint=255.
    endpoint = "https://" + ".".join(["a" * 63] * 3 + ["b" * 46])
    candidate = discovery.Candidate("a" * 63, endpoint)
    assert len(b"endpoint=" + candidate.txt()[b"endpoint"]) == 255
    assert candidate.display_name == "a" * 63
    calls = []

    def check(value):
        calls.append(value)
        return value

    monkeypatch.setattr("earshot_relay.pairing.origin", check)
    assert discovery.Candidate("Relay", ENDPOINT).endpoint == ENDPOINT
    assert calls == [ENDPOINT]


def test_discovery_subset_leaves_manual_origin_semantics_unchanged():
    from earshot_relay.pairing import origin
    for endpoint in ("https://127.1", "https://relay..example.invalid", "https://1234", "https://0x7f000001"):
        assert origin(endpoint) == endpoint
        with pytest.raises(discovery.DiscoveryError):
            discovery.Candidate("Relay", endpoint)


@pytest.mark.parametrize("field", ["fingerprint", "session", "workspace", "team", "token", "access_key", "secret_key", "instructions"])
def test_closed_txt_rejects_secret_or_trust_fields(field):
    txt = discovery.Candidate("Relay", ENDPOINT).txt()
    txt[field.encode()] = b"private-sentinel"
    with pytest.raises(discovery.DiscoveryError) as error:
        discovery.parse_candidate("Relay", txt)
    assert "private-sentinel" not in str(error.value)


@pytest.mark.parametrize("txt", [None, [], {"v": "1", "endpoint": ENDPOINT, "caps": "pairing.v1"},
    {b"v": b"1", b"endpoint": ENDPOINT.encode()},
    {b"v": b"2", b"endpoint": ENDPOINT.encode(), b"caps": b"pairing.v1"},
    {b"v": b"1", b"endpoint": ENDPOINT.encode(), b"caps": b"pairing.v2"},
    {b"v": b"1", b"endpoint": ENDPOINT.encode(), b"caps": b"pairing.v1,admin"},
    {b"v": 1, b"endpoint": ENDPOINT.encode(), b"caps": b"pairing.v1"},
    {b"v": b"1", b"endpoint": b"https://relay.invalid\x00private", b"caps": b"pairing.v1"},
    {b"v": b"1", b"endpoint": b"https://\xff.invalid", b"caps": b"pairing.v1"},
    {b"v": b"1", b"endpoint": b"https://" + b"a" * 239, b"caps": b"pairing.v1"}])
def test_closed_txt_rejects_wrong_types_versions_caps_and_encoding(txt):
    with pytest.raises(discovery.DiscoveryError):
        discovery.parse_candidate("Relay", txt)


@pytest.mark.parametrize("address", [None, True, 0, [], "", "any", "eth0", "relay.example.invalid", "0.0.0.0", "::",
                                      "224.0.0.251", "ff02::fb", "fe80::1%eth0", "192.0.2.10\nprivate"])
def test_interface_must_be_explicit_unicast_literal_before_optional_import(monkeypatch, address):
    original_import = builtins.__import__

    def guarded_import(name, *args, **kwargs):
        if name == "zeroconf":
            forbidden()
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    with pytest.raises(discovery.DiscoveryError):
        with discovery.advertisement(enabled=True, endpoint=ENDPOINT, display_name="Relay", interface_address=address):
            forbidden()


def test_opt_in_false_has_no_import_config_credentials_or_network(monkeypatch, capsys):
    original_import = builtins.__import__

    def guarded_import(name, *args, **kwargs):
        if name == "zeroconf":
            forbidden()
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr("earshot_relay.config.load_settings", forbidden)
    monkeypatch.setattr("earshot_relay.cli._client", forbidden)
    monkeypatch.setenv("EARSHOT_RELAY_TOKEN", "ambient-private-sentinel")
    monkeypatch.setenv("EARSHOT_RELAY_TOKEN_FILE", "/must-not-open")
    with discovery.advertisement(enabled=False, endpoint="invalid", display_name="invalid", interface_address="any") as value:
        assert value is None
    for args in (["advertise"], ["advertise", "--no-enable"]):
        assert main(args) == 0
        result = capsys.readouterr()
        assert "off" in result.out and "manual HTTPS" in result.out
        assert "ambient-private-sentinel" not in result.out + result.err


def test_absent_optional_dependency_is_manual_fallback_not_server_start(monkeypatch, capsys):
    original_import = builtins.__import__

    def guarded_import(name, *args, **kwargs):
        if name == "zeroconf":
            raise ModuleNotFoundError("fixture: no optional module")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    monkeypatch.setattr("earshot_relay.config.load_settings", forbidden)
    monkeypatch.setattr("earshot_relay.cli.cmd_serve", forbidden)
    assert main(ARGS) == 1
    result = capsys.readouterr()
    assert result.out == "" and "earshot-relay[discovery]" in result.err and "manual HTTPS" in result.err
    assert "fixture: no optional module" not in result.err


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM])
def test_actual_cli_signal_cancellation_unregisters_and_restores_handlers(registrar, monkeypatch, capsys, sig):
    events, _ = registrar
    originals = {sig: (lambda *args: None) for sig in (signal.SIGINT, signal.SIGTERM)}
    handlers = dict(originals)

    def install(which, handler):
        previous = handlers[which]
        handlers[which] = handler
        return previous

    class Event:
        ready = False

        def set(self):
            self.ready = True
            events.append(("cancel",))

        def wait(self):
            handlers[sig](sig, None)

    monkeypatch.setattr(signal, "signal", install)
    monkeypatch.setattr("earshot_relay.discovery.threading.Event", Event)
    assert main(ARGS) == 128 + sig
    output = capsys.readouterr()
    assert "not authorization" in output.out and "manual HTTPS" in output.out
    assert handlers == originals
    assert [e[0] for e in events] == ["info", "open", "register", "cancel", "unregister", "close"]


def test_invalid_cli_never_echoes_rejected_private_fields(monkeypatch, capsys):
    monkeypatch.setattr("earshot_relay.config.load_settings", forbidden)
    for args in ([*ARGS, "--token", "private-sentinel"], ["advertise", "private-sentinel"]):
        with pytest.raises(SystemExit) as error:
            main(args)
        output = capsys.readouterr()
        assert error.value.code == 2 and "private-sentinel" not in output.out + output.err
    assert main(["advertise", "--enable"]) == 1
    assert "manual HTTPS" in capsys.readouterr().err
    bad = list(ARGS)
    bad[bad.index(ENDPOINT)] = "https://user:private-sentinel@relay.example.invalid"
    assert main(bad) == 1
    output = capsys.readouterr()
    assert "private-sentinel" not in output.out + output.err


def test_cli_is_additive_and_does_not_enable_discovery_on_serve(capsys):
    parser = build_parser()
    serve = parser.parse_args(["serve"])
    assert serve.fn.__name__ == "cmd_serve" and not hasattr(serve, "enable")
    kit = parser.parse_args(["agent-kit", "generate", "--endpoint", ENDPOINT, "--workspace", "home",
                             "--channel", "phone", "--normal-channel", "phone"])
    assert kit.fn.__module__ == "earshot_relay.agent_kit"
    with pytest.raises(SystemExit) as error:
        main(["advertise", "--help"])
    output = capsys.readouterr().out
    assert error.value.code == 0 and "--enable" in output and "--interface-address" in output


@pytest.mark.parametrize("endpoint", ["https://1-2", "https://relay.1-2"])
def test_numeric_hyphen_hosts_need_an_alphabetic_final_label(endpoint):
    # Dropping the final-label letter rule must be observable even for one label.
    with pytest.raises(discovery.DiscoveryError):
        discovery.Candidate("Relay", endpoint)
    assert discovery.Candidate("Relay", "https://1-2relay").endpoint == "https://1-2relay"


def test_cross_language_contract_vectors():
    path = Path(__file__).resolve().parents[1] / "docs/nearby-relays-v1-vectors.json"
    document = json.loads(path.read_text())
    assert document["service_type"] == "_earshot._tcp.local."
    assert document["android_service_type"] == "_earshot._tcp."
    for case in document["cases"]:
        txt = {k.encode("utf-8"): v.encode("utf-8") for k, v in case["txt"].items()}
        if case["valid"]:
            candidate = discovery.parse_candidate(case["display_name"], txt)
            assert candidate.endpoint == case["txt"]["endpoint"], case["id"]
        else:
            with pytest.raises(discovery.DiscoveryError):
                discovery.parse_candidate(case["display_name"], txt)


def test_shared_vectors_real_serviceinfo_wire_without_network(monkeypatch):
    import ctypes.util
    monkeypatch.setattr(ctypes.util, "find_library", lambda _: None)
    import zeroconf  # Discovery gate requires the extra; absence is a failure, not a skip.
    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    document = json.loads((Path(__file__).resolve().parents[1] / "docs/nearby-relays-v1-vectors.json").read_text())
    for case in document["cases"]:
        if not case["valid"]:
            continue
        props = {k.encode(): v.encode() for k, v in case["txt"].items()}
        candidate = discovery.parse_candidate(case["display_name"], props)
        info = discovery.service_info(zeroconf.ServiceInfo, candidate, "192.0.2.10")
        assert info.text == b"".join(bytes([len(k + b"=" + v)]) + k + b"=" + v for k, v in props.items()), case["id"]
        assert discovery.parse_candidate(case["display_name"], info.properties) == candidate


def test_real_zeroconf_txt_serialization_without_opening_sockets(monkeypatch):
    import ctypes.util
    # ifaddr's libc discovery otherwise launches ldconfig at import time. Load the
    # current process's libc symbols instead; never relax the subprocess guard.
    if sys.platform.startswith("linux"):
        monkeypatch.setattr(ctypes.util, "find_library", lambda name: None)
    zc = pytest.importorskip("zeroconf", reason="optional discovery extra not installed; fake registrar tests still run")
    monkeypatch.setattr(socket, "socket", forbidden)
    candidate = discovery.Candidate("Kitchen relay", ENDPOINT)
    info = discovery.service_info(zc.ServiceInfo, candidate, "192.0.2.10")
    assert info.text == b"\x03v=1\x26endpoint=https://relay.example.invalid\x0fcaps=pairing.v1"
    assert discovery.parse_candidate(candidate.display_name, info.properties) == candidate
