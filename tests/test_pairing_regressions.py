"""Review regressions through the real owner CLI and concurrent HTTP admission."""
from __future__ import annotations

import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace

import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519, x25519
from starlette.testclient import TestClient

from earshot_relay.api import create_app
from earshot_relay.cli import main
from earshot_relay.config import RateLimit
from earshot_relay.control import Control, ControlError, canonical_endpoint
from earshot_relay.pairing import (Pairing, VERSION, encode, fingerprint, open_envelope,
                                   proof_bytes, test_proof as make_test_proof)
from earshot_relay.keys import ApiError
from earshot_relay.service import RateLimiter
from .conftest import TOKEN, base_env
from .test_pairing import claim, enrolled, rig
from .fixtures.ears65_handoff_contract import endpoint_url, expected_handoffs


def owner_env(monkeypatch, settings):
    env = base_env(settings.s3_endpoint, str(settings.data_dir),
                   EARSHOT_RELAY_CHANNELS="phone,other,alarm", EARSHOT_RELAY_CONTROL_DB=str(settings.control_db),
                   EARSHOT_RELAY_PUBLIC_URL=settings.public_url)
    for key, value in env.items():
        monkeypatch.setenv(key, value)


def owner_cli(*args):
    read_fd, write_fd = os.pipe()
    try:
        os.write(write_fd, (TOKEN + "\n").encode())
    finally:
        os.close(write_fd)
    try:
        return main(["admin", *args, "--owner-fd", str(read_fd)])
    finally:
        os.close(read_fd)


@pytest.mark.parametrize("endpoint", ["https://storage.example.invalid:443", "http://127.0.0.1:80",
                                      "http://[::1]:80", "https://storage.example.invalid:9443"])
def test_exact_ears65_default_port_handoff_owner_cli_roundtrip(rig, monkeypatch, capsys, endpoint):
    # Execute the unmodified, pinned producer contract functions, not a handwritten handoff.
    endpoint = endpoint_url(endpoint)
    settings = replace(rig.settings, s3_endpoint=endpoint, control_db=str(rig.private / "producer.db"))
    contract = json.loads(json.dumps(rig.control.contract))
    contract["workspace"]["endpoint"] = endpoint
    control = Control.initialize(settings.control_db, settings, contract, TOKEN)
    pairing = Pairing(control)
    ref, sign, enc, transcript = claim(pairing)
    identity = {"reader": True, "channels": ["phone"], "access_key": "producer-fixture-key",
                "secret_key": "producer-fixture-secret"}
    handoff = expected_handoffs({"workspace": "ws", "bucket": settings.bucket}, endpoint,
                               {"identities": {"reader-speaker": identity}})["reader-speaker.json"]
    path = rig.private / "producer-reader.json"
    path.write_text(json.dumps(handoff))
    path.chmod(0o600)
    before = path.read_bytes()
    assert handoff["endpoint"] == endpoint
    assert transcript["workspace"]["endpoint"] == canonical_endpoint(endpoint)
    owner_env(monkeypatch, settings)
    assert owner_cli("pair-approve", f"--session={ref}", "--fingerprint", fingerprint(transcript),
                     "--reader-handoff", str(path)) == 0
    output = capsys.readouterr()
    assert output.out == output.err == ""
    envelope = pairing.redeem(ref, fingerprint(transcript), encode(sign.sign(proof_bytes("redeem", transcript))))
    assert open_envelope(enc, transcript, envelope)["reader"] == handoff
    assert path.read_bytes() == before  # Canonical comparison must never rewrite the protected artifact.
    print(f"producer endpoint={endpoint}; binding={transcript['workspace']['endpoint']}; CLI=0; exact reader decrypted")


@pytest.mark.parametrize("endpoint", ["http://storage.example.invalid", "https://storage.example.invalid:444",
    "https://storage.example.invalid.attacker.invalid:443", "https://attacker@storage.example.invalid:443",
    "https://storage.example.invalid:443/path", "https://storage.example.invalid:443/../",
    "https://storage.example.invalid:443?x=1", "https://storage.example.invalid:443#x",
    "https://storage.example.invalid:0", "https://storage.example.invalid:",
    "https://storage.example.invalid:443\\attacker", "https://storage.example.invalid:443\n"])
