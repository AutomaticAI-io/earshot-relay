"""EARS-91 review repairs: actual legacy CLI and bounded raw TLS acknowledgments."""
from __future__ import annotations

import gzip
import json
import socket
import ssl
import threading
import tracemalloc
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone

import pytest
import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from starlette.testclient import TestClient

from earshot_relay.api import create_app
from earshot_relay.cli import main
from earshot_relay.config import load_settings
from earshot_relay.control import Control, ControlError
from earshot_relay.device_beacon_client import DeviceBeaconClient
from earshot_relay.device_beacons import DISCONNECT_PATH, MAX_BODY_BYTES, PATH, response_for
from earshot_relay.pairing import Pairing
from earshot_relay.service import Relay
from .conftest import BEACON_TOKEN, TOKEN, base_env
from .test_device_beacons import AT, GENERATION, device
from .test_pairing import rig


@pytest.mark.parametrize("public_url", ["https://relay.example.com/earshot", "https://RELAY.example.com",
                                        "https://relay.example.com:443"])
@pytest.mark.parametrize("control_only", [True, False])
def test_legacy_cli_status_beacon_receipt_survive_noncanonical_origin(rig, monkeypatch, public_url, control_only):
    control_path = rig.private / "control-only.db" if control_only else rig.settings.control_db
    env = base_env(rig.settings.s3_endpoint, str(rig.settings.data_dir), EARSHOT_RELAY_CHANNELS="phone,other,alarm",
                   EARSHOT_RELAY_CONTROL_DB=str(control_path), EARSHOT_RELAY_PUBLIC_URL=public_url)
    settings = load_settings(env, check_ffmpeg=False)
    assert settings.public_url == public_url
    control = Control.initialize(control_path, settings, rig.control.contract, TOKEN) if control_only else rig.control
    with closing(control.connect()) as db:
        before = list(db.execute("SELECT name,sql FROM sqlite_master ORDER BY name"))
        if control_only:
            assert not db.execute("SELECT 1 FROM sqlite_master WHERE name LIKE 'pairing_%' OR name LIKE 'device_beacon_%'").fetchall()
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    configs = []
    class FixtureServer:
        def __init__(self, config):
            configs.append(config)
        async def serve(self):
            return None
    # Keep real main/config/Relay/Control/app creation; suppress only the server loop.
    monkeypatch.setattr(uvicorn, "Server", FixtureServer)
    assert main(["serve"]) == 0
    assert len(configs) == 1
    # App startup prunes by relay clock; this message and beacon share a fixed timeline.
    relay = Relay(settings, rig.store, rig.writer, clock=lambda: datetime.fromisoformat(AT.replace("Z", "+00:00")))
    assert relay.device_beacons is None
    beacon_url = relay.beacon_url()
    assert beacon_url is not None and beacon_url.startswith(public_url)
    with pytest.raises(ControlError):
        Pairing(relay.control)
    key = "phone/legacy-review.say"
    relay.store.add_message(id="msg_legacy_review", created_at=AT, channel="phone", type="text", speech="device",
                            key=key, bytes=1, text_chars=1)
    with TestClient(create_app(relay, mcp=False), base_url="https://relay.example.com") as api:
        assert api.get("/healthz").status_code == 200
        auth = {"Authorization": "Bearer " + TOKEN}
        assert api.get("/v1/status", headers=auth).status_code == 200
        legacy = {"channel": "phone", "phase": "finished", "at": AT, "device": "legacy-phone",
                  "app_version": "legacy", "last_modified": GENERATION, "key": key}
        assert api.post("/v1/beacons/" + BEACON_TOKEN, json=legacy).status_code == 200
        receipt = api.get("/v1/messages/msg_legacy_review", headers=auth)
        assert receipt.status_code == 200 and receipt.json()["status"] == "finished"
        assert receipt.json()["paired_reports"] == []
        for path in (PATH, DISCONNECT_PATH):
            response = api.post(path, json={}, headers=auth)
            assert response.status_code == 403
            assert response.json()["error"]["code"] == "device_beacon_refused"
            assert response.headers["cache-control"] == "no-store"
    with closing(control.connect()) as db:
        assert list(db.execute("SELECT name,sql FROM sqlite_master ORDER BY name")) == before


