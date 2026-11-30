"""EARS-91 supplemental transaction, client persistence, and disconnect boundaries."""
from __future__ import annotations

import asyncio
import json
from contextlib import closing
from dataclasses import replace

import httpx
import pytest
from starlette.testclient import TestClient

from earshot_relay.api import create_app
from earshot_relay.control import ControlError
from earshot_relay.keys import ApiError
from earshot_relay.device_beacon_client import DeviceBeaconClient
from earshot_relay.device_beacons import DISCONNECT_PATH, PATH, VERSION, DeviceBeacons, response_for
from earshot_relay.pairing import Pairing, encode, fingerprint, proof_bytes as pairing_proof
from earshot_relay.service import Relay
from .conftest import TOKEN
from .test_pairing import claim, rig
from .test_device_beacons import AT, GENERATION, counts, device, post, signed


def test_transaction_rolls_back_event_if_progress_insert_fails(rig, device):
    with closing(rig.control.connect()) as db:
        db.execute("CREATE TRIGGER fixture_fail_progress BEFORE INSERT ON device_beacon_progress "
                   "BEGIN SELECT RAISE(ABORT,'fixture injected progress failure'); END")
    assert post(rig, device[2]).status_code == 403
    assert counts(rig) == (0, 0, 0)
    with closing(rig.control.connect()) as db:
        db.execute("DROP TRIGGER fixture_fail_progress")
    assert post(rig, device[2]).status_code == 200
    assert counts(rig) == (1, 1, 0)


def test_disconnect_auth_binding_and_restore_client_api(rig, device):
    sign, transcript, body = device
    def exchange(request):
        assert "authorization" not in request.headers
        with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as api:
            result = api.post(request.url.path, content=request.content, headers={"Content-Type": "application/json"})
        return httpx.Response(result.status_code, stream=httpx.ByteStream(result.content), headers=result.headers)
    client = DeviceBeaconClient(transcript, sign, trusted_origin=rig.settings.public_url,
                                transport=httpx.MockTransport(exchange))
    try:
        assert client.post(body) == response_for(body)
        wrong = {k: body[k] for k in ("version", "workspace", "device", "enrollment", "fingerprint")}
        wrong = signed({**wrong, "route": rig.settings.public_url + DISCONNECT_PATH}, sign)  # wrong action
        assert post(rig, wrong, path=DISCONNECT_PATH).status_code == 403
        assert counts(rig) == (1, 1, 0)
        assert client.disconnect() == {"version": VERSION, "device": "speaker", "disconnected": True}
        assert client.disconnect()["disconnected"] is True
        # A wrong session cannot discover/replay another enrollment's disconnected state.
        assert post(rig, signed({**wrong, "enrollment": "A" * 43}, sign, disconnect=True), path=DISCONNECT_PATH).status_code == 403
    finally:
        client.close()
    assert counts(rig) == (1, 1, 1)
    restarted = Relay(rig.settings, rig.store, rig.writer)
    with TestClient(create_app(restarted, mcp=False), base_url=rig.settings.public_url) as api:
        assert api.post(PATH, json=body).status_code == 403


def test_reference_client_offline_outbox_recovery_against_reopened_relay(rig, device):
    sign, transcript, body = device
    persisted = rig.private / "receipt-outbox.json"
    persisted.write_text(json.dumps(body))
    persisted.chmod(0o600)
    def offline(request):
        raise httpx.ConnectError("fixture relay offline", request=request)
    client = DeviceBeaconClient(transcript, sign, trusted_origin=rig.settings.public_url,
                                transport=httpx.MockTransport(offline))
    try:
        with pytest.raises(httpx.ConnectError):
            client.post(json.loads(persisted.read_text()))
    finally:
        client.close()
    assert counts(rig) == (0, 0, 0)
    reopened = Relay(rig.settings, rig.store, rig.writer)
    with TestClient(create_app(reopened, mcp=False), base_url=rig.settings.public_url) as api:
        def online(request):
            result = api.post(request.url.path, content=request.content, headers={"Content-Type": "application/json"})
            return httpx.Response(result.status_code, stream=httpx.ByteStream(result.content), headers=result.headers)
        client = DeviceBeaconClient(transcript, sign, trusted_origin=rig.settings.public_url,
                                    transport=httpx.MockTransport(online))
        try:
            assert client.post(json.loads(persisted.read_text())) == response_for(body)
            assert client.post(json.loads(persisted.read_text())) == response_for(body)
        finally:
            client.close()
    assert counts(rig) == (1, 1, 0)


