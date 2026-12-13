"""Versioned, key-bound speaker enrollment. Provider administration is out of process."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import stat
import time
from contextlib import closing, contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ed25519, x25519
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .beacons import iso_ms
from .control import ControlError, _safe_directory, canonical_endpoint, parse_contract
from .keys import CHANNEL_RE, content_type_for

VERSION = "pairing.v1"
TTL = 300
TEST_TEXT = "Earshot speaker test."
REF = re.compile(r"[A-Za-z0-9_-]{43}")
REQUEST_ID = re.compile(r"[0-9a-f]{32}")


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def encode(value):
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def decode(value, length):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", value):
        raise ControlError("invalid pairing proof")
    try:
        raw = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
    except ValueError:
        raise ControlError("invalid pairing proof") from None
    if len(raw) != length or encode(raw) != value:
        raise ControlError("invalid pairing proof")
    return raw


def origin(value):
    if isinstance(value, str) and value.startswith("https://"):
        endpoint = canonical_endpoint(value)
    else:
        raise ControlError("pairing requires a canonical HTTPS origin")
    p = urlsplit(endpoint)
    if p.scheme != "https" or p.path or endpoint != value:
        raise ControlError("pairing requires a canonical HTTPS origin")
    return endpoint


def fingerprint(transcript):
    # 128 bits displayed in groups; not an authorizing secret.
    digest = hashlib.sha256(b"earshot-pairing-transcript-v1\0" + canonical(transcript)).hexdigest()[:32]
    return "-".join(digest[i:i + 4] for i in range(0, 32, 4))


def proof_bytes(action, transcript):
    return canonical({"version": VERSION, "action": action, "transcript": transcript})


def verify(key, signature, message):
    try:
        ed25519.Ed25519PublicKey.from_public_bytes(decode(key, 32)).verify(decode(signature, 64), message)
    except (ValueError, InvalidSignature):
        raise ControlError("invalid pairing proof") from None


def seal(transcript, payload):
    ephemeral = x25519.X25519PrivateKey.generate()
    try:
        shared = ephemeral.exchange(x25519.X25519PublicKey.from_public_bytes(decode(transcript["encryption_key"], 32)))
    except ValueError:
        raise ControlError("invalid pairing proof") from None
    aad = canonical(transcript)
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=hashlib.sha256(aad).digest(),
               info=b"earshot-pairing-envelope-v1").derive(shared)
    nonce = secrets.token_bytes(12)
    return {"version": VERSION, "ephemeral_key": encode(ephemeral.public_key().public_bytes_raw()),
            "nonce": encode(nonce), "ciphertext": encode(AESGCM(key).encrypt(nonce, canonical(payload), aad))}


def open_envelope(private_key, transcript, envelope):
    """Device reference codec; caller must have verified TLS and both transcript displays."""
    if set(envelope) != {"version", "ephemeral_key", "nonce", "ciphertext"} or envelope["version"] != VERSION:
        raise ControlError("invalid pairing envelope")
    shared = private_key.exchange(x25519.X25519PublicKey.from_public_bytes(decode(envelope["ephemeral_key"], 32)))
    aad = canonical(transcript)
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=hashlib.sha256(aad).digest(),
               info=b"earshot-pairing-envelope-v1").derive(shared)
    ciphertext = envelope["ciphertext"]
    if not isinstance(ciphertext, str) or len(ciphertext) > 16384:
        raise ControlError("invalid pairing envelope")
    # Remove byte-length ambiguity before the canonical base64 decoder.
    raw = decode(ciphertext, len(base64.urlsafe_b64decode(ciphertext + "=" * (-len(ciphertext) % 4))))
    return parse_contract(AESGCM(key).decrypt(decode(envelope["nonce"], 12), raw, aad))


def read_handoff(path):
    """Consume the EARS-65 version-1 protected reader file, never its recovery journal."""
    path = Path(path)
    _safe_directory(path.parent)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077
                or info.st_nlink != 1 or info.st_size > 16384):
            raise ControlError("unsafe reader handoff")
        with os.fdopen(fd, "r", encoding="utf-8", closefd=False) as f:
            value = parse_contract(f.read(16385))
    finally:
        os.close(fd)
    fields = {"version", "provider", "workspace", "endpoint", "region", "bucket", "role", "device", "channels",
              "access_key", "secret_key"}
    if (not isinstance(value, dict) or set(value) != fields or type(value["version"]) is not int
            or value["version"] != 1 or value["provider"] != "minio" or value["role"] != "reader"
            or any(not isinstance(value[k], str) or not value[k] or len(value[k]) > 512
                   for k in fields - {"version", "channels"})
            or not isinstance(value["channels"], list) or not value["channels"]
            or any(not isinstance(c, str) for c in value["channels"])
            or len(set(value["channels"])) != len(value["channels"])):
        raise ControlError("invalid reader handoff")
    return value


class Pairing:
    SCHEMA = """
    CREATE TABLE IF NOT EXISTS pairing_sessions (
        ref TEXT PRIMARY KEY, base TEXT NOT NULL, transcript TEXT, state TEXT NOT NULL,
        envelope TEXT, expires REAL NOT NULL, created REAL NOT NULL);
    CREATE TABLE IF NOT EXISTS pairing_devices (
        device TEXT PRIMARY KEY, enrollment TEXT NOT NULL UNIQUE, transcript TEXT NOT NULL, revoked INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS pairing_revoked (device TEXT PRIMARY KEY);
    CREATE TABLE IF NOT EXISTS pairing_tests (
        enrollment TEXT PRIMARY KEY, request_id TEXT NOT NULL, message_id TEXT NOT NULL UNIQUE,
        channel TEXT NOT NULL, state TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS pairing_test_reports (enrollment TEXT PRIMARY KEY, status TEXT NOT NULL);
    """

    def __init__(self, control, *, clock=time.time, initialize=True):
        self.control = control
        self.clock = clock
        self.endpoint = origin(control.settings.public_url)
        # Only local owner operations initialize schema. Public request dispatch
        # must fail closed if pairing was never initialized, never perform DDL.
        if initialize:
            try:
                with closing(control.connect()) as db:
                    db.executescript(self.SCHEMA)
            except sqlite3.Error:
                raise ControlError("pairing unavailable") from None

    def require_session(self, ref):
        """Read-only existence check before public requests seek a write lock.

        The transaction repeats all live checks; this is not authorization and
        must not turn a stale lookup into permission to claim or redeem.
        """
        if not isinstance(ref, str) or not REF.fullmatch(ref):
            raise ControlError("pairing unavailable")
        try:
            with closing(self.control.connect()) as db:
                self._session(db, ref)
        except sqlite3.Error:
            raise ControlError("pairing unavailable") from None

    def require_device(self, device, enrollment):
        """Read-only admission; the operation must recheck identity and proof under its write lock."""
        try:
            with closing(self.control.connect()) as db:
                self._device_row(db, device, enrollment)
        except sqlite3.Error:
            raise ControlError("pairing unavailable") from None

    @contextmanager
    def transaction(self):
        try:
            with closing(self.control.connect()) as db:
                db.execute("BEGIN IMMEDIATE")
                self.control._live_contract(db)
                yield db
                db.commit()
        except sqlite3.Error:
            raise ControlError("pairing unavailable") from None

    def _blocked(self, db, device):
        if db.execute("SELECT 1 FROM pairing_revoked WHERE device=?", (device,)).fetchone():
            raise ControlError("device revoked")

    def _session(self, db, ref):
        if not isinstance(ref, str) or not REF.fullmatch(ref):
            raise ControlError("pairing unavailable")
        row = db.execute("SELECT * FROM pairing_sessions WHERE ref=?", (ref,)).fetchone()
        if row is None or not row["created"] <= self.clock() < row["expires"]:
            raise ControlError("pairing unavailable")
        base = json.loads(row["base"])
        if base["endpoint"] != self.endpoint:
            raise ControlError("pairing origin changed")
        self._blocked(db, base["device"])
        if row["state"] in ("consumed", "revoked"):
            raise ControlError("pairing unavailable")
        return row, base

    def start(self, owner, device, channel_ids):
        self.control.verify_owner(owner)
        contract = self.control.contract
        if device not in {d["id"] for d in contract["devices"]}:
            raise ControlError("device is not in control contract")
        channels = [c for c in contract["channels"] if c["id"] in channel_ids]
        if (not channel_ids or len(set(channel_ids)) != len(channel_ids) or len(channels) != len(channel_ids)
                or not any(c["name"] != "alarm" for c in channels)):
            raise ControlError("pairing needs explicit channels including a normal channel")
        now = int(self.clock())
        ref = secrets.token_urlsafe(32)
        base = {"version": VERSION, "session": ref, "endpoint": self.endpoint,
                "workspace": contract["workspace"], "device": device,
                "channels": sorted(channels, key=lambda c: c["id"]),
                "challenge": secrets.token_urlsafe(32), "created_at": now, "expires_at": now + TTL}
        with self.transaction() as db:
            self._blocked(db, device)
            if db.execute("SELECT 1 FROM pairing_devices WHERE device=?", (device,)).fetchone():
                raise ControlError("device already enrolled")
            db.execute("INSERT INTO pairing_sessions VALUES(?,?,NULL,'waiting',NULL,?,?)",
                       (ref, canonical(base).decode(), now + TTL, now))
        # This locator is intentionally incapable of authorizing a claim, approval or redemption.
        return {"version": VERSION, "endpoint": self.endpoint, "session": ref}

    def discover(self, ref):
        with self.transaction() as db:
            _, base = self._session(db, ref)
            return base

    def claim(self, ref, signing_key, encryption_key, signature):
        decode(signing_key, 32)
        decode(encryption_key, 32)
        with self.transaction() as db:
            row, base = self._session(db, ref)
            if row["state"] not in ("waiting", "claimed", "approved"):
                raise ControlError("pairing unavailable")
            transcript = dict(base, signing_key=signing_key, encryption_key=encryption_key)
            verify(signing_key, signature, proof_bytes("claim", transcript))
            # Validate X25519 key agreement before the owner ever reads a handoff.
            seal(transcript, {})
            if row["transcript"] is not None:
                if json.loads(row["transcript"]) != transcript:
                    raise ControlError("session already claimed")
            else:
                db.execute("UPDATE pairing_sessions SET transcript=?,state='claimed' WHERE ref=?",
                           (canonical(transcript).decode(), ref))
            return {"transcript": transcript, "fingerprint": fingerprint(transcript)}

    def inspect(self, owner, ref):
        self.control.verify_owner(owner)
        with self.transaction() as db:
            row, base = self._session(db, ref)
            transcript = json.loads(row["transcript"]) if row["transcript"] else None
            return {"state": row["state"], "transcript": transcript or base,
                    "fingerprint": fingerprint(transcript) if transcript else None}

    def approve(self, owner, ref, compared_fingerprint, handoff_path):
        self.control.verify_owner(owner)
        with self.transaction() as db:
            row, _ = self._session(db, ref)
            if row["state"] != "claimed":
                raise ControlError("session not awaiting approval")
            transcript = json.loads(row["transcript"])
            if not isinstance(compared_fingerprint, str) or not hmac.compare_digest(
                    compared_fingerprint, fingerprint(transcript)):
                raise ControlError("transcript comparison failed")
            handoff = read_handoff(handoff_path)
            ws = transcript["workspace"]
            # Compare the validated Control representation, but retain the producer's
            # exact protected artifact inside the encrypted payload. EARS-65 only
            # publishes origins (HTTP only for explicit loopback IPs), never paths.
            endpoint = canonical_endpoint(handoff["endpoint"])
            provider_url = urlsplit(handoff["endpoint"])
            if (provider_url.path not in ("", "/") or (provider_url.scheme == "http"
                    and provider_url.hostname not in ("127.0.0.1", "::1"))):
                raise ControlError("reader handoff binding mismatch")
            if (handoff["workspace"] != ws["id"] or endpoint != ws["endpoint"]
                    or handoff["bucket"] != ws["bucket"] or handoff["region"] != ws["region"]
                    or handoff["device"] != transcript["device"]
                    or sorted(handoff["channels"]) != sorted(c["name"] for c in transcript["channels"])):
                raise ControlError("reader handoff binding mismatch")
            if db.execute("SELECT 1 FROM pairing_devices WHERE device=?", (transcript["device"],)).fetchone():
                raise ControlError("device already enrolled")
            envelope = seal(transcript, {"reader": handoff, "enrollment": ref,
                                         "test_protocol": "speaker-test.v1"})
            db.execute("UPDATE pairing_sessions SET state='approved',envelope=? WHERE ref=?",
                       (canonical(envelope).decode(), ref))

    def redeem(self, ref, compared_fingerprint, signature):
        with self.transaction() as db:
            row, _ = self._session(db, ref)
            if row["state"] != "approved":
                raise ControlError("pairing unavailable")
            transcript = json.loads(row["transcript"])
            if not isinstance(compared_fingerprint, str) or not hmac.compare_digest(
                    compared_fingerprint, fingerprint(transcript)):
                raise ControlError("transcript comparison failed")
            verify(transcript["signing_key"], signature, proof_bytes("redeem", transcript))
            if db.execute("SELECT 1 FROM pairing_devices WHERE device=?", (transcript["device"],)).fetchone():
                raise ControlError("device already enrolled")
            db.execute("INSERT INTO pairing_devices VALUES(?,?,?,0)",
                       (transcript["device"], ref, row["transcript"]))
            envelope = json.loads(row["envelope"])
            # Commit consumption before returning. Lost replies require operator reconciliation,
            # never an automatic same-device reissue that might revive an already delivered key.
            db.execute("UPDATE pairing_sessions SET state='consumed',envelope=NULL WHERE ref=?", (ref,))
        return envelope

    def revoke(self, owner, device):
        self.control.verify_owner(owner)
        if device not in {d["id"] for d in self.control.contract["devices"]}:
            raise ControlError("device is not in control contract")
        with self.transaction() as db:
            db.execute("INSERT OR IGNORE INTO pairing_revoked VALUES(?)", (device,))
            db.execute("UPDATE pairing_devices SET revoked=1 WHERE device=?", (device,))
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='device_wake'").fetchone():
                db.execute("UPDATE device_wake SET endpoint=NULL,channels=NULL WHERE enrollment IN "
                           "(SELECT enrollment FROM pairing_devices WHERE device=?)", (device,))
            rows = db.execute("SELECT ref,base FROM pairing_sessions").fetchall()
            for row in rows:
                if json.loads(row["base"])["device"] == device:
                    db.execute("UPDATE pairing_sessions SET state='revoked',envelope=NULL WHERE ref=?", (row["ref"],))

    def _device_row(self, db, device, enrollment):
        self._blocked(db, device)
        row = db.execute("SELECT * FROM pairing_devices WHERE device=? AND enrollment=? AND revoked=0",
                         (device, enrollment)).fetchone()
        if row is None:
            raise ControlError("device capability unavailable")
        return row

    def _device(self, db, device, enrollment, request_id, signature, action, channel=None):
        row = self._device_row(db, device, enrollment)
        if not isinstance(request_id, str) or not REQUEST_ID.fullmatch(request_id):
            raise ControlError("device capability unavailable")
        transcript = json.loads(row["transcript"])
        verify(transcript["signing_key"], signature, test_proof(action, device, enrollment, request_id, channel))
        return transcript

    def test(self, relay, device, enrollment, request_id, signature, channel=None):
        """Dispatch at most once; a durable uncertain outcome is never automatically retried.

        `channel` is the phone's signed choice of followed channel (EARS-93). Absent, the legacy
        default applies: the first non-alarm transcript channel by (name, id).
        """
        if channel is not None and (not isinstance(channel, str) or not CHANNEL_RE.fullmatch(channel)):
            raise ControlError("test channel unavailable")
        requested = channel
        with self.transaction() as db:
            transcript = self._device(db, device, enrollment, request_id, signature, "send", channel)
            existing = db.execute("SELECT * FROM pairing_tests WHERE enrollment=?", (enrollment,)).fetchone()
            default = self._default_test_channel(transcript)
            chosen = default if channel is None else channel
            if existing:
                if existing["request_id"] != request_id:
                    raise ControlError("test capability already used")
                if existing["channel"] != chosen:
                    raise ControlError("test channel differs from the recorded request")
                return self._test_result(db, existing)
            if channel is not None and (channel in ("alarm", "replies")
                                        or channel not in {c["name"] for c in transcript["channels"]}
                                        or channel not in relay.settings.channels):
                raise ControlError("test channel unavailable")
            channel = chosen
            message_id = "msg_" + hashlib.sha256(canonical(["speaker-test.v1", enrollment, request_id])).hexdigest()[:32]
            db.execute("INSERT INTO pairing_tests VALUES(?,?,?,?,'attempted')",
                       (enrollment, request_id, message_id, channel))
        # The durable attempt is never redispatched, even after a crash or uncertain provider failure.
        # Serialize the final authorization and PUT with revoke on the same control DB.
        with self.transaction() as db:
            self._device(db, device, enrollment, request_id, signature, "send", requested)
            if channel not in relay.settings.channels or channel in ("alarm", "replies"):
                raise ControlError("test channel unavailable")
            try:
                reservation = relay.limiter.take(channel)
                try:
                    relay.writer.put(f"{channel}/{message_id[4:]}.say", TEST_TEXT.encode(), content_type_for("say"))
                except Exception:
                    relay.limiter.refund(reservation)
                    raise
                relay.store.add_message(id=message_id, created_at=iso_ms(relay.clock()), channel=channel,
                                        type="text", speech="device", key=f"{channel}/{message_id[4:]}.say",
                                        bytes=len(TEST_TEXT.encode()), text_chars=len(TEST_TEXT))
            except Exception:
                # Do not expose provider errors, credentials or ambiguous success as a retryable send.
                return {"version": "speaker-test.v1", "request_id": request_id, "message_id": message_id,
                        "state": "attempted", "status": "unknown"}
            db.execute("UPDATE pairing_tests SET state='stored' WHERE enrollment=?", (enrollment,))
            row = db.execute("SELECT * FROM pairing_tests WHERE enrollment=?", (enrollment,)).fetchone()
            relay.signal.notify()
            return self._test_result(db, row)

    @staticmethod
    def _default_test_channel(transcript):
        """Legacy rule, still used when the phone names no channel: first non-alarm by (name, id)."""
        return min((c for c in transcript["channels"] if c["name"] != "alarm"),
                   key=lambda c: (c["name"], c["id"]))["name"]

    def result(self, relay, device, enrollment, request_id, signature):
        with self.transaction() as db:
            self._device(db, device, enrollment, request_id, signature, "result")
            row = db.execute("SELECT * FROM pairing_tests WHERE enrollment=? AND request_id=?",
                             (enrollment, request_id)).fetchone()
            if row is None:
                raise ControlError("test result unavailable")
            return self._test_result(db, row)

    def report(self, device, enrollment, request_id, status, signature):
        if status not in ("detected", "started", "finished", "skipped", "failed"):
            raise ControlError("invalid test report")
        with self.transaction() as db:
            device_row = self._device_row(db, device, enrollment)
            transcript = json.loads(device_row["transcript"])
            verify(transcript["signing_key"], signature, report_proof(device, enrollment, request_id, status))
            row = db.execute("SELECT * FROM pairing_tests WHERE enrollment=? AND request_id=? AND state='stored'",
                             (enrollment, request_id)).fetchone()
            if row is None or not isinstance(request_id, str) or not REQUEST_ID.fullmatch(request_id):
                raise ControlError("test report unavailable")
            previous = db.execute("SELECT status FROM pairing_test_reports WHERE enrollment=?", (enrollment,)).fetchone()
            ranks = {"detected": 1, "started": 2, "finished": 3, "skipped": 3, "failed": 3}
            if previous and previous[0] != status and ranks[previous[0]] >= ranks[status]:
                raise ControlError("test report cannot regress or change terminal state")
            db.execute("INSERT INTO pairing_test_reports VALUES(?,?) ON CONFLICT(enrollment) DO UPDATE SET status=excluded.status",
                       (enrollment, status))
            return self._test_result(db, row)

    @staticmethod
    def _test_result(db, row):
        report = db.execute("SELECT status FROM pairing_test_reports WHERE enrollment=?", (row["enrollment"],)).fetchone()
        status = report[0] if report else ("stored" if row["state"] == "stored" else "unknown")
        return {"version": "speaker-test.v1", "request_id": row["request_id"], "message_id": row["message_id"],
                "state": row["state"], "status": status}


def report_proof(device, enrollment, request_id, status):
    return canonical({"version": "speaker-test.v1", "action": "report", "device": device,
                      "enrollment": enrollment, "request_id": request_id, "status": status})


def test_proof(action, device, enrollment, request_id, channel=None):
    # `channel` is signed only on send and only when named, so a 0.1.21/0.1.22 phone's proof is unchanged.
    body = {"version": "speaker-test.v1", "action": action, "device": device,
            "enrollment": enrollment, "request_id": request_id}
    if channel is not None:
        body["channel"] = channel
    return canonical(body)


# Prevent pytest from collecting the wire-codec helper when imported in a test module.
setattr(test_proof, "__test__", False)
