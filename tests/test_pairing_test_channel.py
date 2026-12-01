"""EARS-93: the speaker test names a channel the phone follows; the relay checks it."""
from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519, x25519
from starlette.testclient import TestClient

from earshot_relay.api import create_app
from earshot_relay.control import ControlError
from earshot_relay.pairing import encode, fingerprint, proof_bytes, test_proof as make_test_proof
from earshot_relay.pairing_api import validate_request
from .conftest import TOKEN
from .test_pairing import rig  # noqa: F401  (fixture)


def enroll(rig, channels=("phone", "other")):
    ref = rig.pairing.start(TOKEN, "speaker", list(channels))["session"]
    sign, enc = ed25519.Ed25519PrivateKey.generate(), x25519.X25519PrivateKey.generate()
    transcript = dict(rig.pairing.discover(ref), signing_key=encode(sign.public_key().public_bytes_raw()),
                      encryption_key=encode(enc.public_key().public_bytes_raw()))
    rig.pairing.claim(ref, transcript["signing_key"], transcript["encryption_key"],
                      encode(sign.sign(proof_bytes("claim", transcript))))
    rig.handoff.write_text(json.dumps(dict(rig.value, channels=[c["name"] for c in transcript["channels"]])))
    rig.pairing.approve(TOKEN, ref, fingerprint(transcript), rig.handoff)
    rig.pairing.redeem(ref, fingerprint(transcript), encode(sign.sign(proof_bytes("redeem", transcript))))
    return ref, sign


def send(rig, ref, sign, request_id="a" * 32, channel=None, signed_channel="same", relay=None):
    signed = channel if signed_channel == "same" else signed_channel
    sig = encode(sign.sign(make_test_proof("send", "speaker", ref, request_id, signed)))
    return rig.pairing.test(relay or rig.relay, "speaker", ref, request_id, sig, channel)


def test_followed_channel_sorting_after_the_default_is_written_there(rig):
    ref, sign = enroll(rig)  # transcript: other, phone; legacy default is `other`
    result = send(rig, ref, sign, channel="phone")
    assert result["state"] == "stored"
    assert rig.writer.writes[0][0] == f"phone/{result['message_id'][4:]}.say"


def test_absent_channel_keeps_the_legacy_choice_and_proof(rig):
    ref, sign = enroll(rig)
    result = send(rig, ref, sign)
    assert rig.writer.writes[0][0] == f"other/{result['message_id'][4:]}.say"
    # The proof for an absent channel is byte-identical to the pre-EARS-93 one.
    assert make_test_proof("send", "speaker", ref, "a" * 32) == (
        b'{"action":"send","device":"speaker","enrollment":"%s","request_id":"%s","version":"speaker-test.v1"}'
        % (ref.encode(), b"a" * 32))


def test_explicit_default_channel_is_accepted(rig):
    ref, sign = enroll(rig)
    send(rig, ref, sign, channel="other")
    assert rig.writer.writes[0][0].startswith("other/")


@pytest.mark.parametrize("channel", ["alarm", "replies", "elsewhere"])
def test_alarm_replies_and_not_offered_are_refused(rig, channel):
    ref, sign = enroll(rig)
    with pytest.raises(ControlError):
        send(rig, ref, sign, channel=channel)
    assert not rig.writer.writes


def test_offered_but_not_sendable_by_this_relay_is_refused(rig):
    ref, sign = enroll(rig)
    # A relay whose configured channels have since narrowed: the transcript still offers `phone`.
    narrow = SimpleNamespace(settings=replace(rig.settings, channels=("other",)), limiter=rig.relay.limiter,
                             writer=rig.writer, store=rig.store, clock=rig.relay.clock, signal=rig.relay.signal)
    with pytest.raises(ControlError):
        send(rig, ref, sign, channel="phone", relay=narrow)
    assert not rig.writer.writes


def test_tampered_channel_signature_is_refused(rig):
    ref, sign = enroll(rig)
    with pytest.raises(ControlError):  # signed `other`, body says `phone`
        send(rig, ref, sign, channel="phone", signed_channel="other")
    with pytest.raises(ControlError):  # signed without a channel, body adds one
        send(rig, ref, sign, channel="phone", signed_channel=None)
    with pytest.raises(ControlError):  # signed a channel, body drops it
        send(rig, ref, sign, channel=None, signed_channel="phone")
    assert not rig.writer.writes


def test_retry_with_same_request_names_the_same_channel(rig):
    ref, sign = enroll(rig)
    first = send(rig, ref, sign, channel="phone")
    assert send(rig, ref, sign, channel="phone") == first
    for other in ("other", None):
        with pytest.raises(ControlError):
            send(rig, ref, sign, channel=other)
    assert len(rig.writer.writes) == 1 and rig.writer.writes[0][0].startswith("phone/")


def test_legacy_retry_cannot_switch_to_a_named_channel(rig):
    ref, sign = enroll(rig)
    send(rig, ref, sign)
    with pytest.raises(ControlError):
        send(rig, ref, sign, channel="phone")
    assert len(rig.writer.writes) == 1


def test_http_wire_accepts_optional_channel_and_rejects_bad_ones(rig):
    ref, sign = enroll(rig)
    request_id = "b" * 32
    body = {"version": "speaker-test.v1", "device": "speaker", "enrollment": ref, "request_id": request_id,
            "channel": "phone",
            "signature": encode(sign.sign(make_test_proof("send", "speaker", ref, request_id, "phone")))}
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as http:
        for bad in ("PHONE", "", "a" * 33, 5):
            assert http.post("/v1/speaker-test/send", json=dict(body, channel=bad)).status_code == 403
        assert http.post("/v1/speaker-test/send", json=dict(body, channel="alarm")).status_code == 403
        ok = http.post("/v1/speaker-test/send", json=body)
        assert ok.status_code == 200 and ok.json()["state"] == "stored"
    assert rig.writer.writes[0][0].startswith("phone/")


def test_channel_is_only_a_send_field():
    data = {"version": "speaker-test.v1", "device": "speaker", "enrollment": "A" * 43, "request_id": "a" * 32,
            "signature": "A" * 86}
    validate_request("send", dict(data, channel="phone"))
    for action in ("result",):
        with pytest.raises(ControlError):
            validate_request(action, dict(data, channel="phone"))
