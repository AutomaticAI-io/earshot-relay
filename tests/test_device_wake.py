"""Fixture-only wake API, registration and off-path sender checks."""
import asyncio
import json
import threading
import time
from contextlib import closing

import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519
from starlette.testclient import TestClient

from earshot_relay.api import create_app
from earshot_relay.device_wake import PATH, VERSION, WakeSender, endpoint_parts, proof_bytes, send_https
from earshot_relay.device_beacons import DISCONNECT_PATH, proof_bytes as beacon_proof
from earshot_relay.pairing import encode, fingerprint
from .conftest import TOKEN
from .test_pairing import rig, enrolled


def signed(data, key):
    data = {k: v for k, v in data.items() if k != "signature"}
    return {**data, "signature": encode(key.sign(proof_bytes(data)))}


@pytest.fixture
def device(rig):
    ref, sign, _, transcript = enrolled(rig)
    return sign, {"version": VERSION, "workspace": transcript["workspace"], "device": "speaker",
                  "enrollment": ref, "fingerprint": fingerprint(transcript), "route": rig.settings.public_url + PATH,
                  "sequence": 1, "endpoint": "https://push.example.test/private-token"}


def post(rig, body):
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as api:
        return api.post(PATH, json=body)


def test_registration_auth_replacement_removal_and_stale_replay(rig, device):
    key, data = device
    assert post(rig, signed(data, ed25519.Ed25519PrivateKey.generate())).status_code == 403
    assert post(rig, signed({**data, "device": "second"}, key)).status_code == 403
    response = post(rig, signed(data, key))
    assert response.status_code == 200 and response.json() == {"version": VERSION, "sequence": 1, "registered": True}
    assert "private-token" not in response.text
    assert post(rig, signed(data, key)).status_code == 403
    assert rig.relay.device_wake.followers({"other"}) == [(data["enrollment"], 1)]
    assert post(rig, signed({**data, "sequence": 2, "channels": []}, key)).status_code == 200
    assert rig.relay.device_wake.followers({"phone"}) == []
    assert post(rig, signed({**data, "sequence": 3, "channels": ["other"]}, key)).status_code == 403
    assert post(rig, signed({**data, "sequence": 3, "channels": ["phone"]}, key)).status_code == 200
    assert rig.relay.device_wake.followers({"other"}) == []
    assert len(rig.relay.device_wake.followers({"phone"})) == 1
    assert post(rig, signed({**data, "sequence": 4, "endpoint": None}, key)).status_code == 200
    assert rig.relay.device_wake.current(data["enrollment"], 3, {"phone"}) is None
    assert post(rig, signed({**data, "sequence": 3}, key)).status_code == 403
    with closing(rig.control.connect()) as db:
        assert tuple(db.execute("SELECT endpoint,channels FROM device_wake").fetchone()) == (None, None)


@pytest.mark.parametrize("method", ["revoke", "disconnect"])
def test_cleanup_blocks_queued_old_registration(rig, device, method):
    key, data = device
    assert post(rig, signed(data, key)).status_code == 200
    if method == "revoke":
        rig.pairing.revoke(TOKEN, "speaker")
    else:
        body = {k: data[k] for k in ("workspace", "device", "enrollment", "fingerprint")}
        body |= {"version": "device-beacon.v1", "route": rig.settings.public_url + DISCONNECT_PATH}
        body["signature"] = encode(key.sign(beacon_proof(body, disconnect=True)))
        with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as api:
            assert api.post(DISCONNECT_PATH, json=body).status_code == 200
    assert rig.relay.device_wake.current(data["enrollment"], 1, {"phone"}) is None
    assert post(rig, signed({**data, "sequence": 2}, key)).status_code == 403
    with closing(rig.control.connect()) as db:
        assert tuple(db.execute("SELECT endpoint,channels FROM device_wake").fetchone()) == (None, None)


def test_async_postcommit_filter_coalesce_and_failure(rig, device):
    key, data = device
    assert post(rig, signed({**data, "channels": ["phone"]}, key)).status_code == 200
    called = threading.Event()
    sent = []
    def fake(endpoint, counter):
        sent.append((endpoint, counter))
        called.set()
        raise OSError("secret should not be logged")
    rig.relay.wake_sender = WakeSender(rig.relay.device_wake, fake)
    async def sends():
        await rig.relay._put("other/a.say", b"private message", "text/plain")
        await rig.relay._put("phone/a.say", b"private message", "text/plain")
        await rig.relay._put("phone/b.say", b"private message", "text/plain")
    before = time.monotonic()
    asyncio.run(sends())
    assert time.monotonic() - before < 0.5
    assert called.wait(3)
    assert len(sent) == 1 and sent[0][1] == 1
    rig.writer.fail = True
    with pytest.raises(OSError):
        asyncio.run(rig.relay._put("phone/fail.say", b"x", "text/plain"))
    time.sleep(.65)
    assert len(sent) == 1


