"""EARS-94: agents see a paired phone's playback (paired_reports) through MCP, the CLI and receipts.

The legacy shared-token aggregate (`status`, `devices`, `hops`) never changes; the paired view sits beside it.
"""
from __future__ import annotations

import asyncio
import threading
import time

import pytest
from starlette.testclient import TestClient

from earshot_relay import cli
from earshot_relay.api import create_app
from earshot_relay.beacons import paired_view, playback_status, receipt_is_final
from earshot_relay.device_beacons import PATH, VERSION
from earshot_relay.keys import ApiError
from earshot_relay.pairing import fingerprint
from earshot_relay.service import NO_BEACON_HINT, channel_hint
from .conftest import BEACON_TOKEN, TOKEN
from .test_device_beacons import post, signed
from .test_pairing import enrolled, rig  # noqa: F401  (rig is a fixture)

OLD = "2026-11-30T16:00:00.000Z"
NEW = "2026-11-30T16:00:02.000Z"
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
               "Authorization": f"Bearer {TOKEN}"}


class Phone:
    """An enrolled paired phone that signs device-beacon.v1 reports for one message key."""

    def __init__(self, rig, key):
        self.rig = rig
        ref, self.sign, _, transcript = enrolled(rig)
        self.base = {"version": VERSION, "workspace": transcript["workspace"], "device": "speaker",
                     "enrollment": ref, "fingerprint": fingerprint(transcript),
                     "route": rig.settings.public_url + PATH, "channel": "phone", "key": key,
                     "app_version": "0.1.22"}
        self.n = 0

    def report(self, phase, generation=NEW):
        self.n += 1
        body = {**self.base, "receipt_id": f"{self.n:032x}", "last_modified": generation, "phase": phase,
                "at": "2026-11-30T16:00:05.000Z"}
        assert post(self.rig, signed(body, self.sign)).status_code == 200


def send(rig, text="paired fixture", principal=None):
    kwargs = {"principal": principal} if principal is not None else {}
    return asyncio.run(rig.relay.send_text(text=text, channel="phone", **kwargs))


def mcp(rig, name, arguments):
    body = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
    with TestClient(create_app(rig.relay), base_url=rig.settings.public_url) as c:
        r = c.post("/mcp", headers=MCP_HEADERS, json=body)
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    assert result["isError"] is False, result
    return result["structuredContent"]


def api_receipt(rig, message_id, **params):
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as c:
        r = c.get(f"/v1/messages/{message_id}", params=params, headers={"Authorization": "Bearer " + TOKEN})
    assert r.status_code == 200, r.text
    return r.json()


# ---- AC1: the MCP receipt carries the paired view next to the unchanged legacy fields ----------------------------


@pytest.mark.parametrize("terminal", ["finished", "failed", "missed"])
def test_paired_only_message_reaches_agents(rig, terminal):
    msg = send(rig)
    phone = Phone(rig, msg["key"])
    for phase in ("detected", "started", terminal):
        phone.report(phase)
    raw = api_receipt(rig, msg["id"])
    # Legacy aggregate untouched: no shared-token beacon ever arrived.
    assert raw["status"] == "stored" and raw["devices"] == [] and raw["hops"] == []
    rec = mcp(rig, "receipt", {"id": msg["id"]})
    assert rec["status"] == "stored" and rec["hops"] == []
    assert rec["paired_status"] == terminal and rec["playback"] == terminal
    assert rec["final"] is True
    assert rec["summary"].endswith("Reported by a paired phone.")
    assert [(p["device"], p["phase"], p["last_modified"], p["app_version"]) for p in rec["paired_reports"]] == [
        ("speaker", terminal, NEW, "0.1.22")]
    assert rec["hint"] is None
    assert "older_paired_generations_ignored" not in rec


def test_paired_in_progress_is_not_final(rig):
    msg = send(rig)
    Phone(rig, msg["key"]).report("started")
    rec = mcp(rig, "receipt", {"id": msg["id"]})
    assert rec["paired_status"] == "started" and rec["playback"] == "started" and rec["final"] is False


