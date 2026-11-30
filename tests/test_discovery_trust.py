"""Untrusted nearby candidates cannot replace any protected pairing gate."""
from __future__ import annotations

from dataclasses import asdict

import httpx
import pytest

from earshot_relay.control import ControlError
from earshot_relay.discovery import Candidate, parse_candidate
from earshot_relay.pairing_client import PairingClient
from .conftest import TOKEN
from .test_pairing import rig  # noqa: F401


def expected(rig):
    return dict(trusted_origin=rig.settings.public_url, expected_workspace=rig.control.contract["workspace"],
                expected_device="speaker", expected_channels=[rig.control.contract["channels"][0]])


def assert_not_enrolled(rig):
    with rig.control.connect() as db:
        assert db.execute("SELECT count(*) FROM pairing_devices").fetchone()[0] == 0
    assert not rig.writer.writes


def test_valid_discovery_is_not_even_a_pairing_locator(rig):
    candidate = parse_candidate("Kitchen relay", Candidate("Kitchen relay", rig.settings.public_url).txt())
    with pytest.raises(ControlError, match="untrusted pairing locator"):
        PairingClient(asdict(candidate), **expected(rig))
    with rig.control.connect() as db:
        assert db.execute("SELECT count(*) FROM pairing_sessions").fetchone()[0] == 0
    assert_not_enrolled(rig)


def test_forged_name_and_origin_refused_before_request(rig):
    candidate = Candidate("Kitchen relay", "https://attacker.example.invalid")
    locator = dict(rig.pairing.start(TOKEN, "speaker", ["phone"]), endpoint=candidate.endpoint)
    requests = []

    def respond(request):
        requests.append(request)
        raise AssertionError("untrusted locator must not make a request")

    with pytest.raises(ControlError, match="untrusted pairing locator"):
        PairingClient(locator, transport=httpx.MockTransport(respond), **expected(rig))
    assert requests == []
    assert_not_enrolled(rig)


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_discovered_candidate_does_not_authorize_redirect(rig, status):
    candidate = Candidate("Kitchen relay", rig.settings.public_url)
    locator = rig.pairing.start(TOKEN, "speaker", ["phone"])
    assert candidate.endpoint == locator["endpoint"]
    requests = []

    def redirect(request):
        requests.append(request)
        return httpx.Response(status, headers={"Location": "https://attacker.example.invalid"})

    client = PairingClient(locator, transport=httpx.MockTransport(redirect), **expected(rig))
    try:
        with pytest.raises(ControlError, match="pairing exchange refused"):
            client.claim()
        assert len(requests) == 1 and str(requests[0].url).startswith(rig.settings.public_url + "/")
        assert client.transcript is None
    finally:
        client.close()
    assert_not_enrolled(rig)


@pytest.mark.parametrize("field,value", [("workspace", {"id": "foreign"}), ("device", "second"),
                                          ("channels", []), ("endpoint", "https://attacker.example.invalid")])
def test_display_name_and_matching_candidate_do_not_override_owner_binding(rig, field, value):
    candidate = Candidate("Kitchen relay", rig.settings.public_url)
    locator = rig.pairing.start(TOKEN, "speaker", ["phone"])
    wrong = dict(rig.pairing.discover(locator["session"]), **{field: value})
    assert candidate.endpoint == locator["endpoint"]
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(200, json=wrong)

    client = PairingClient(locator, transport=httpx.MockTransport(respond), **expected(rig))
    try:
        with pytest.raises(ControlError, match="pairing binding mismatch"):
            client.claim()
        assert client.transcript is None and len(requests) == 1
    finally:
        client.close()
    assert_not_enrolled(rig)
