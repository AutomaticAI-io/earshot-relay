"""Enrolled-client playback reports, isolated from unauthenticated legacy beacons."""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

from .beacons import PHASE_ORDER, PLAYBACK_PHASES, in_window, iso_ms, parse_rfc3339
from .control import CHANNEL_RE, ID_RE, ControlError
from .pairing import Pairing, REF, REQUEST_ID, canonical, decode, fingerprint, verify

VERSION = "device-beacon.v1"
PATH = "/v1/device-beacons"
DISCONNECT_PATH = PATH + "/disconnect"
MAX_BODY_BYTES = 8192
FINGERPRINT = re.compile(r"(?:[0-9a-f]{4}-){7}[0-9a-f]{4}")
TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z")
IDENTITY_FIELDS = {"version", "workspace", "device", "enrollment", "fingerprint", "route"}
REPORT_FIELDS = IDENTITY_FIELDS | {"receipt_id", "channel", "key", "last_modified", "phase", "at", "app_version"}
OPTIONAL_FIELDS = {"error", "clock_skew_ms"}


class ReceiptConflict(ControlError):
    """An authenticated report would change an immutable identity or regress progress."""


def proof_bytes(data, *, disconnect=False):
    """Sign every request member except signature, with method/action domain separation."""
    return canonical({k: v for k, v in data.items() if k != "signature"} | {
        "method": "POST", "action": "disconnect" if disconnect else "report"})


def printable(value, minimum, maximum):
    return (isinstance(value, str) and minimum <= len(value) <= maximum
            and all(32 <= ord(c) <= 126 for c in value))


def timestamp(value):
    parsed = parse_rfc3339(value)
    return (isinstance(value, str) and TIMESTAMP.fullmatch(value) is not None and in_window(value)
            and parsed is not None and iso_ms(parsed) == value)


def validate(data, *, disconnect=False):
    fields = IDENTITY_FIELDS if disconnect else REPORT_FIELDS
    optional = set() if disconnect else OPTIONAL_FIELDS
    if (not isinstance(data, dict) or not fields <= set(data) or set(data) - fields - optional - {"signature"}
            or data.get("version") != VERSION):
        raise ControlError("invalid device beacon")
    for name, pattern in (("device", ID_RE), ("enrollment", REF), ("fingerprint", FINGERPRINT)):
        if not isinstance(data[name], str) or not pattern.fullmatch(data[name]):
            raise ControlError("invalid device beacon")
    workspace = data["workspace"]
    if (not isinstance(workspace, dict) or set(workspace) != {"id", "endpoint", "bucket", "region"}
            or any(not printable(v, 1, 512) for v in workspace.values())
            or not printable(data["route"], 1, 2048)):
        raise ControlError("invalid device beacon")
    if "signature" in data:
        decode(data["signature"], 64)
    if disconnect:
        return
    if (not isinstance(data["receipt_id"], str) or not REQUEST_ID.fullmatch(data["receipt_id"])
            or not isinstance(data["channel"], str) or not CHANNEL_RE.fullmatch(data["channel"])
            or data["channel"] == "replies" or not printable(data["key"], 1, 512)
            or not data["key"].startswith(data["channel"] + "/")
            or any(part in ("", ".", "..") for part in data["key"].split("/"))
            or data["phase"] not in PLAYBACK_PHASES
            or not timestamp(data["at"]) or not timestamp(data["last_modified"])
            or not printable(data["app_version"], 1, 80)):
        raise ControlError("invalid device beacon")
    if "error" in data and not printable(data["error"], 1, 300):
        raise ControlError("invalid device beacon")
    if "clock_skew_ms" in data and (type(data["clock_skew_ms"]) is not int
                                    or abs(data["clock_skew_ms"]) > 86_400_000):
        raise ControlError("invalid device beacon")


def response_for(data):
    return {k: data[k] for k in ("version", "receipt_id", "device", "channel", "key", "last_modified", "phase")}


