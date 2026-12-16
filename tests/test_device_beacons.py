"""EARS-91 real API/reference-client regressions; only owned disposable services."""
from __future__ import annotations

import json
import socket
import ssl
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from cryptography.x509.oid import NameOID
from jsonschema import Draft202012Validator
from starlette.testclient import TestClient

from earshot_relay.api import create_app, openapi_document
from earshot_relay.control import Control
from earshot_relay.device_beacon_api import request_schema
from earshot_relay.device_beacon_client import DeviceBeaconClient, DeviceBeaconRefused
from earshot_relay.device_beacons import (DISCONNECT_PATH, MAX_BODY_BYTES, PATH, VERSION, DeviceBeacons,
                                         ReceiptConflict, proof_bytes, response_for)
from earshot_relay.pairing import Pairing, canonical, encode, fingerprint
from earshot_relay.service import Relay
from .conftest import BEACON_TOKEN, TOKEN
from .test_pairing import claim, enrolled, rig

AT = "2026-11-30T16:00:01.000Z"
GENERATION = "2026-11-30T16:00:00.000Z"
NEW_GENERATION = "2026-11-30T16:00:02.000Z"


def signed(data, sign, *, disconnect=False):
    return {**data, "signature": encode(sign.sign(proof_bytes(data, disconnect=disconnect)))}


@pytest.fixture
def device(rig):
    ref, sign, _, transcript = enrolled(rig)
    body = {"version": VERSION, "workspace": transcript["workspace"], "device": "speaker", "enrollment": ref,
            "fingerprint": fingerprint(transcript), "route": rig.settings.public_url + PATH, "receipt_id": "1" * 32,
            "channel": "phone", "key": "phone/fixture.say", "last_modified": GENERATION, "phase": "detected",
            "at": AT, "app_version": "fixture-1"}
    return sign, transcript, signed(body, sign)


def counts(rig):
    with closing(rig.control.connect()) as db:
        return tuple(db.execute("SELECT COUNT(*) FROM " + table).fetchone()[0]
                     for table in ("device_beacon_events", "device_beacon_progress", "device_beacon_disconnected"))


def post(rig, body, *, path=PATH, url=None, **kwargs):
    with TestClient(create_app(rig.relay, mcp=False), base_url=url or rig.settings.public_url) as api:
        return api.post(path, json=body, **kwargs)


@pytest.mark.parametrize("terminal", ["finished", "failed", "missed"])
def test_every_phase_and_closed_original_ack(rig, device, terminal):
    sign, _, body = device
    for number, phase in enumerate(("detected", "started", terminal), 1):
        data = signed({**body, "receipt_id": f"{number:032x}", "phase": phase}, sign)
        response = post(rig, data)
        assert response.status_code == 200
        assert response.json() == response_for(data)
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["pragma"] == "no-cache"
        assert counts(rig) == (number, 1, 0)
    # An earlier exact event is still acknowledged, not applied a second time or regressed.
    original = signed({**body, "receipt_id": f"{1:032x}"}, sign)
    assert post(rig, original).json() == response_for(original)
    assert rig.relay.device_beacons.for_key("phone", body["key"])[0]["phase"] == terminal
    assert not rig.writer.writes
    assert not rig.store.beacons_for([body["key"]])[body["key"]]


@pytest.mark.parametrize("field,value", [
    ("version", "speaker-test.v1"), ("workspace", {"id": "foreign", "endpoint": "https://s3.invalid", "bucket": "bucket", "region": "us-east-1"}),
    ("device", "second"), ("enrollment", "A" * 43), ("fingerprint", "0000-" * 7 + "0000"),
    ("route", "https://relay.example.com/v1/speaker-test/report"), ("channel", "other"),
    ("key", "phone/replacement.say"), ("last_modified", NEW_GENERATION), ("phase", "finished"),
    ("receipt_id", "2" * 32), ("at", "2026-11-30T16:00:03.000Z"), ("app_version", "tampered"),
    ("error", "tampered"), ("clock_skew_ms", 1),
])
def test_signature_binds_every_receipt_field(rig, device, field, value):
    _, _, body = device
    assert post(rig, {**body, field: value}).status_code == 403
    assert counts(rig) == (0, 0, 0)