def test_two_enrollments_same_event_id_have_independent_exact_device_progress(rig, device):
    _, _, first = device
    ref, sign, _, transcript = claim(rig.pairing, "second")
    handoff = rig.private / "second-reader.json"
    handoff.write_text(json.dumps({**rig.value, "device": "second"}))
    handoff.chmod(0o600)
    rig.pairing.approve(TOKEN, ref, fingerprint(transcript), handoff)
    rig.pairing.redeem(ref, fingerprint(transcript), encode(sign.sign(pairing_proof("redeem", transcript))))
    second = signed({**first, "device": "second", "enrollment": ref,
                     "fingerprint": fingerprint(transcript), "phase": "failed"}, sign)
    assert post(rig, first).status_code == post(rig, second).status_code == 200
    rows = rig.relay.device_beacons.for_key("phone", first["key"])
    assert {r["device"]: r["phase"] for r in rows} == {"speaker": "detected", "second": "failed"}
    assert counts(rig) == (2, 2, 0)


def test_origin_change_and_absent_pairing_schema_fail_closed(rig, device):
    changed = Relay(replace(rig.settings, public_url="https://new.example.invalid"), rig.store, rig.writer)
    sign, _, body = device
    data = signed({**body, "route": "https://new.example.invalid" + PATH}, sign)
    with TestClient(create_app(changed, mcp=False), base_url="https://new.example.invalid") as api:
        assert api.post(PATH, json=data).status_code == 403
    with closing(rig.control.connect()) as db:
        db.execute("DROP TABLE pairing_devices")
    assert post(rig, body).status_code == 403
    assert counts(rig) == (0, 0, 0)


@pytest.mark.parametrize("raw", [b'{"disconnected":true}', b'[]', b'null', b'{"version":"device-beacon.v1","signature":{}}'])
def test_disconnect_malformed_never_mutates_or_500(rig, raw):
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as api:
        assert api.post(DISCONNECT_PATH, content=raw, headers={"Content-Type": "application/json"}).status_code == 403
    assert counts(rig) == (0, 0, 0)


@pytest.mark.parametrize("access", ["foreign_message", "no_receipts", "revoked"])
def test_scoped_reads_authorized_before_any_paired_query(rig, device, monkeypatch, access):
    output = rig.private / "agent.token"
    rig.control.issue(TOKEN, "agent", ["phone"], receipts=access != "no_receipts", alarm=False,
                      expires_at=None, output=output)
    token = output.read_text().strip()
    known, principal = rig.control.resolve(token)
    assert known and principal is not None
    msg = asyncio.run(rig.relay.send_text(text="scoped fixture", channel="phone", principal=principal))
    owner = asyncio.run(rig.relay.send_text(text="owner fixture", channel="phone"))
    sign, _, body = device
    data = signed({**body, "key": msg["key"]}, sign)
    assert post(rig, data).status_code == 200
    if access == "revoked":
        rig.control.revoke(TOKEN, principal.id)
    elif access == "foreign_message":
        assert rig.relay.get_message(msg["id"], principal=principal)["paired_reports"][0]["phase"] == "detected"
    def forbidden_query(*args):
        raise AssertionError("unauthorized paired query")
    monkeypatch.setattr(rig.relay.device_beacons, "for_key", forbidden_query)
    with pytest.raises(ApiError):
        rig.relay.get_message(owner["id"] if access == "foreign_message" else msg["id"], principal=principal)
    if access != "foreign_message":
        with pytest.raises(ApiError):
            rig.relay.recent_messages(channel="phone", limit=10, since=None, principal=principal)


@pytest.mark.parametrize("timeout", [0, -1, 16, True, float("nan"), float("inf")])
def test_reference_timeout_is_bounded(rig, device, timeout):
    sign, transcript, _ = device
    with pytest.raises(ControlError):
        DeviceBeaconClient(transcript, sign, trusted_origin=rig.settings.public_url, timeout=timeout)
