"""Service-free pairing exchanges, adversarial proofs, persistence and real loopback TLS."""
from __future__ import annotations

import json
import os
import ssl
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, x25519
from cryptography.x509.oid import NameOID
from starlette.testclient import TestClient

from earshot_relay.api import create_app
from earshot_relay.cli import main
from earshot_relay.config import load_settings
from earshot_relay.control import Control, ControlError
from earshot_relay.pairing import (Pairing, VERSION, TEST_TEXT, encode, fingerprint, open_envelope,
                                  proof_bytes, report_proof, test_proof as make_test_proof)
from earshot_relay.pairing_client import PairingClient
from earshot_relay.service import Relay
from earshot_relay.store import Store
from .conftest import TOKEN, base_env


class Writer:
    def __init__(self):
        self.writes = []
        self.fail = False
        self.entered = threading.Event()
        self.release = None

    def put(self, key, body, content_type):
        self.entered.set()
        if self.release:
            assert self.release.wait(3)
        self.writes.append((key, body, content_type))
        if self.fail:
            raise OSError("fixture uncertain provider result")


@pytest.fixture
def rig(tmp_path, moto_endpoint):
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    settings = load_settings(base_env(moto_endpoint, str(private / "data"),
                                    EARSHOT_RELAY_CHANNELS="phone,other,alarm",
                                    EARSHOT_RELAY_CONTROL_DB=str(private / "control.db"),
                                    EARSHOT_RELAY_PUBLIC_URL="https://relay.example.com"), check_ffmpeg=False)
    contract = {"version": "control.v1", "workspace": {"id": "ws", "endpoint": settings.s3_endpoint,
                "bucket": settings.bucket, "region": settings.region},
                "channels": [{"id": c, "name": c, "workspace_id": "ws"} for c in ["phone", "other", "alarm"]],
                "agents": [{"id": "agent", "workspace_id": "ws"}],
                "devices": [{"id": d, "workspace_id": "ws"} for d in ["speaker", "second"]]}
    control = Control.initialize(settings.control_db, settings, contract, TOKEN)
    writer = Writer()
    store = Store(settings.db_path)
    relay = Relay(settings, store, writer)
    pairing = Pairing(control)
    value = {"version": 1, "provider": "minio", "workspace": "ws", "endpoint": settings.s3_endpoint,
             "region": settings.region, "bucket": settings.bucket, "role": "reader", "device": "speaker",
             "channels": ["phone"], "access_key": "fixture-reader-key", "secret_key": "fixture-reader-secret"}
    handoff = private / "reader-speaker.json"
    handoff.write_text(json.dumps(value))
    handoff.chmod(0o600)
    yield SimpleNamespace(settings=settings, control=control, writer=writer, store=store, relay=relay,
                          pairing=pairing, handoff=handoff, value=value, private=private)
    store.close()


def claim(pairing, device="speaker"):
    locator = pairing.start(TOKEN, device, ["phone"])
    ref = locator["session"]
    sign = ed25519.Ed25519PrivateKey.generate()
    enc = x25519.X25519PrivateKey.generate()
    transcript = dict(pairing.discover(ref), signing_key=encode(sign.public_key().public_bytes_raw()),
                      encryption_key=encode(enc.public_key().public_bytes_raw()))
    reply = pairing.claim(ref, transcript["signing_key"], transcript["encryption_key"],
                          encode(sign.sign(proof_bytes("claim", transcript))))
    assert reply == {"transcript": transcript, "fingerprint": fingerprint(transcript)}
    return ref, sign, enc, transcript


def approved(rig):
    ref, sign, enc, transcript = claim(rig.pairing)
    rig.pairing.approve(TOKEN, ref, fingerprint(transcript), rig.handoff)
    return ref, sign, enc, transcript


def enrolled(rig):
    ref, sign, enc, transcript = approved(rig)
    envelope = rig.pairing.redeem(ref, fingerprint(transcript), encode(sign.sign(proof_bytes("redeem", transcript))))
    assert open_envelope(enc, transcript, envelope)["reader"] == rig.value
    return ref, sign, enc, transcript