def test_sender_rechecks_replaced_registration(rig, device):
    key, data = device
    assert post(rig, signed(data, key)).status_code == 200
    selected, release = threading.Event(), threading.Event()
    registry = rig.relay.device_wake
    class PausedRegistry:
        def followers(self, channels):
            result = registry.followers(channels)
            selected.set()
            assert release.wait(3)
            return result
        def current(self, *args):
            return registry.current(*args)
    sent = []
    sender = WakeSender(PausedRegistry(), lambda *args: sent.append(args))
    sender.schedule("phone")
    assert selected.wait(3)
    try:
        assert post(rig, signed({**data, "sequence": 2, "endpoint": "https://push.example.test/new"}, key)).status_code == 200
    finally:
        release.set()
    worker = sender.worker
    assert worker is not None
    worker.join(4)
    assert not worker.is_alive()
    assert sent == []


def test_two_enrollments_cannot_mutate_each_other(rig, device):
    from .test_pairing import claim
    key, data = device
    ref, other_key, _, transcript = claim(rig.pairing, "second")
    rig.handoff.write_text(json.dumps({**rig.value, "device": "second"}))
    rig.pairing.approve(TOKEN, ref, fingerprint(transcript), rig.handoff)
    from earshot_relay.pairing import proof_bytes as pairing_proof
    rig.pairing.redeem(ref, fingerprint(transcript), encode(other_key.sign(pairing_proof("redeem", transcript))))
    second = {**data, "device": "second", "enrollment": ref, "fingerprint": fingerprint(transcript),
              "endpoint": "https://push.example.test/second"}
    assert post(rig, signed(data, key)).status_code == 200
    assert post(rig, signed(second, other_key)).status_code == 200
    assert post(rig, signed({**second, "sequence": 2, "endpoint": None}, key)).status_code == 403
    assert len(rig.relay.device_wake.followers({"phone"})) == 2


def test_scoped_commit_failure_never_schedules(rig, device, monkeypatch):
    import sqlite3
    from earshot_relay.control import Principal
    key, data = device
    assert post(rig, signed(data, key)).status_code == 200
    issued = rig.private / "scoped-token"
    rig.control.issue(TOKEN, "agent", ["phone"], receipts=True, alarm=False, expires_at=None, output=issued)
    principal = rig.control.authenticate(issued.read_text().strip())
    assert isinstance(principal, Principal)
    scheduled = []
    monkeypatch.setattr(rig.relay.wake_sender, "schedule", scheduled.append)
    original = rig.relay.control.connect
    class FailedCommit:
        def __init__(self, wrapped):
            self.wrapped = wrapped
        def __getattr__(self, name):
            return getattr(self.wrapped, name)
        def commit(self):
            raise sqlite3.OperationalError("fixture commit failed")
    monkeypatch.setattr(rig.relay.control, "connect", lambda: FailedCommit(original()))
    with pytest.raises(sqlite3.OperationalError):
        asyncio.run(rig.relay._put("phone/failure.say", b"x", "text/plain", principal=principal))
    assert rig.writer.writes and scheduled == []
    monkeypatch.setattr(rig.relay.control, "connect", original)
    asyncio.run(rig.relay._put("phone/success.say", b"x", "text/plain", principal=principal))
    assert scheduled == ["phone"]


def test_real_sender_constructs_exact_request_without_following_redirect(monkeypatch):
    import http.client
    import socket
    from earshot_relay import device_wake
    observed = []
    monkeypatch.setattr(device_wake._RESOLVER, "resolve", lambda *a: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))])
    def request(self, method, path, body=None, headers=None):
        observed.append((method, path, body, headers))
    class Redirect:
        status = 302
        def close(self):
            pass
    monkeypatch.setattr(http.client.HTTPSConnection, "request", request)
    monkeypatch.setattr(http.client.HTTPSConnection, "getresponse", lambda self: Redirect())
    monkeypatch.setattr(http.client.HTTPSConnection, "close", lambda self: None)
    send_https("https://push.example.test/secret?token=fixture", 7)
    assert observed == [("POST", "/secret?token=fixture", b'{"v":1,"w":7}', {"Content-Type": "application/json"})]


def test_invalid_endpoints_and_wire_payload(monkeypatch):
    for value in ("http://x.test/a", "https://user:pass@x.test/a", "https://x.test/a#fragment", "https://x.test\\@evil/a"):
        with pytest.raises(Exception):
            endpoint_parts(value)
    # No socket is opened for a private or mixed DNS answer.
    import socket
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('127.0.0.1', 443))])
    monkeypatch.setattr(socket, "socket", lambda *a, **k: pytest.fail("private socket opened"))
    send_https("https://push.example.test/secret", 7)
    from earshot_relay.pairing import canonical
    assert canonical({"v": 1, "w": 7}) == b'{"v":1,"w":7}'