def test_legacy_only_message_output_unchanged(rig):
    msg = send(rig)
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as api:
        for phase in ("detected", "started", "finished"):
            beacon = {"channel": "phone", "key": msg["key"], "phase": phase, "at": "2026-11-30T16:00:05.000Z",
                      "last_modified": OLD, "device": "legacy-phone", "app_version": "0.1.20"}
            assert api.post("/v1/beacons/" + BEACON_TOKEN, json=beacon).status_code == 200
    rec = mcp(rig, "receipt", {"id": msg["id"]})
    assert rec["status"] == "finished" and rec["playback"] == "finished" and rec["final"] is True
    assert rec["summary"] == "The phone finished playing it (device playback; not proof a person heard it)."
    assert rec["paired_status"] is None and rec["paired_reports"] == []
    assert [h["phase"] for h in rec["hops"]] == ["detected", "started", "finished"]


# ---- stale generation --------------------------------------------------------------------------------------------


def test_stale_generation_is_never_the_current_result(rig):
    msg = send(rig)
    phone = Phone(rig, msg["key"])
    phone.report("finished", generation=OLD)  # the key's older object generation finished
    phone.report("detected", generation=NEW)  # the current one has only been detected
    rec = mcp(rig, "receipt", {"id": msg["id"]})
    assert rec["paired_status"] == "detected" and rec["playback"] == "detected" and rec["final"] is False
    assert [p["last_modified"] for p in rec["paired_reports"]] == [NEW]
    assert rec["older_paired_generations_ignored"] == 1
    item = mcp(rig, "recent", {"limit": 1})["items"][0]
    assert item["paired_status"] == "detected" and item["playback"] == "detected"


def test_paired_view_unit_rules():
    def r(status="stored", devices=(), reports=()):
        return {"status": status, "devices": list(devices),
                "paired_reports": [{"device": d, "phase": p, "last_modified": g, "at": g, "app_version": "x"}
                                   for d, p, g in reports]}
    # Two paired phones: one missed, one still playing -> not final yet; one finished -> finished at once.
    two = r(reports=[("a", "missed", NEW), ("b", "started", NEW)])
    assert paired_view(two)["phase"] == "started" and not receipt_is_final(two)
    assert receipt_is_final(r(reports=[("a", "missed", NEW), ("b", "finished", NEW)]))
    assert playback_status(r(reports=[("a", "missed", NEW), ("b", "failed", NEW)])) == "failed"
    # A legacy phone still playing keeps a paired terminal non-final (it could still finish).
    mixed = r(status="started", devices=[{"device": "l", "status": "started"}], reports=[("a", "missed", NEW)])
    assert not receipt_is_final(mixed)
    # Old generation finished, new one empty of reports for that device: only NEW counts.
    stale = r(reports=[("a", "finished", OLD), ("b", "detected", NEW)])
    assert paired_view(stale)["reports"][0]["device"] == "b" and not receipt_is_final(stale)
    # No paired reports: exactly the legacy rule.
    assert receipt_is_final(r(status="missed", devices=[{"device": "l", "status": "missed"}]))
    assert not receipt_is_final(r(status="stored"))
    assert playback_status(r(status="write_failed")) == "write_failed"


# ---- AC2: wait_seconds ends early on a paired terminal phase -------------------------------------------------------


def test_wait_ends_early_on_paired_terminal(rig):
    msg = send(rig)
    phone = Phone(rig, msg["key"])
    phone.report("started")
    timer = threading.Timer(0.3, phone.report, args=("finished",))
    timer.start()
    began = time.monotonic()
    try:
        raw = api_receipt(rig, msg["id"], wait=30)
    finally:
        timer.join()
    assert time.monotonic() - began < 10
    assert raw["status"] == "stored" and raw["paired_reports"][0]["phase"] == "finished"
    assert receipt_is_final(raw)


def test_wait_runs_to_the_deadline_without_a_paired_terminal(rig):
    msg = send(rig)
    Phone(rig, msg["key"]).report("started")
    began = time.monotonic()
    rec = mcp(rig, "receipt", {"id": msg["id"], "wait_seconds": 1})
    assert time.monotonic() - began >= 0.9 and rec["final"] is False


# ---- AC3: no beacon-endpoint hint for a paired phone ---------------------------------------------------------------