def test_legitimate_encrypted_exchange_and_no_plaintext_persistence(rig, caplog):
    ref, sign, enc, transcript = approved(rig)
    inspect = rig.pairing.inspect(TOKEN, ref)
    assert inspect["fingerprint"] == fingerprint(transcript)
    assert "fixture-reader" not in json.dumps(inspect)
    data = Path(rig.settings.control_db).read_bytes()
    assert b"fixture-reader-secret" not in data and b"fixture-reader-key" not in data
    envelope = rig.pairing.redeem(ref, fingerprint(transcript), encode(sign.sign(proof_bytes("redeem", transcript))))
    assert "fixture-reader" not in json.dumps(envelope)
    result = open_envelope(enc, transcript, envelope)
    assert result == {"reader": rig.value, "enrollment": ref, "test_protocol": "speaker-test.v1"}
    assert not caplog.records
    with pytest.raises(Exception):
        open_envelope(x25519.X25519PrivateKey.generate(), transcript, envelope)
    with pytest.raises(Exception):
        open_envelope(enc, dict(transcript, device="second"), envelope)


def test_opaque_locator_no_authority_and_owner_required(rig):
    locator = rig.pairing.start(TOKEN, "speaker", ["phone"])
    assert set(locator) == {"version", "endpoint", "session"}
    assert len(locator["session"]) == 43
    with pytest.raises(ControlError):
        rig.pairing.start("wrong", "speaker", ["phone"])
    with pytest.raises(ControlError):
        rig.pairing.inspect("wrong", locator["session"])
    with pytest.raises(ControlError):
        rig.pairing.approve("wrong", locator["session"], "anything", rig.handoff)
    with pytest.raises(ControlError):
        rig.pairing.redeem(locator["session"], "anything", encode(b"0" * 64))
    with pytest.raises(ControlError):
        rig.pairing.start(TOKEN, "unknown", ["phone"])
    with pytest.raises(ControlError):
        rig.pairing.start(TOKEN, "speaker", ["alarm"])
    with pytest.raises(ControlError):
        rig.pairing.start(TOKEN, "speaker", ["replies"])


@pytest.mark.parametrize("field,value", [("workspace", "foreign"), ("bucket", "foreign"), ("region", "foreign"),
    ("endpoint", "https://evil.example.invalid"), ("device", "second"), ("role", "writer"),
    ("channels", ["phone", "alarm"]), ("version", 2), ("provider", "other")])
def test_handoff_exact_binding_refused(rig, field, value):
    ref, _, _, transcript = claim(rig.pairing)
    handoff = dict(rig.value, **{field: value})
    rig.handoff.write_text(json.dumps(handoff))
    with pytest.raises(ControlError):
        rig.pairing.approve(TOKEN, ref, fingerprint(transcript), rig.handoff)
    assert rig.pairing.inspect(TOKEN, ref)["state"] == "claimed"


def test_protected_handoff_refuses_symlink_world_readable_and_duplicate_json(rig):
    ref, _, _, transcript = claim(rig.pairing)
    rig.handoff.chmod(0o644)
    with pytest.raises(ControlError):
        rig.pairing.approve(TOKEN, ref, fingerprint(transcript), rig.handoff)
    rig.handoff.chmod(0o600)
    link = rig.private / "link"
    link.symlink_to(rig.handoff)
    with pytest.raises(OSError):
        rig.pairing.approve(TOKEN, ref, fingerprint(transcript), link)
    rig.handoff.write_text('{"version":1,"version":1}')
    with pytest.raises(ControlError):
        rig.pairing.approve(TOKEN, ref, fingerprint(transcript), rig.handoff)