class DeviceBeacons(Pairing):
    SCHEMA = """
    CREATE TABLE IF NOT EXISTS device_beacon_events (
        enrollment TEXT NOT NULL, receipt_id TEXT NOT NULL, content TEXT NOT NULL,
        channel TEXT NOT NULL, key TEXT NOT NULL, last_modified TEXT NOT NULL, phase TEXT NOT NULL,
        received_at TEXT NOT NULL,
        PRIMARY KEY(enrollment, receipt_id), UNIQUE(enrollment, channel, key, last_modified, phase));
    CREATE TABLE IF NOT EXISTS device_beacon_progress (
        enrollment TEXT NOT NULL, channel TEXT NOT NULL, key TEXT NOT NULL, last_modified TEXT NOT NULL,
        phase TEXT NOT NULL, receipt_id TEXT NOT NULL,
        PRIMARY KEY(enrollment, channel, key, last_modified));
    CREATE TABLE IF NOT EXISTS device_beacon_disconnected (enrollment TEXT PRIMARY KEY);
    CREATE INDEX IF NOT EXISTS device_beacon_key ON device_beacon_progress(channel, key);
    CREATE INDEX IF NOT EXISTS device_beacon_event_key ON device_beacon_events(channel, key);
    """

    def __init__(self, control, *, initialize=False):
        super().__init__(control, initialize=False)
        # Only service startup migrates the additive receipt journal, never a public request.
        if initialize:
            try:
                with closing(control.connect()) as db:
                    db.executescript("BEGIN IMMEDIATE;" + self.SCHEMA + "COMMIT;")
            except sqlite3.Error:
                raise ControlError("device receipts unavailable") from None

    def _authorize(self, db, data, *, disconnect=False):
        validate(data, disconnect=disconnect)
        if "signature" not in data:
            raise ControlError("device proof required")
        self._blocked(db, data["device"])
        row = db.execute("SELECT transcript FROM pairing_devices WHERE device=? AND enrollment=? AND revoked=0",
                         (data["device"], data["enrollment"])).fetchone()
        if row is None:
            raise ControlError("device unavailable")
        transcript = json.loads(row[0])
        route = self.endpoint + (DISCONNECT_PATH if disconnect else PATH)
        if (transcript["endpoint"] != self.endpoint or transcript["workspace"] != self.control.contract["workspace"]
                or data["workspace"] != transcript["workspace"] or data["fingerprint"] != fingerprint(transcript)
                or data["route"] != route):
            raise ControlError("device binding mismatch")
        verify(transcript["signing_key"], data["signature"], proof_bytes(data, disconnect=disconnect))
        if not disconnect:
            if db.execute("SELECT 1 FROM device_beacon_disconnected WHERE enrollment=?", (data["enrollment"],)).fetchone():
                raise ControlError("device disconnected")
            if data["channel"] not in {c["name"] for c in transcript["channels"]}:
                raise ControlError("device channel unavailable")
        return transcript

    def record_report(self, data):
        # Validation before SQLite binding prevents wrong types from becoming internal errors.
        validate(data)
        with self.transaction() as db:
            self._authorize(db, data)
            content = proof_bytes(data).decode("ascii")
            args = (data["enrollment"], data["receipt_id"])
            previous = db.execute("SELECT content FROM device_beacon_events WHERE enrollment=? AND receipt_id=?", args).fetchone()
            if previous:
                if previous[0] != content:
                    raise ReceiptConflict("receipt identity changed")
                return response_for(data)
            identity = (data["enrollment"], data["channel"], data["key"], data["last_modified"])
            progress = db.execute("SELECT phase FROM device_beacon_progress WHERE enrollment=? AND channel=? AND key=? AND last_modified=?",
                                  identity).fetchone()
            if progress and PHASE_ORDER[progress[0]] >= PHASE_ORDER[data["phase"]]:
                raise ReceiptConflict("receipt cannot regress or replace a phase")
            db.execute("INSERT INTO device_beacon_events VALUES(?,?,?,?,?,?,?,?)",
                       (*args, content, data["channel"], data["key"], data["last_modified"], data["phase"], iso_ms(datetime.now(timezone.utc))))
            db.execute("INSERT INTO device_beacon_progress VALUES(?,?,?,?,?,?) ON CONFLICT(enrollment,channel,key,last_modified) "
                       "DO UPDATE SET phase=excluded.phase,receipt_id=excluded.receipt_id", (*identity, data["phase"], data["receipt_id"]))
        return response_for(data)

    def disconnect(self, data):
        with self.transaction() as db:
            self._authorize(db, data, disconnect=True)
            db.execute("INSERT OR IGNORE INTO device_beacon_disconnected VALUES(?)", (data["enrollment"],))
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='device_wake'").fetchone():
                db.execute("UPDATE device_wake SET endpoint=NULL,channels=NULL WHERE enrollment=?", (data["enrollment"],))
        return {"version": VERSION, "device": data["device"], "disconnected": True}

    def for_key(self, channel, key):
        """Read exact generation groups; never merge them into the legacy aggregate status."""
        try:
            with closing(self.control.connect()) as db:
                self.control._live_contract(db)
                rows = db.execute("SELECT e.content FROM device_beacon_progress p JOIN device_beacon_events e "
                                  "ON e.enrollment=p.enrollment AND e.receipt_id=p.receipt_id "
                                  "WHERE p.channel=? AND p.key=? ORDER BY p.last_modified,p.enrollment", (channel, key)).fetchall()
            return [{k: data[k] for k in ("device", "channel", "key", "last_modified", "phase", "at", "app_version")}
                    | {"authentication": VERSION} for data in (json.loads(row[0]) for row in rows)]
        except sqlite3.Error:
            raise ControlError("device receipts unavailable") from None

    def history_for_key(self, channel, key):
        """Every accepted event for the key, per exact device and generation, with the relay's receive time.

        Same authority as `for_key` (callers authorize first); never merged into the legacy aggregate.
        """
        try:
            with closing(self.control.connect()) as db:
                self.control._live_contract(db)
                rows = db.execute("SELECT enrollment, content, received_at FROM device_beacon_events "
                                  "WHERE channel=? AND key=?", (channel, key)).fetchall()
            events = [(row[0], json.loads(row[1]), row[2]) for row in rows]
        except sqlite3.Error:
            raise ControlError("device receipts unavailable") from None
        # Within one enrollment and generation, ranks strictly advance, so rank order is the true phase order.
        events.sort(key=lambda e: (e[1]["last_modified"], e[1]["device"], e[0], PHASE_ORDER[e[1]["phase"]], e[2]))
        return [{k: data[k] for k in ("device", "channel", "key", "last_modified", "phase", "at", "app_version")}
                | {"authentication": VERSION, "received_at": received_at} for _, data, received_at in events]

    def channel_enrolled(self, channel):
        """True when an enrolled, not revoked or disconnected, paired device was offered `channel` at pairing.

        Used only to choose a receipt hint: the relay cannot know which offered channels the phone follows.
        """
        try:
            with closing(self.control.connect()) as db:
                self.control._live_contract(db)
                rows = db.execute("SELECT transcript FROM pairing_devices WHERE revoked=0 "
                                  "AND device NOT IN (SELECT device FROM pairing_revoked) "
                                  "AND enrollment NOT IN (SELECT enrollment FROM device_beacon_disconnected)").fetchall()
            return any(channel in {c["name"] for c in json.loads(row[0])["channels"]} for row in rows)
        except (sqlite3.Error, ControlError, ValueError, KeyError, TypeError):
            return False