def test_no_beacon_endpoint_hint_for_paired_channel_or_report(rig):
    msg = send(rig)
    assert api_receipt(rig, msg["id"])["hint"] == NO_BEACON_HINT  # nothing enrolled yet: legacy hint unchanged
    phone = Phone(rig, msg["key"])  # enrolled on `phone`, has not reported this message
    assert api_receipt(rig, msg["id"])["hint"] == channel_hint("phone")
    assert mcp(rig, "receipt", {"id": msg["id"]})["hint"] == channel_hint("phone")
    phone.report("detected")
    assert api_receipt(rig, msg["id"])["hint"] is None
    assert mcp(rig, "receipt", {"id": msg["id"]})["hint"] is None
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as c:
        items = c.get("/v1/messages", headers={"Authorization": "Bearer " + TOKEN}).json()["items"]
    assert items[0]["hint"] is None


def test_disconnected_device_does_not_count_as_enrolled(rig):
    msg = send(rig)
    Phone(rig, msg["key"])
    rig.pairing.revoke(TOKEN, "speaker")
    assert api_receipt(rig, msg["id"])["hint"] == NO_BEACON_HINT


# ---- AC4: recent and the CLI show the paired phase -----------------------------------------------------------------


class FakeClient:
    def __init__(self, relay):
        self.relay = relay

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def receipt(self, message_id, wait=0):
        return self.relay.get_message(message_id)

    def recent(self, n, channel=None, since=None):
        return self.relay.recent_messages(channel=channel, limit=n, since=since)


def test_recent_tool_and_cli_show_paired_phase(rig, monkeypatch, capsys):
    msg = send(rig)
    phone = Phone(rig, msg["key"])
    phone.report("finished", generation=OLD)
    phone.report("finished")
    item = mcp(rig, "recent", {"limit": 5})["items"][0]
    assert item["status"] == "stored" and item["paired_status"] == "finished" and item["playback"] == "finished"

    monkeypatch.setattr(cli, "_client", lambda: FakeClient(rig.relay))
    code = cli.main(["receipt", msg["id"], "--wait", "5"])
    out = capsys.readouterr().out
    assert code == 0  # paired finished counts as played, not "final not-played" (exit 3)
    assert f"paired phone reports (object generation {NEW}" in out
    assert "1 report(s) for an older generation of this key ignored" in out
    assert "status: stored" in out and "paired: finished" in out and "playback: finished" in out
    assert "beacon endpoint" not in out
    assert cli.main(["ls", "-n", "5"]) == 0
    assert "paired finished" in capsys.readouterr().out


def test_cli_exit_codes_for_paired_outcomes(rig, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_client", lambda: FakeClient(rig.relay))
    missed = send(rig, "missed one")
    Phone(rig, missed["key"]).report("missed")
    assert cli.main(["receipt", missed["id"], "--wait", "1"]) == cli.EXIT_NOT_PLAYED
    capsys.readouterr()


# ---- AC5: permissions before any paired read -----------------------------------------------------------------------


@pytest.mark.parametrize("access", ["foreign_message", "no_receipts"])
def test_scoped_reads_never_reach_paired_queries(rig, monkeypatch, access):
    output = rig.private / "agent.token"
    rig.control.issue(TOKEN, "agent", ["phone"], receipts=access != "no_receipts", alarm=False,
                      expires_at=None, output=output)
    known, principal = rig.control.resolve(output.read_text().strip())
    assert known and principal is not None
    owner = send(rig, "owner fixture")
    Phone(rig, owner["key"]).report("finished")

    def forbidden(*args):
        raise AssertionError("paired query before authorization")
    monkeypatch.setattr(rig.relay.device_beacons, "for_key", forbidden)
    monkeypatch.setattr(rig.relay.device_beacons, "channel_enrolled", forbidden)
    with pytest.raises(ApiError):
        rig.relay.get_message(owner["id"], principal=principal)
    if access == "no_receipts":
        with pytest.raises(ApiError):
            rig.relay.recent_messages(channel=None, limit=5, since=None, principal=principal)
    else:
        assert rig.relay.recent_messages(channel=None, limit=5, since=None, principal=principal)["items"] == []