def test_key_substitution_and_stolen_session_cannot_approve_or_redeem(rig):
    ref, sign, enc, transcript = claim(rig.pairing)
    thief = ed25519.Ed25519PrivateKey.generate()
    changed_enc = dict(transcript, encryption_key=encode(x25519.X25519PrivateKey.generate().public_key().public_bytes_raw()))
    with pytest.raises(ControlError):
        rig.pairing.claim(ref, changed_enc["signing_key"], changed_enc["encryption_key"],
                          encode(sign.sign(proof_bytes("claim", transcript))))
    with pytest.raises(ControlError):
        rig.pairing.claim(ref, changed_enc["signing_key"], changed_enc["encryption_key"],
                          encode(sign.sign(proof_bytes("claim", changed_enc))))
    forged = dict(transcript, signing_key=encode(thief.public_key().public_bytes_raw()))
    with pytest.raises(ControlError):
        rig.pairing.claim(ref, forged["signing_key"], forged["encryption_key"],
                          encode(sign.sign(proof_bytes("claim", forged))))
    with pytest.raises(ControlError):
        rig.pairing.claim(ref, forged["signing_key"], forged["encryption_key"],
                          encode(thief.sign(proof_bytes("claim", forged))))
    with pytest.raises(ControlError):
        rig.pairing.approve(TOKEN, ref, fingerprint(forged), rig.handoff)
    rig.pairing.approve(TOKEN, ref, fingerprint(transcript), rig.handoff)
    with pytest.raises(ControlError):
        rig.pairing.redeem(ref, fingerprint(transcript), encode(thief.sign(proof_bytes("redeem", transcript))))
    with pytest.raises(ControlError):
        rig.pairing.redeem(ref, fingerprint(transcript), encode(sign.sign(proof_bytes("claim", transcript))))
    with pytest.raises(ControlError):
        rig.pairing.redeem(ref, "incorrect-comparison", encode(sign.sign(proof_bytes("redeem", transcript))))


def test_stolen_locator_first_claim_is_denial_only(rig):
    ref, sign, _, transcript = claim(rig.pairing)
    legitimate = dict(transcript, signing_key=encode(ed25519.Ed25519PrivateKey.generate().public_key().public_bytes_raw()))
    assert fingerprint(legitimate) != rig.pairing.inspect(TOKEN, ref)["fingerprint"]
    with pytest.raises(ControlError):
        rig.pairing.approve(TOKEN, ref, fingerprint(legitimate), rig.handoff)


def test_expiry_at_exact_five_minutes_and_clock_rollback(rig):
    now = [1000.0]
    rig.pairing.clock = lambda: now[0]
    ref, sign, _, transcript = approved(rig)
    assert transcript["expires_at"] - transcript["created_at"] == 300
    now[0] = 1300
    with pytest.raises(ControlError):
        rig.pairing.redeem(ref, fingerprint(transcript), encode(sign.sign(proof_bytes("redeem", transcript))))
    now[0] = 999
    with pytest.raises(ControlError):
        rig.pairing.discover(ref)


def test_restart_and_raced_redemption_single_winner(rig):
    ref, sign, enc, transcript = approved(rig)
    sig = encode(sign.sign(proof_bytes("redeem", transcript)))
    def attempt(_):
        pairing = Pairing(Control(rig.settings.control_db, rig.settings))
        try:
            return pairing.redeem(ref, fingerprint(transcript), sig)
        except ControlError:
            return None
    with ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = list(pool.map(attempt, range(6)))
    winners = [o for o in outcomes if o]
    assert len(winners) == 1
    assert open_envelope(enc, transcript, winners[0])["reader"] == rig.value
    assert attempt(0) is None
    with rig.control.connect() as db:
        row = db.execute("SELECT state,envelope FROM pairing_sessions WHERE ref=?", (ref,)).fetchone()
        assert tuple(row) == ("consumed", None)


def test_conflicting_sessions_cannot_replace_enrolled_key(rig):
    first = approved(rig)
    second = approved(rig)
    ref, sign, _, transcript = first
    rig.pairing.redeem(ref, fingerprint(transcript), encode(sign.sign(proof_bytes("redeem", transcript))))
    ref, sign, _, transcript = second
    with pytest.raises(ControlError):
        rig.pairing.redeem(ref, fingerprint(transcript), encode(sign.sign(proof_bytes("redeem", transcript))))


