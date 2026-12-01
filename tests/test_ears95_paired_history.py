"""EARS-95: every accepted paired phase (paired_hops) reaches agents, not just the latest one."""
from __future__ import annotations

import pytest
from starlette.testclient import TestClient

from earshot_relay import cli
from earshot_relay.api import create_app
from earshot_relay.keys import ApiError
from .conftest import TOKEN
from .test_ears94_paired_receipts import NEW, OLD, FakeClient, Phone, api_receipt, mcp, send
from .test_pairing import rig  # noqa: F401  (fixture)

PAIRED_REPORT_KEYS = {"authentication", "device", "channel", "key", "last_modified", "phase", "at", "app_version"}


def test_paired_hops_list_every_phase_with_relay_time(rig):
    msg = send(rig)
    phone = Phone(rig, msg["key"])
    for phase in ("detected", "started", "finished"):
        phone.report(phase)
    raw = api_receipt(rig, msg["id"])
    # The documented paired_reports shape is unchanged: latest phase only, exact members.
    assert [set(p) for p in raw["paired_reports"]] == [PAIRED_REPORT_KEYS]
    assert [p["phase"] for p in raw["paired_reports"]] == ["finished"]
    assert [h["phase"] for h in raw["paired_hops"]] == ["detected", "started", "finished"]
    assert all(set(h) == PAIRED_REPORT_KEYS | {"received_at"} for h in raw["paired_hops"])
    assert all(h["authentication"] == "device-beacon.v1" and h["last_modified"] == NEW for h in raw["paired_hops"])
    received = [h["received_at"] for h in raw["paired_hops"]]
    assert received == sorted(received)
    # Legacy aggregate untouched.
    assert raw["status"] == "stored" and raw["hops"] == [] and raw["devices"] == []

    rec = mcp(rig, "receipt", {"id": msg["id"]})
    assert [h["phase"] for h in rec["paired_hops"]] == ["detected", "started", "finished"]
    assert all(set(h) == {"device", "phase", "at", "received_at", "since_sent_ms"} for h in rec["paired_hops"])
    deltas = [h["since_sent_ms"] for h in rec["paired_hops"]]
    assert all(isinstance(d, int) and d >= 0 for d in deltas) and deltas == sorted(deltas)
    assert rec["playback"] == "finished" and rec["final"] is True


def test_skipped_intermediate_phase_is_not_invented(rig):
    msg = send(rig)
    phone = Phone(rig, msg["key"])
    phone.report("detected")
    phone.report("missed")
    rec = mcp(rig, "receipt", {"id": msg["id"]})
    assert [h["phase"] for h in rec["paired_hops"]] == ["detected", "missed"]


def test_older_generation_hops_are_not_current(rig):
    msg = send(rig)
    phone = Phone(rig, msg["key"])
    phone.report("detected", generation=OLD)
    phone.report("finished", generation=OLD)
    phone.report("detected", generation=NEW)
    phone.report("started", generation=NEW)
    raw = api_receipt(rig, msg["id"])
    assert [(h["last_modified"], h["phase"]) for h in raw["paired_hops"]] == [
        (OLD, "detected"), (OLD, "finished"), (NEW, "detected"), (NEW, "started")]
    rec = mcp(rig, "receipt", {"id": msg["id"]})
    assert [h["phase"] for h in rec["paired_hops"]] == ["detected", "started"]
    assert rec["playback"] == "started" and rec["final"] is False


def test_list_items_carry_no_history(rig):
    msg = send(rig)
    Phone(rig, msg["key"]).report("detected")
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as c:
        items = c.get("/v1/messages", headers={"Authorization": "Bearer " + TOKEN}).json()["items"]
    assert "paired_hops" not in items[0] and items[0]["paired_reports"][0]["phase"] == "detected"


def test_cli_receipt_prints_every_paired_phase(rig, monkeypatch, capsys):
    msg = send(rig)
    phone = Phone(rig, msg["key"])
    for phase in ("detected", "started", "finished"):
        phone.report(phase)
    monkeypatch.setattr(cli, "_client", lambda: FakeClient(rig.relay))
    assert cli.main(["receipt", msg["id"]]) == 0
    out = capsys.readouterr().out
    lines = [line.strip() for line in out.splitlines()]
    for phase in ("detected", "started", "finished"):
        assert any(line.startswith(phase) and "since sent" in line and "device speaker" in line for line in lines), out
    assert "latest phase" not in out


def test_cli_falls_back_to_latest_phase_without_history():
    view = {"id": "msg_" + "0" * 32, "type": "text", "speech": "device", "channel": "phone", "key": "phone/a.say",
            "created_at": NEW, "status": "stored", "status_at": NEW, "hops": [], "devices": [], "hint": None,
            "paired_reports": [{"device": "speaker", "phase": "finished", "last_modified": NEW, "at": NEW,
                                "app_version": "0.1.22", "channel": "phone", "key": "phone/a.say",
                                "authentication": "device-beacon.v1"}]}
    out = cli.format_receipt(view)
    assert "finished" in out and "(phone clock, latest phase)" in out


def test_history_read_only_after_authorization(rig, monkeypatch):
    output = rig.private / "agent.token"
    rig.control.issue(TOKEN, "agent", ["phone"], receipts=True, alarm=False, expires_at=None, output=output)
    known, principal = rig.control.resolve(output.read_text().strip())
    assert known and principal is not None
    owner = send(rig, "owner fixture")
    Phone(rig, owner["key"]).report("finished")

    def forbidden(*args):
        raise AssertionError("paired history read before authorization")
    monkeypatch.setattr(rig.relay.device_beacons, "history_for_key", forbidden)
    with pytest.raises(ApiError):
        rig.relay.get_message(owner["id"], principal=principal)
