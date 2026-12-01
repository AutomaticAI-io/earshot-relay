"""EARS-96: every receipt client sees a paired phone's playback (API playback/final, Hermes plugin)."""
from __future__ import annotations

import json

import pytest

from .test_ears94_paired_receipts import NEW, Phone, api_receipt, send
from .test_hermes_plugin import load_plugin, setup
from .test_pairing import rig  # noqa: F401  (fixture)
from starlette.testclient import TestClient

from earshot_relay.api import create_app
from .conftest import BEACON_TOKEN, TOKEN


# ---- relay API: additive playback and final ---------------------------------------------------------------------


@pytest.mark.parametrize("terminal", ["finished", "failed", "missed"])
def test_api_receipt_and_list_carry_playback_for_a_paired_phone(rig, terminal):
    final = True
    msg = send(rig)
    phone = Phone(rig, msg["key"])
    phone.report("started")
    raw = api_receipt(rig, msg["id"])
    assert raw["status"] == "stored" and raw["playback"] == "started" and raw["final"] is False
    phone.report(terminal)
    raw = api_receipt(rig, msg["id"])
    assert raw["status"] == "stored" and raw["devices"] == [] and raw["hops"] == []  # legacy untouched
    assert raw["playback"] == terminal and raw["final"] is final
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as c:
        item = c.get("/v1/messages", headers={"Authorization": "Bearer " + TOKEN}).json()["items"][0]
    assert item["status"] == "stored" and item["playback"] == terminal and item["final"] is final


def test_api_legacy_only_playback_equals_status(rig):
    msg = send(rig)
    raw = api_receipt(rig, msg["id"])
    assert raw["status"] == raw["playback"] == "stored" and raw["final"] is False


def test_api_legacy_terminal_with_paired_phone_playing_is_not_final(rig):
    """A legacy phone that missed it reads terminal in `status`, but the paired phone could still finish."""
    msg = send(rig)
    phone = Phone(rig, msg["key"])
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as api:
        beacon = {"channel": "phone", "key": msg["key"], "phase": "missed", "at": NEW,
                  "last_modified": NEW, "device": "legacy-phone", "app_version": "0.1.20"}
        assert api.post("/v1/beacons/" + BEACON_TOKEN, json=beacon).status_code == 200
    phone.report("started")
    raw = api_receipt(rig, msg["id"])
    assert raw["status"] == "missed" and raw["final"] is False
    phone.report("finished")
    raw = api_receipt(rig, msg["id"])
    assert raw["status"] == "missed" and raw["playback"] == "finished" and raw["final"] is True


# ---- Hermes plugin -----------------------------------------------------------------------------------------------


def paired_receipt(phase, *, new_fields=True):
    r = {"id": "msg_" + "1" * 32, "status": "stored", "hops": [], "hint": None,
         "paired_reports": [{"device": "speaker", "phase": phase, "last_modified": NEW, "at": NEW}],
         "paired_hops": [{"device": "speaker", "phase": p, "last_modified": NEW, "at": NEW,
                          "received_at": "2026-11-30T16:00:03.000Z"}
                         for p in ("detected", "started", "finished")[:("detected", "started", "finished").index(phase) + 1]]
         if phase in ("detected", "started", "finished") else []}
    if new_fields:
        r["playback"] = phase
        r["final"] = phase == "finished"
    return r


class FakeRelay:
    """Serves a scripted series of receipts through the plugin's own wait_for_receipt loop."""

    def __init__(self, relay_cls, receipts):
        self.receipts = list(receipts)
        self.calls = 0
        self.wait = relay_cls.wait_for_receipt.__get__(self)

    def say(self, text, **kwargs):
        return {"id": "msg_" + "1" * 32, "status": "stored"}

    def receipt(self, message_id, wait_s=0):
        self.calls += 1
        return self.receipts[min(self.calls - 1, len(self.receipts) - 1)]

    def wait_for_receipt(self, message_id, total_s):
        return self.wait(message_id, total_s)


def patched(monkeypatch, receipts):
    plugin, ctx = setup()
    relay_mod = __import__(plugin.__name__ + ".relay", fromlist=["Relay"])
    fake = FakeRelay(relay_mod.Relay, receipts)
    monkeypatch.setattr(plugin.Speaker, "relay", lambda self: fake)
    monkeypatch.setattr(plugin, "TEST_WAIT_S", 2)
    return plugin, ctx, fake


def test_plugin_tool_reports_paired_playback_and_stops_when_final(monkeypatch):
    _, ctx, fake = patched(monkeypatch, [paired_receipt("started"), paired_receipt("finished")])
    res = json.loads(ctx.tools["earshot_say"]["handler"]({"text": "build green", "wait_s": 30}))
    assert res["status"] == "finished" and res["final"] is True
    assert "from a paired phone" in res["receipt"] and "detected" in res["receipt"] and "started" in res["receipt"]
    assert fake.calls == 2  # stopped as soon as the relay said final, not after 30 s


def test_plugin_test_command_says_the_paired_phone_played_it(monkeypatch):
    _, ctx, _ = patched(monkeypatch, [paired_receipt("finished")])
    out = ctx.commands["earshot"]["handler"]("test")
    assert "receipt finished from a paired phone" in out and "the phone played it" in out, out
    assert "beacon" not in out


def test_plugin_against_an_older_relay_uses_legacy_status(monkeypatch):
    legacy = [{"id": "msg_" + "1" * 32, "status": "started", "hops": [{"phase": "started", "at": NEW}]},
              {"id": "msg_" + "1" * 32, "status": "finished", "hops": [{"phase": "finished", "at": NEW}]}]
    _, ctx, fake = patched(monkeypatch, legacy)
    res = json.loads(ctx.tools["earshot_say"]["handler"]({"text": "older relay", "wait_s": 30}))
    assert res["status"] == "finished" and res["final"] is True and fake.calls == 2
    # Older relay, paired phone: no playback field, so the plugin cannot tell; it reports stored, as before.
    _, ctx, _ = patched(monkeypatch, [paired_receipt("finished", new_fields=False)])
    out = ctx.commands["earshot"]["handler"]("test")
    assert "a phone paired with this relay reports by itself" in out, out


def test_plugin_keeps_waiting_while_status_is_terminal_but_not_final(monkeypatch):
    first = dict(paired_receipt("started"), status="missed", final=False)
    _, ctx, fake = patched(monkeypatch, [first, first, paired_receipt("finished")])
    res = json.loads(ctx.tools["earshot_say"]["handler"]({"text": "two phones", "wait_s": 30}))
    assert res["status"] == "finished" and fake.calls == 3


def test_plugin_older_relay_receipt_line_does_not_contradict_itself():
    plugin = load_plugin()
    line = plugin._receipt_line(paired_receipt("finished", new_fields=False))
    assert line.startswith("receipt stored") and "finished" not in line


def test_plugin_ignores_older_generation_paired_hops():
    plugin = load_plugin()
    r = paired_receipt("finished")
    r["paired_hops"].insert(0, {"device": "speaker", "phase": "detected", "last_modified": "2026-11-30T15:00:00.000Z",
                                "at": "OLD-GEN"})
    assert "OLD-GEN" not in plugin._receipt_line(r)