def test_one_bounded_test_retry_identity_and_only_own_device(rig):
    ref, sign, _, _ = enrolled(rig)
    request_id = "a" * 32
    sig = encode(sign.sign(make_test_proof("send", "speaker", ref, request_id)))
    first = rig.pairing.test(rig.relay, "speaker", ref, request_id, sig)
    assert first["state"] == "stored" and first["status"] == "stored"
    assert len(rig.writer.writes) == 1
    # The reported request identity is fixed, not a fresh random message on retries.
    from earshot_relay.pairing import canonical
    import hashlib
    assert first["message_id"] == "msg_" + hashlib.sha256(canonical(["speaker-test.v1", ref, request_id])).hexdigest()[:32]
    assert rig.writer.writes[0] == (f"phone/{first['message_id'][4:]}.say", TEST_TEXT.encode(), "text/plain; charset=utf-8")
    restarted = Pairing(Control(rig.settings.control_db, rig.settings))
    assert restarted.test(rig.relay, "speaker", ref, request_id, sig) == first
    assert len(rig.writer.writes) == 1
    key = rig.writer.writes[0][0]
    now = "2026-11-29T12:00:00.000Z"
    for device, phase in [("second", "finished"), ("speaker", "started")]:
        rig.store.add_beacon({"key": key, "channel": "phone", "phase": phase, "device": device,
                              "app_version": "fixture", "at": now}, now)
    # Shared legacy beacons cannot authenticate this result: only the enrolled key can.
    result_sig = encode(sign.sign(make_test_proof("result", "speaker", ref, request_id)))
    assert restarted.result(rig.relay, "speaker", ref, request_id, result_sig)["status"] == "stored"
    report_sig = encode(sign.sign(report_proof("speaker", ref, request_id, "started")))
    assert restarted.report("speaker", ref, request_id, "started", report_sig)["status"] == "started"
    result = restarted.result(rig.relay, "speaker", ref, request_id, result_sig)
    assert result["status"] == "started" and "second" not in json.dumps(result)
    assert set(result) == {"version", "request_id", "message_id", "state", "status"}
    with pytest.raises(ControlError):
        restarted.result(rig.relay, "second", ref, request_id, result_sig)
    with pytest.raises(ControlError):
        restarted.result(rig.relay, "speaker", ref, request_id, sig)
    other_id = "b" * 32
    with pytest.raises(ControlError):
        restarted.test(rig.relay, "speaker", ref, other_id,
                       encode(sign.sign(make_test_proof("send", "speaker", ref, other_id))))


def test_raced_test_and_uncertain_put_never_redispatch(rig):
    ref, sign, _, _ = enrolled(rig)
    request_id = "c" * 32
    sig = encode(sign.sign(make_test_proof("send", "speaker", ref, request_id)))
    rig.writer.fail = True
    def attempt(_):
        return Pairing(rig.control).test(rig.relay, "speaker", ref, request_id, sig)
    with ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = list(pool.map(attempt, range(6)))
    assert all(o["state"] == "attempted" and o["status"] == "unknown" for o in outcomes)
    assert len(rig.writer.writes) == 1
    rig.writer.fail = False
    assert attempt(0)["state"] == "attempted"
    assert len(rig.writer.writes) == 1


def test_revoke_future_pairing_test_and_restart(rig):
    ref, sign, _, _ = enrolled(rig)
    rig.pairing.revoke(TOKEN, "speaker")
    restarted = Pairing(Control(rig.settings.control_db, rig.settings))
    with pytest.raises(ControlError):
        restarted.start(TOKEN, "speaker", ["phone"])
    with pytest.raises(ControlError):
        restarted.test(rig.relay, "speaker", ref, "a" * 32,
                       encode(sign.sign(make_test_proof("send", "speaker", ref, "a" * 32))))
    assert not rig.writer.writes


def test_revoke_pending_approval_and_inflight_write_serializes(rig):
    ref, sign, _, _ = enrolled(rig)
    rig.writer.release = threading.Event()
    request_id = "d" * 32
    sig = encode(sign.sign(make_test_proof("send", "speaker", ref, request_id)))
    with ThreadPoolExecutor(max_workers=2) as pool:
        send = pool.submit(rig.pairing.test, rig.relay, "speaker", ref, request_id, sig)
        assert rig.writer.entered.wait(2)
        revoke = pool.submit(Pairing(rig.control).revoke, TOKEN, "speaker")
        time.sleep(.1)
        assert not revoke.done()
        rig.writer.release.set()
        assert send.result()["state"] == "stored"
        revoke.result()
    with pytest.raises(ControlError):
        rig.pairing.result(rig.relay, "speaker", ref, request_id,
                           encode(sign.sign(make_test_proof("result", "speaker", ref, request_id))))


def test_pending_session_revocation(rig):
    ref, sign, _, transcript = approved(rig)
    rig.pairing.revoke(TOKEN, "speaker")
    with pytest.raises(ControlError):
        rig.pairing.redeem(ref, fingerprint(transcript), encode(sign.sign(proof_bytes("redeem", transcript))))