@pytest.mark.parametrize("change", [
    {"device": "second"}, {"enrollment": "A" * 43}, {"fingerprint": "0000-" * 7 + "0000"},
    {"workspace": {"id": "foreign", "endpoint": "https://s3.invalid", "bucket": "bucket", "region": "us-east-1"}},
    {"route": "https://relay.example.com" + DISCONNECT_PATH}, {"channel": "other", "key": "other/f.say"},
    {"channel": "alarm", "key": "alarm/f.say"}, {"channel": "replies", "key": "replies/f.say"},
])
def test_correct_signature_cannot_widen_enrolled_binding(rig, device, change):
    sign, _, body = device
    response = post(rig, signed({**body, **change}, sign))
    assert response.status_code == 403
    assert response.json() == {"error": {"code": "device_beacon_refused", "message": "device receipt refused"}}
    assert counts(rig) == (0, 0, 0)


@pytest.mark.parametrize("selector", ["id", "endpoint", "bucket", "region"])
def test_exact_workspace_member_is_authorized_not_only_id(rig, device, selector):
    sign, _, body = device
    ws = {**body["workspace"], selector: "foreign"}
    assert post(rig, signed({**body, "workspace": ws}, sign)).status_code == 403
    assert counts(rig) == (0, 0, 0)


@pytest.mark.parametrize("credential", [TOKEN, BEACON_TOKEN, "fixture-reader-key", "fixture-reader-secret", "locator"])
def test_reader_owner_shared_or_locator_cannot_replace_device_proof(rig, device, credential):
    _, _, body = device
    body.pop("signature")
    if credential == "locator":
        credential = body["enrollment"]
    response = post(rig, body, headers={"Authorization": "Bearer " + credential})
    assert response.status_code == 403
    assert counts(rig) == (0, 0, 0)


def test_agent_token_and_forged_key_refused_no_status_leaks(rig, device, caplog):
    sign, _, body = device
    output = rig.private / "agent.token"
    rig.control.issue(TOKEN, "agent", ["phone"], receipts=True, alarm=False, expires_at=None, output=output)
    token = output.read_text().strip()
    bad = signed(body, ed25519.Ed25519PrivateKey.generate())
    response = post(rig, bad, headers={"Authorization": "Bearer " + token})
    assert response.status_code == 403
    assert counts(rig) == (0, 0, 0)
    logs = "\n".join(record.getMessage() for record in caplog.records)
    assert token not in logs and body["enrollment"] not in logs and bad["signature"] not in logs
    assert "fixture-reader" not in response.text and "second" not in response.text


@pytest.mark.parametrize("url", ["http://relay.example.com", "https://evil.invalid", "https://relay.example.com.evil.invalid"])
def test_actual_scheme_origin_and_untrusted_forwarded_headers(rig, device, url):
    assert post(rig, device[2], url=url, headers={"Forwarded": "proto=https;host=relay.example.com",
                                               "X-Forwarded-Proto": "https", "X-Forwarded-Host": "relay.example.com"}).status_code == 403
    assert counts(rig) == (0, 0, 0)


@pytest.mark.parametrize("mode", ["header", "query", "media"])
def test_workspace_query_and_media_refusal(rig, device, mode):
    kwargs = {"headers": {"X-Earshot-Workspace": "foreign"}} if mode == "header" else {}
    path = PATH + "?workspace=ws" if mode == "query" else PATH
    if mode == "media":
        kwargs = {"headers": {"Content-Type": "text/plain"}}
    assert post(rig, device[2], path=path, **kwargs).status_code == 403
    assert counts(rig) == (0, 0, 0)