@contextmanager
def acknowledgment_tls(rig, reply):
    """Real HTTPX/TLS, generated trust, one owned listener; no decoder/HTTP mocks."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(datetime.now(timezone.utc) - timedelta(minutes=1))
            .not_valid_after(datetime.now(timezone.utc) + timedelta(hours=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True).sign(key, hashes.SHA256()))
    ca, private_key = rig.private / "ack-ca.pem", rig.private / "ack-key.pem"
    ca.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    private_key.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    private_key.chmod(0o600)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(ca, private_key)
    requests, errors = [], []
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    listener.settimeout(3)
    endpoint = f"https://localhost:{listener.getsockname()[1]}"
    def serve():
        try:
            sock, _ = listener.accept()
            with context.wrap_socket(sock, server_side=True) as conn:
                conn.settimeout(3)
                raw = b""
                while b"\r\n\r\n" not in raw:
                    part = conn.recv(4096)
                    assert part
                    raw += part
                    assert len(raw) <= 16384
                header, body = raw.split(b"\r\n\r\n", 1)
                length = int(next(line.split(b":", 1)[1] for line in header.split(b"\r\n") if line.lower().startswith(b"content-length:")))
                assert length <= MAX_BODY_BYTES
                while len(body) < length:
                    part = conn.recv(min(4096, length - len(body)))
                    assert part
                    body += part
                requests.append((header.lower(), json.loads(body)))
                reply(conn, requests[-1][1])
        except (BrokenPipeError, ConnectionResetError, ssl.SSLError):
            # Early refusal can close the TLS socket while the fixture sends its body.
            pass
        except BaseException as exc:
            errors.append(exc)
    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        yield endpoint, ca, requests
    finally:
        thread.join(4)
        listener.close()
        assert not thread.is_alive()
        assert not errors, errors


def prepared(client):
    return client.prepare(receipt_id="f" * 32, channel="phone", key="phone/ack.say", last_modified=GENERATION,
                          phase="finished", at=AT, app_version="review-regression")


def acknowledgment(data):
    return {"version": "device-beacon.v1", "device": data["device"], "disconnected": True} if data["route"].endswith(DISCONNECT_PATH) else response_for(data)


@pytest.mark.parametrize("disconnect", [False, True])
def test_real_tls_zip_bomb_refused_before_expansion(rig, device, disconnect):
    sign, transcript, _ = device
    expanded_size = 8 * 1024 * 1024
    compressed = gzip.compress(b" " * expanded_size)
    assert len(compressed) <= MAX_BODY_BYTES
    def reply(conn, data):
        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Encoding: gzip\r\nContent-Length: "
                     + str(len(compressed)).encode() + b"\r\nConnection: close\r\n\r\n" + compressed)
    with acknowledgment_tls(rig, reply) as (endpoint, ca, requests):
        client = DeviceBeaconClient(transcript | {"endpoint": endpoint}, sign, trusted_origin=endpoint, ca_file=str(ca), timeout=1)
        data = prepared(client)
        try:
            tracemalloc.start()
            try:
                with pytest.raises(ControlError, match="encoded receipt acknowledgment refused"):
                    client.disconnect() if disconnect else client.post(data)
                _, peak = tracemalloc.get_traced_memory()
            finally:
                tracemalloc.stop()
            assert peak < 4 * 1024 * 1024
            assert len(requests) == 1 and b"accept-encoding: identity\r\n" in requests[0][0] + b"\r\n"
            assert b"authorization:" not in requests[0][0]
            print(f"ACK gzip: wire={len(compressed)}, expansion={expanded_size}, peak={peak}, disconnect={disconnect}")
        finally:
            client.close()


@pytest.mark.parametrize("encoding", [b"gzip", b"deflate", b"br", b"gzip, identity", b"", b"identity\r\nContent-Encoding: identity"])
def test_encoding_refused_on_headers_without_waiting_for_body(rig, device, encoding):
    sign, transcript, _ = device
    closed = threading.Event()
    def reply(conn, data):
        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Encoding: " + encoding + b"\r\nContent-Length: 8192\r\n\r\n")
        # No body is sent. An early EOF proves refusal did not wait for bytes/decode.
        assert conn.recv(1) == b""
        closed.set()
    with acknowledgment_tls(rig, reply) as (endpoint, ca, _):
        client = DeviceBeaconClient(transcript | {"endpoint": endpoint}, sign, trusted_origin=endpoint, ca_file=str(ca), timeout=1)
        try:
            with pytest.raises(ControlError, match="encoded receipt acknowledgment refused"):
                client.post(prepared(client))
            assert closed.wait(2)
        finally:
            client.close()


@pytest.mark.parametrize("disconnect", [False, True])
@pytest.mark.parametrize("encoding", [None, b"identity", b"IdEnTiTy"])
@pytest.mark.parametrize("chunked", [False, True])
@pytest.mark.parametrize("size", [MAX_BODY_BYTES, MAX_BODY_BYTES + 1])
def test_real_tls_raw_ack_exact_cap_and_streamed_overflow(rig, device, encoding, chunked, size, disconnect):
    sign, transcript, _ = device
    def reply(conn, data):
        body = json.dumps(acknowledgment(data), separators=(",", ":")).encode()
        body += b" " * (size - len(body))
        headers = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n"
        if encoding is not None:
            headers += b"Content-Encoding: " + encoding + b"\r\n"
        if chunked:
            conn.sendall(headers + b"Transfer-Encoding: chunked\r\n\r\n")
            for offset in range(0, len(body), 1024):
                part = body[offset:offset + 1024]
                conn.sendall(f"{len(part):x}\r\n".encode() + part + b"\r\n")
            conn.sendall(b"0\r\n\r\n")
        else:
            conn.sendall(headers + b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
    with acknowledgment_tls(rig, reply) as (endpoint, ca, requests):
        client = DeviceBeaconClient(transcript | {"endpoint": endpoint}, sign, trusted_origin=endpoint, ca_file=str(ca), timeout=1)
        try:
            data = prepared(client)
            if size == MAX_BODY_BYTES:
                if disconnect:
                    assert client.disconnect() == acknowledgment(requests[0][1])
                else:
                    assert client.post(data) == response_for(data)
            else:
                with pytest.raises(ControlError, match="invalid receipt acknowledgment"):
                    client.disconnect() if disconnect else client.post(data)
            assert b"accept-encoding: identity\r\n" in requests[0][0] + b"\r\n"
        finally:
            client.close()