def test_canonical_handoff_still_refuses_hostile_origin(rig, endpoint):
    settings = replace(rig.settings, s3_endpoint="https://storage.example.invalid:443",
                       control_db=str(rig.private / "hostile.db"))
    contract = json.loads(json.dumps(rig.control.contract))
    contract["workspace"]["endpoint"] = settings.s3_endpoint
    pairing = Pairing(Control.initialize(settings.control_db, settings, contract, TOKEN))
    ref, _, _, transcript = claim(pairing)
    rig.handoff.write_text(json.dumps(dict(rig.value, endpoint=endpoint)))
    with pytest.raises(ControlError):
        pairing.approve(TOKEN, ref, fingerprint(transcript), rig.handoff)
    assert pairing.inspect(TOKEN, ref)["state"] == "claimed"


@pytest.mark.parametrize("prefix", ["-", "--", "_", "A", "0"])
def test_generated_full_alphabet_session_actual_cli(rig, monkeypatch, capsys, prefix):
    ref = prefix + "A" * (43 - len(prefix))
    counts = []
    def generated(count):
        counts.append(count)
        return ref
    monkeypatch.setattr("earshot_relay.pairing.secrets.token_urlsafe", generated)
    owner_env(monkeypatch, rig.settings)
    assert owner_cli("pair-start", "--device", "speaker", "--channel", "phone") == 0
    assert json.loads(capsys.readouterr().out)["session"] == ref
    assert counts == [32, 32]  # Both session and challenge retain the full 256-bit request.
    sign, enc = ed25519.Ed25519PrivateKey.generate(), x25519.X25519PrivateKey.generate()
    transcript = dict(rig.pairing.discover(ref), signing_key=encode(sign.public_key().public_bytes_raw()),
                      encryption_key=encode(enc.public_key().public_bytes_raw()))
    rig.pairing.claim(ref, transcript["signing_key"], transcript["encryption_key"],
                      encode(sign.sign(proof_bytes("claim", transcript))))
    assert owner_cli("pair-inspect", f"--session={ref}") == 0
    assert json.loads(capsys.readouterr().out)["fingerprint"] == fingerprint(transcript)
    assert owner_cli("pair-approve", f"--session={ref}", "--fingerprint", fingerprint(transcript),
                     "--reader-handoff", str(rig.handoff)) == 0
    assert capsys.readouterr().out == ""
    envelope = rig.pairing.redeem(ref, fingerprint(transcript), encode(sign.sign(proof_bytes("redeem", transcript))))
    assert open_envelope(enc, transcript, envelope)["reader"] == rig.value
    print(f"generated prefix={prefix!r}; actual CLI start/inspect/approve=0; possession redemption succeeds")