def test_retry_concurrency_restart_and_changed_identity(rig, device):
    sign, _, body = device
    barrier = threading.Barrier(8)
    def attempt(_):
        instance = DeviceBeacons(Control(rig.settings.control_db, rig.settings))
        barrier.wait(5)
        return instance.record_report(body)
    with ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(attempt, range(8)))
    assert all(o == response_for(body) for o in outcomes)
    assert counts(rig) == (1, 1, 0)
    restarted = Relay(rig.settings, rig.store, rig.writer)
    assert restarted.device_beacons.record_report(json.loads(json.dumps(body))) == outcomes[0]
    assert counts(rig) == (1, 1, 0)
    for field, value in [("phase", "started"), ("at", NEW_GENERATION), ("last_modified", NEW_GENERATION), ("error", "changed")]:
        assert post(rig, signed({**body, field: value}, sign)).status_code == 409
    assert counts(rig) == (1, 1, 0)


@pytest.mark.parametrize("first,next_phase", [("started", "detected"), ("finished", "started"),
    ("finished", "failed"), ("finished", "missed"), ("failed", "finished"), ("failed", "missed"),
    ("missed", "failed"), ("missed", "finished"), ("detected", "detected")])
def test_progress_never_regresses_or_replaces_phase_or_terminal(rig, device, first, next_phase):
    sign, _, body = device
    assert post(rig, signed({**body, "phase": first}, sign)).status_code == 200
    assert post(rig, signed({**body, "phase": next_phase, "receipt_id": "2" * 32}, sign)).status_code == 409
    assert counts(rig) == (1, 1, 0)
    assert rig.relay.device_beacons.for_key("phone", body["key"])[0]["phase"] == first


def test_competing_terminals_have_one_transactional_winner(rig, device):
    sign, _, body = device
    barrier = threading.Barrier(3)
    def attempt(phase):
        data = signed({**body, "phase": phase, "receipt_id": {"finished": "2", "failed": "3", "missed": "4"}[phase] * 32}, sign)
        barrier.wait(5)
        try:
            return DeviceBeacons(rig.control).record_report(data)
        except ReceiptConflict:
            return None
    with ThreadPoolExecutor(max_workers=3) as pool:
        assert sum(o is not None for o in pool.map(attempt, ["finished", "failed", "missed"])) == 1
    assert counts(rig) == (1, 1, 0)


def test_replacement_generation_separate_from_old_and_legacy_receipts(rig, device):
    sign, _, body = device
    # Retention runs on app startup; keep it on the fixture timeline, not wall time.
    rig.relay.clock = lambda: datetime.fromisoformat(AT.replace("Z", "+00:00"))
    rig.store.add_message(id="msg_fixture", created_at=GENERATION, channel="phone", type="text", speech="device",
                          key=body["key"], bytes=1, text_chars=1)
    assert post(rig, signed({**body, "phase": "finished"}, sign)).status_code == 200
    new = signed({**body, "receipt_id": "2" * 32, "last_modified": NEW_GENERATION}, sign)
    assert post(rig, new).status_code == 200
    # Old terminal retry cannot advance the new generation, even though the key is identical.
    assert post(rig, signed({**body, "phase": "finished"}, sign)).status_code == 200
    receipt = rig.relay.get_message("msg_fixture")
    assert receipt["status"] in ("stored", "unconfirmed") and receipt["devices"] == []
    assert [(r["last_modified"], r["phase"]) for r in receipt["paired_reports"]] == [
        (GENERATION, "finished"), (NEW_GENERATION, "detected")]
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as api:
        legacy = {k: body[k] for k in ("channel", "key", "phase", "at", "last_modified", "device", "app_version")}
        legacy["phase"] = "failed"
        assert api.post("/v1/beacons/" + BEACON_TOKEN, json=legacy).status_code == 200
        response = api.get("/v1/messages/msg_fixture", headers={"Authorization": "Bearer " + TOKEN})
        assert response.status_code == 200
        assert response.json()["status"] == "failed"
        assert response.json()["paired_reports"] == receipt["paired_reports"]
        recent = api.get("/v1/messages", headers={"Authorization": "Bearer " + TOKEN})
        assert recent.json()["items"][0]["paired_reports"] == receipt["paired_reports"]
    assert counts(rig) == (2, 2, 0)