@pytest.mark.parametrize("url", ["http://relay.example.com", "https://evil.example.com", "https://relay.example.com.evil.invalid"])
def test_api_refuses_hostile_or_plaintext_origin(rig, url):
    locator = rig.pairing.start(TOKEN, "speaker", ["phone"])
    with TestClient(create_app(rig.relay, mcp=False), base_url=url) as client:
        response = client.post("/v1/pairing/challenge", json=locator)
        assert response.status_code == 403


def test_api_strict_body_wrong_workspace_no_bearer_fallback_and_no_secrets(rig, caplog):
    import logging
    caplog.set_level(logging.INFO, logger="earshot_relay")
    locator = rig.pairing.start(TOKEN, "speaker", ["phone"])
    request = {"version": VERSION, "session": locator["session"]}
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as client:
        assert client.post("/v1/pairing/challenge", json=request).status_code == 200
        assert client.post("/v1/pairing/challenge", json=request,
                           headers={"X-Earshot-Workspace": "foreign"}).status_code == 403
        assert client.post("/v1/pairing/challenge", json=dict(request, workspace="foreign")).status_code == 403
        assert client.post("/v1/pairing/challenge?workspace=ws", json=request).status_code == 403
        assert client.post("/v1/pairing/claim", json=dict(request, signing_key="credential-shaped-bad")) .status_code == 403
        assert client.post("/v1/pairing/redeem", json=dict(request, fingerprint="bad", signature="bad"),
                           headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 403
        assert client.post("/v1/messages", json={"text": "no", "channel": "phone"},
                           headers={"Authorization": "Bearer " + locator["session"]}).status_code == 401
    logs = "\n".join(r.getMessage() for r in caplog.records)
    for secret in [TOKEN, "fixture-reader-secret", "fixture-reader-key", "credential-shaped-bad", locator["session"]]:
        assert secret not in logs


def test_client_rejects_redirect_untrusted_locator_and_workspace(rig):
    locator = rig.pairing.start(TOKEN, "speaker", ["phone"])
    kwargs = dict(trusted_origin=rig.settings.public_url, expected_workspace=rig.control.contract["workspace"],
                  expected_device="speaker", expected_channels=[rig.control.contract["channels"][0]])
    with pytest.raises(ControlError):
        PairingClient(dict(locator, endpoint="https://evil.invalid"), **kwargs)
    requests = []
    def redirect(request):
        requests.append(request)
        return httpx.Response(307, headers={"Location": "https://evil.invalid"})
    client = PairingClient(locator, transport=httpx.MockTransport(redirect), **kwargs)
    with pytest.raises(ControlError):
        client.claim()
    assert len(requests) == 1
    client.close()
    wrong = dict(rig.pairing.discover(locator["session"]), workspace={"id": "foreign"})
    client = PairingClient(locator, transport=httpx.MockTransport(lambda r: httpx.Response(200, json=wrong)), **kwargs)
    with pytest.raises(ControlError):
        client.claim()
    client.close()


def test_owner_cli_actual_entrypoint(rig, monkeypatch, capsys):
    env = base_env(rig.settings.s3_endpoint, str(rig.settings.data_dir),
                   EARSHOT_RELAY_CHANNELS="phone,other,alarm", EARSHOT_RELAY_CONTROL_DB=str(rig.settings.control_db),
                   EARSHOT_RELAY_PUBLIC_URL=rig.settings.public_url)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    def command(*args, owner=TOKEN):
        read_fd, write_fd = os.pipe()
        os.write(write_fd, (owner + "\n").encode())
        os.close(write_fd)
        try:
            return main(["admin", *args, "--owner-fd", str(read_fd)])
        finally:
            os.close(read_fd)
    assert command("pair-start", "--device", "speaker", "--channel", "phone") == 0
    locator = json.loads(capsys.readouterr().out)
    ref = locator["session"]
    sign = ed25519.Ed25519PrivateKey.generate()
    enc = x25519.X25519PrivateKey.generate()
    transcript = dict(rig.pairing.discover(ref), signing_key=encode(sign.public_key().public_bytes_raw()),
                      encryption_key=encode(enc.public_key().public_bytes_raw()))
    rig.pairing.claim(ref, transcript["signing_key"], transcript["encryption_key"], encode(sign.sign(proof_bytes("claim", transcript))))
    assert command("pair-inspect", f"--session={ref}") == 0
    assert json.loads(capsys.readouterr().out)["fingerprint"] == fingerprint(transcript)
    assert command("pair-approve", f"--session={ref}", "--fingerprint", fingerprint(transcript), "--reader-handoff", str(rig.handoff)) == 0
    assert not capsys.readouterr().out
    assert command("pair-revoke", "speaker") == 0
    assert command("pair-start", "--device", "second", "--channel", "phone", owner="invalid") == 1
    output = capsys.readouterr()
    assert "administration failed" in output.err
    assert rig.value["secret_key"] not in output.out + output.err


def test_real_authenticated_tls_exchange_and_hostname_refusal(rig):
    # Real sockets, real TLS certificate validation, actual API, no provider network calls.
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(datetime.now(timezone.utc) - timedelta(minutes=1))
            .not_valid_after(datetime.now(timezone.utc) + timedelta(hours=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True).sign(key, hashes.SHA256()))
    cert_path, key_path = rig.private / "test-ca.pem", rig.private / "test-key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                         serialization.NoEncryption()))
    key_path.chmod(0o600)
    import socket
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(8)
    port = sock.getsockname()[1]
    endpoint = f"https://localhost:{port}"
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
        locator = pairing.start(TOKEN, "speaker", ["phone"])
        kwargs = dict(trusted_origin=endpoint, expected_workspace=rig.control.contract["workspace"],
                      expected_device="speaker", expected_channels=[rig.control.contract["channels"][0]])
        untrusted = PairingClient(locator, **kwargs)
        with pytest.raises(httpx.ConnectError):
            untrusted.claim()
        untrusted.close()
        device = PairingClient(locator, ca_file=str(cert_path), **kwargs)
        display = device.claim()
        assert display == pairing.inspect(TOKEN, locator["session"])["fingerprint"]
        pairing.approve(TOKEN, locator["session"], display, rig.handoff)
        with pytest.raises(ControlError):
            device.redeem(compared_owner_fingerprint="not-compared")
        payload = device.redeem(compared_owner_fingerprint=display)
        assert payload["reader"] == rig.value
        with pytest.raises(ControlError):
            device.redeem(compared_owner_fingerprint=display)
        device.close()
        with httpx.Client(verify=ssl.create_default_context(cafile=str(cert_path)), trust_env=False) as client:
            with pytest.raises(httpx.ConnectError):
                client.get(f"https://127.0.0.1:{port}/healthz")
    finally:
        server.should_exit = True
        thread.join(5)
        sock.close()
        assert not thread.is_alive()


def test_actual_s3_adapter_writes_one_normal_object_and_retries_do_not_put(rig, s3_admin):
    from earshot_relay.storage import S3Writer
    ref, sign, _, _ = enrolled(rig)
    rig.relay.writer = S3Writer(rig.settings)
    request_id = "e" * 32
    sig = encode(sign.sign(make_test_proof("send", "speaker", ref, request_id)))
    first = rig.pairing.test(rig.relay, "speaker", ref, request_id, sig)
    assert first["state"] == "stored"
    key = f"phone/{first['message_id'][4:]}.say"
    assert s3_admin.get_object(Bucket=rig.settings.bucket, Key=key)["Body"].read() == TEST_TEXT.encode()
    assert Pairing(rig.control).test(rig.relay, "speaker", ref, request_id, sig) == first
    assert len([o for o in s3_admin.list_objects_v2(Bucket=rig.settings.bucket).get("Contents", []) if o["Key"] == key]) == 1


def test_authenticated_report_api_rejects_other_device_replays_and_regression(rig):
    ref, sign, _, _ = enrolled(rig)
    request_id = "f" * 32
    fields = {"version": "speaker-test.v1", "device": "speaker", "enrollment": ref, "request_id": request_id}
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as client:
        send = dict(fields, signature=encode(sign.sign(make_test_proof("send", "speaker", ref, request_id))))
        assert client.post("/v1/speaker-test/send", json=send).json()["state"] == "stored"
        assert client.post("/v1/speaker-test/send", json=dict(send, text="arbitrary", channel="alarm")).status_code == 403
        report = dict(fields, status="finished", signature=encode(sign.sign(report_proof("speaker", ref, request_id, "finished"))))
        assert client.post("/v1/speaker-test/report", json=dict(report, device="second")).status_code == 403
        assert client.post("/v1/speaker-test/report", json=dict(report, status="failed")).status_code == 403
        assert client.post("/v1/speaker-test/report", json=report).json()["status"] == "finished"
        assert client.post("/v1/speaker-test/report", json=report).json()["status"] == "finished"
        regress = dict(fields, status="started", signature=encode(sign.sign(report_proof("speaker", ref, request_id, "started"))))
        assert client.post("/v1/speaker-test/report", json=regress).status_code == 403
        result = dict(fields, signature=encode(sign.sign(make_test_proof("result", "speaker", ref, request_id))))
        assert client.post("/v1/speaker-test/result", json=result).json()["status"] == "finished"
        rig.pairing.revoke(TOKEN, "speaker")
        assert client.post("/v1/speaker-test/result", json=result).status_code == 403


def test_changed_relay_origin_invalidates_pending_session(rig):
    ref, sign, _, transcript = approved(rig)
    changed = replace(rig.settings, public_url="https://another.example.invalid")
    pairing = Pairing(Control(rig.settings.control_db, changed))
    with pytest.raises(ControlError):
        pairing.redeem(ref, fingerprint(transcript), encode(sign.sign(proof_bytes("redeem", transcript))))


def test_serve_cli_wires_authenticated_tls_without_changing_default(rig, monkeypatch):
    import uvicorn
    env = base_env(rig.settings.s3_endpoint, str(rig.settings.data_dir),
                   EARSHOT_RELAY_CHANNELS="phone,other,alarm", EARSHOT_RELAY_CONTROL_DB=str(rig.settings.control_db),
                   EARSHOT_RELAY_PUBLIC_URL=rig.settings.public_url)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    configs = []
    class FixtureServer:
        def __init__(self, config):
            configs.append(config)
        async def serve(self):
            return None
    monkeypatch.setattr(uvicorn, "Server", FixtureServer)
    assert main(["serve", "--tls-cert", "/private/fixture-cert", "--tls-key", "/private/fixture-key"]) == 0
    assert configs[-1].ssl_certfile == "/private/fixture-cert"
    assert configs[-1].ssl_keyfile == "/private/fixture-key"
    assert configs[-1].proxy_headers is False
    assert main(["serve"]) == 0
    assert configs[-1].ssl_certfile is None
    assert main(["serve", "--tls-cert", "/private/fixture-cert"]) == 1


def test_approved_restart_retains_expiry_and_cryptographic_binding(rig):
    ref, sign, enc, transcript = approved(rig)
    restarted = Pairing(Control(rig.settings.control_db, rig.settings))
    assert restarted.inspect(TOKEN, ref)["fingerprint"] == fingerprint(transcript)
    envelope = restarted.redeem(ref, fingerprint(transcript), encode(sign.sign(proof_bytes("redeem", transcript))))
    assert open_envelope(enc, transcript, envelope)["reader"] == rig.value


def test_signed_report_wrong_request_and_terminal_change_refused(rig):
    ref, sign, _, _ = enrolled(rig)
    request_id = "1" * 32
    sig = encode(sign.sign(make_test_proof("send", "speaker", ref, request_id)))
    rig.pairing.test(rig.relay, "speaker", ref, request_id, sig)
    thief = ed25519.Ed25519PrivateKey.generate()
    with pytest.raises(ControlError):
        rig.pairing.report("speaker", ref, request_id, "finished",
                           encode(thief.sign(report_proof("speaker", ref, request_id, "finished"))))
    other = "2" * 32
    with pytest.raises(ControlError):
        rig.pairing.report("speaker", ref, other, "finished",
                           encode(sign.sign(report_proof("speaker", ref, other, "finished"))))
    rig.pairing.report("speaker", ref, request_id, "finished",
                       encode(sign.sign(report_proof("speaker", ref, request_id, "finished"))))
    with pytest.raises(ControlError):
        rig.pairing.report("speaker", ref, request_id, "failed",
                           encode(sign.sign(report_proof("speaker", ref, request_id, "failed"))))