def test_pairing_and_normal_api_share_atomic_one_send_budget(rig, monkeypatch):
    at_stamp, release, normal_entered = threading.Event(), threading.Event(), threading.Event()
    local = threading.local()
    def clock():
        if threading.current_thread().name.startswith("AnyIO worker thread"):
            local.count = getattr(local, "count", 0) + 1
            if local.count == 3:
                at_stamp.set()
                assert release.wait(5)
        return time.monotonic()
    rig.relay.limiter = RateLimiter(replace(rig.settings, rate_limit=RateLimit(1, 60)), clock)
    original_take = rig.relay.limiter.take
    def observed_take(channel):
        if not threading.current_thread().name.startswith("AnyIO worker thread"):
            normal_entered.set()
        return original_take(channel)
    monkeypatch.setattr(rig.relay.limiter, "take", observed_take)
    ref, sign, _, _ = enrolled(rig)
    request_id = "4" * 32
    body = {"version": "speaker-test.v1", "device": "speaker", "enrollment": ref,
            "request_id": request_id, "signature": encode(sign.sign(make_test_proof("send", "speaker", ref, request_id)))}
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as client:
        with ThreadPoolExecutor(max_workers=2) as pool:
            pairing_future = pool.submit(client.post, "/v1/speaker-test/send", json=body)
            try:
                assert at_stamp.wait(5)
                normal_future = pool.submit(client.post, "/v1/messages",
                    json={"text": "ordinary message", "channel": "phone"},
                    headers={"Authorization": "Bearer " + TOKEN})
                assert normal_entered.wait(5)
                # The contender has reached admission while the pairing stamp is
                # paused. It must wait for that shared critical section; the old
                # unsynchronized limiter returned 202 before we released it.
                with pytest.raises(TimeoutError):
                    normal_future.result(timeout=.1)
            finally:
                release.set()
            normal, pairing = normal_future.result(5), pairing_future.result(5)
        assert normal.status_code == 429
        assert pairing.status_code == 200 and pairing.json()["state"] == "stored"
        assert len(rig.writer.writes) == 1
        assert len(rig.relay.limiter.global_window.events) == 1
        assert client.post("/v1/speaker-test/send", json=body).json() == pairing.json()
        assert len(rig.writer.writes) == 1
    print("global 1/min: preempted pairing=200 stored; concurrent normal=429; writes=1; events=1; retry does not PUT")


def test_shared_global_alarm_admission_and_refunds_across_threads(rig):
    limiter = RateLimiter(replace(rig.settings, rate_limit=RateLimit(2, 60), alarm_rate_limit=RateLimit(1, 60)))
    barrier = threading.Barrier(8)
    def take(channel):
        barrier.wait(timeout=5)
        try:
            return channel, limiter.take(channel)
        except ApiError as error:
            assert error.status == 429
            return channel, None
    with ThreadPoolExecutor(max_workers=8) as pool:
        admissions = list(pool.map(take, ["phone", "phone"] + ["alarm"] * 6))
        accepted = [reservation for _, reservation in admissions if reservation is not None]
        assert 1 <= len(accepted) <= 2
        assert sum(channel == "alarm" and reservation is not None for channel, reservation in admissions) <= 1
        assert limiter.global_window is not None and limiter.alarm_window is not None
        assert len(limiter.global_window.events) == len(accepted)
        assert limiter.global_window.remaining() == 2 - len(accepted)
        list(pool.map(limiter.refund, accepted))
    assert limiter.global_window.remaining() == 2
    assert limiter.alarm_window.remaining() == 1 and not limiter.alarm_limited()
    assert all(stamp is not None for _, stamp in limiter.take("alarm"))
    with pytest.raises(ApiError) as denied:
        limiter.take("alarm")
    assert denied.value.status == 429
    assert limiter.global_window.remaining() == 1  # Alarm refusal must not consume global budget.
    print("shared threaded global/alarm admission bounded; cross-thread refunds restore both budgets; denied alarm reserves nothing")


def test_schema_lock_is_generic_pairing_refusal_then_recovers(rig, monkeypatch):
    locator = rig.pairing.start(TOKEN, "speaker", ["phone"])
    actual_connect = rig.relay.control.connect
    def short_connect():
        db = actual_connect()
        db.execute("PRAGMA busy_timeout=50")
        return db
    monkeypatch.setattr(rig.relay.control, "connect", short_connect)
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url,
                    raise_server_exceptions=False) as client:
        with closing(rig.control.connect()) as lock:
            lock.execute("BEGIN EXCLUSIVE")
            response = client.post("/v1/pairing/challenge", json={"version": VERSION, "session": locator["session"]})
            lock.rollback()
        recovered = client.post("/v1/pairing/challenge", json={"version": VERSION, "session": locator["session"]})
    assert response.status_code == 403
    assert response.json() == {"error": {"code": "pairing_refused", "message": "pairing request refused"}}
    assert recovered.status_code == 200
    print("exclusive schema lock: generic HTTP 403 pairing_refused; after unlock HTTP 200")