@pytest.mark.parametrize("mutation", ["revoked", "disconnected"])
def test_revoked_disconnected_denied_before_and_after_restart_even_exact_retry(rig, device, mutation):
    sign, _, body = device
    assert rig.relay.device_beacons is not None
    assert post(rig, body).status_code == 200
    if mutation == "revoked":
        rig.pairing.revoke(TOKEN, "speaker")
    else:
        disconnect = {k: body[k] for k in ("version", "workspace", "device", "enrollment", "fingerprint")}
        disconnect = signed({**disconnect, "route": rig.settings.public_url + DISCONNECT_PATH}, sign, disconnect=True)
        assert post(rig, disconnect, path=DISCONNECT_PATH).json() == {"version": VERSION, "device": "speaker", "disconnected": True}
        assert post(rig, disconnect, path=DISCONNECT_PATH).status_code == 200
    expected = counts(rig)
    assert post(rig, body).status_code == 403
    restarted = Relay(rig.settings, rig.store, rig.writer)
    with TestClient(create_app(restarted, mcp=False), base_url=rig.settings.public_url) as api:
        assert api.post(PATH, json=body).status_code == 403
    assert counts(rig) == expected


def test_revoke_serialized_against_receipt_commit(rig, device, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    original = rig.relay.device_beacons._authorize
    def held(db, data, **kwargs):
        result = original(db, data, **kwargs)
        entered.set()
        assert release.wait(3)
        return result
    monkeypatch.setattr(rig.relay.device_beacons, "_authorize", held)
    with ThreadPoolExecutor(max_workers=2) as pool:
        receipt = pool.submit(rig.relay.device_beacons.record_report, device[2])
        assert entered.wait(2)
        revoked = pool.submit(rig.pairing.revoke, TOKEN, "speaker")
        try:
            with pytest.raises(TimeoutError):
                revoked.result(.1)
        finally:
            release.set()
        assert receipt.result(3) == response_for(device[2])
        revoked.result(3)
    assert post(rig, device[2]).status_code == 403
    assert counts(rig) == (1, 1, 0)


BAD_VALUES = [None, True, 1, 1.5, [], {}, "", "\u00e9", "\n", "x" * 4096]
@pytest.mark.parametrize("field", ["version", "workspace", "device", "enrollment", "fingerprint", "route", "receipt_id",
                                   "channel", "key", "last_modified", "phase", "at", "app_version", "signature", "error", "clock_skew_ms"])
@pytest.mark.parametrize("value", BAD_VALUES)
def test_wrong_types_and_ranges_have_no_internal_error_or_mutation(rig, device, field, value):
    _, _, body = device
    response = post(rig, {**body, field: value})
    assert response.status_code in (403, 413)
    assert counts(rig) == (0, 0, 0)


@pytest.mark.parametrize("change", [
    {"receipt_id": "A" * 32}, {"enrollment": "A" * 42}, {"device": "a" * 65}, {"channel": "a" * 33},
    {"key": "phone/../f.say"}, {"key": "phone//f.say"}, {"key": "phone/"}, {"key": "other/f.say"},
    {"at": "1999-12-31T23:59:59.999Z"}, {"at": "2100-01-01T00:00:00.000Z"},
    {"last_modified": "2026-11-31T00:00:00.000Z"}, {"last_modified": "2026-11-30T16:00:00Z"},
    {"last_modified": "2026-11-30T17:00:00.000+01:00"}, {"clock_skew_ms": 86_400_001},
    {"clock_skew_ms": -86_400_001}, {"clock_skew_ms": 1.0}, {"app_version": "x" * 81},
    {"error": "x" * 301}, {"extra": "ignored?"}, {"phase": "heartbeat"}, {"phase": "skipped"},
])
def test_correctly_signed_invalid_boundaries_refused(rig, device, change):
    sign, _, body = device
    assert post(rig, signed({**body, **change}, sign)).status_code == 403
    assert counts(rig) == (0, 0, 0)


@pytest.mark.parametrize("clock_skew", [-86_400_000, 86_400_000])
def test_inclusive_validation_boundaries(rig, device, clock_skew):
    sign, _, body = device
    data = signed({**body, "at": "2000-01-01T00:00:00.000Z", "last_modified": "2099-12-31T23:59:59.999Z",
                   "clock_skew_ms": clock_skew, "app_version": "x" * 80, "error": "x" * 300,
                   "key": "phone/" + "x" * 506}, sign)
    assert post(rig, data).status_code == 200
    assert counts(rig) == (1, 1, 0)


@pytest.mark.parametrize("raw", [b"[]", b"null", b"{", b"\xff", b'{"x":NaN}', b'{"version":1,"version":1}',
    b'{"workspace":{"id":"a","id":"b"}}', b"[" * 2000 + b"]" * 2000])
def test_malformed_duplicate_nested_and_deep_json(rig, raw):
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as api:
        response = api.post(PATH, content=raw, headers={"Content-Type": "application/json"})
    assert response.status_code == 403
    assert counts(rig) == (0, 0, 0)


def test_declared_and_streamed_cap_and_exact_cap_acceptance(rig, device):
    body = canonical(device[2])
    exact = body + b" " * (MAX_BODY_BYTES - len(body))
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as api:
        headers = {"Content-Type": "application/json"}
        assert api.post(PATH, content=exact, headers=headers).status_code == 200
        assert api.post(PATH, content=exact + b" ", headers=headers).status_code == 413
        assert api.post(PATH, content=iter([exact, b" "]), headers=headers).status_code == 413
        # Also refuse oversized declarations before reading a short body.
        assert api.post(PATH, content=body, headers={**headers, "Content-Length": "8193"}).status_code == 413
    assert counts(rig) == (1, 1, 0)


def test_database_lock_is_refusal_and_recovers_without_event_loop_starvation(rig, device, monkeypatch):
    actual_connect = rig.relay.control.connect
    def short_connect():
        db = actual_connect()
        db.execute("PRAGMA busy_timeout=250")
        return db
    monkeypatch.setattr(rig.relay.control, "connect", short_connect)
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as api:
        with closing(rig.control.connect()) as lock:
            lock.execute("BEGIN IMMEDIATE")
            with ThreadPoolExecutor(max_workers=1) as pool:
                waiting = pool.submit(api.post, PATH, json=device[2])
                assert api.get("/healthz").status_code == 200
                assert waiting.result(2).status_code == 403
            lock.rollback()
        assert api.post(PATH, json=device[2]).status_code == 200
    assert counts(rig) == (1, 1, 0)


def test_openapi_closed_schemas_match_success_and_validation(rig, device):
    schema = request_schema()
    Draft202012Validator(schema).validate(device[2])
    doc = openapi_document(rig.relay)
    for path in (PATH, DISCONNECT_PATH):
        operation = doc["paths"][path]["post"]
        assert set(operation["responses"]) >= {"200", "403", "409", "413"}
        assert operation["requestBody"]["content"]["application/json"]["schema"]["additionalProperties"] is False
    response = post(rig, device[2]).json()
    Draft202012Validator(doc["paths"][PATH]["post"]["responses"]["200"]["content"]["application/json"]["schema"]).validate(response)


@contextmanager
def tls_relay(rig):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(datetime.now(timezone.utc) - timedelta(minutes=1))
            .not_valid_after(datetime.now(timezone.utc) + timedelta(hours=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True).sign(key, hashes.SHA256()))
    cert_path, key_path = rig.private / "receipt-ca.pem", rig.private / "receipt-key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    key_path.chmod(0o600)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(8)
    endpoint = f"https://localhost:{sock.getsockname()[1]}"
    settings = replace(rig.settings, public_url=endpoint)
    relay = Relay(settings, rig.store, rig.writer)
    pairing = Pairing(relay.control)
    config = uvicorn.Config(create_app(relay, mcp=False), log_config=None, access_log=False,
                            ssl_certfile=str(cert_path), ssl_keyfile=str(key_path), proxy_headers=False)
    server = uvicorn.Server(config)
    thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 5
        while not server.started and time.monotonic() < deadline:
            time.sleep(.01)
        assert server.started
        yield endpoint, cert_path, relay, pairing
    finally:
        server.should_exit = True
        thread.join(5)
        sock.close()
        assert not thread.is_alive()


@pytest.mark.parametrize("terminal", ["finished", "failed", "missed"])
def test_real_tls_reference_api_durable_retry_offline_and_revoke(rig, terminal):
    # This is the reference client, NOT the EARS-73 CLI (AC5 remains a separate gate).
    with tls_relay(rig) as (endpoint, ca, relay, pairing):
        ref, sign, _, transcript = claim(pairing)
        pairing.approve(TOKEN, ref, fingerprint(transcript), rig.handoff)
        from earshot_relay.pairing import proof_bytes as pair_proof
        pairing.redeem(ref, fingerprint(transcript), encode(sign.sign(pair_proof("redeem", transcript))))
        client = DeviceBeaconClient(transcript, sign, trusted_origin=endpoint, ca_file=str(ca))
        prepared = {}
        for number, phase in enumerate(["detected", "started", terminal], 1):
            prepared = client.prepare(receipt_id=f"{number:032x}", channel="phone", key="phone/tls.say",
                                      last_modified=GENERATION, phase=phase, at=AT, app_version="reference")
            assert client.post(prepared) == response_for(prepared)
        outbox = rig.private / "outbox.json"
        outbox.write_bytes(canonical(prepared))
        outbox.chmod(0o600)
        assert client.post(prepared) == response_for(prepared)
        assert client.post(json.loads(outbox.read_bytes())) == response_for(prepared)
        client.close()
        restored = DeviceBeaconClient(transcript, sign, trusted_origin=endpoint, ca_file=str(ca))
        assert restored.post(json.loads(outbox.read_bytes())) == response_for(prepared)
        pairing.revoke(TOKEN, "speaker")
        with pytest.raises(DeviceBeaconRefused) as denied:
            restored.post(prepared)
        assert denied.value.status_code == 403
        restored.close()
        assert counts(rig) == (3, 1, 0)
        untrusted = DeviceBeaconClient(transcript, sign, trusted_origin=endpoint)
        try:
            with pytest.raises(httpx.ConnectError):
                untrusted.post(prepared)
        finally:
            untrusted.close()
        # Hostname mismatch remains a real TLS error with the correct private CA.
        with httpx.Client(verify=ssl.create_default_context(cafile=str(ca)), trust_env=False) as http:
            with pytest.raises(httpx.ConnectError):
                http.get(endpoint.replace("localhost", "127.0.0.1") + "/healthz")
    offline = DeviceBeaconClient(transcript, sign, trusted_origin=endpoint, ca_file=str(ca), timeout=.2)
    try:
        # After fixture listener teardown this must fail at the guarded destination, never fallback.
        with pytest.raises((httpx.ConnectError, RuntimeError)):
            offline.post(prepared)
    finally:
        offline.close()


@pytest.mark.parametrize("status,reply", [(307, {}), (403, {}), (409, {}), (413, {}), (200, {"ok": True}), (200, None), (200, [])])
def test_reference_client_refuses_redirects_and_nonmatching_ack(rig, device, status, reply):
    sign, transcript, _ = device
    requests = []
    def transport(request):
        requests.append(request)
        assert request.url.path == PATH and "authorization" not in request.headers
        return httpx.Response(status, stream=httpx.ByteStream(json.dumps(reply).encode()),
                              headers={"Location": "https://evil.invalid"} if status == 307 else {})
    client = DeviceBeaconClient(transcript, sign, trusted_origin=rig.settings.public_url, transport=httpx.MockTransport(transport))
    try:
        with pytest.raises(Exception):
            client.report(receipt_id="a" * 32, channel="phone", key="phone/f.say", last_modified=GENERATION,
                          phase="finished", at=AT, app_version="reference")
        assert len(requests) == 1
    finally:
        client.close()
