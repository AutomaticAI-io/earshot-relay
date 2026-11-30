"""Pairing request schemas and read-only speaker admission through the public API."""
from contextlib import closing
import json
import logging
import sqlite3

import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519
from starlette.testclient import TestClient

from earshot_relay.api import create_app
from earshot_relay.control import Control
from earshot_relay.pairing import Pairing, VERSION, encode, report_proof, test_proof as device_proof
from earshot_relay.pairing_api import request_schema
from earshot_relay.service import Relay
from .conftest import TOKEN
from .test_pairing import enrolled, rig

ACTIONS = ("challenge", "claim", "redeem", "send", "result", "report")
SPEAKER_ACTIONS = ("send", "result", "report")
FIELDS = [(action, field) for action in ACTIONS for field in request_schema(action)["required"]]
PATTERNS = [(action, field) for action, field in FIELDS
            if "pattern" in request_schema(action)["properties"][field]]
REFUSAL = {"error": {"code": "pairing_refused", "message": "pairing request refused"}}
WRITE_SQL = ("CREATE", "ALTER", "DROP", "INSERT", "UPDATE", "DELETE", "REPLACE")


def endpoint(action):
    return f"/v1/{'speaker-test' if action in SPEAKER_ACTIONS else 'pairing'}/{action}"


def payload(action):
    if action in SPEAKER_ACTIONS:
        body = {"version": "speaker-test.v1", "device": "speaker", "enrollment": "A" * 43,
                "request_id": "a" * 32, "signature": "A" * 86}
        if action == "report":
            body["status"] = "finished"
        return body
    body = {"version": VERSION, "session": "A" * 43}
    if action == "claim":
        body.update(signing_key="A" * 43, encryption_key="A" * 43, signature="A" * 86)
    elif action == "redeem":
        body.update(fingerprint="0000-" * 7 + "0000", signature="A" * 86)
    return body


def refuse_before_sql(rig, monkeypatch, caplog, action, body):
    connections = []

    def forbidden():
        connections.append(True)
        raise AssertionError("schema refusal must precede SQLite access")

    monkeypatch.setattr(rig.relay.control, "connect", forbidden)
    caplog.set_level(logging.ERROR)
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url,
                    raise_server_exceptions=False) as http:
        response = http.post(endpoint(action), json=body)
    assert response.status_code == 403 and response.json() == REFUSAL
    assert not connections and not rig.writer.writes
    assert not [record for record in caplog.records if record.levelno >= logging.ERROR]


@pytest.mark.parametrize("action,field", FIELDS)
@pytest.mark.parametrize("value", [10 ** 30, -(10 ** 30), 0, True, 0.5, None, [], {}],
                         ids=["huge-positive", "huge-negative", "integer", "boolean", "float", "null", "array", "object"])
def test_wrong_field_types_refused_before_sql(rig, monkeypatch, caplog, action, field, value):
    body = payload(action)
    body[field] = value
    refuse_before_sql(rig, monkeypatch, caplog, action, body)


@pytest.mark.parametrize("action,field", PATTERNS)
@pytest.mark.parametrize("mutation", ["empty", "invalid-alphabet", "leading-space", "trailing-newline"])
def test_schema_patterns_refused_before_sql(rig, monkeypatch, caplog, action, field, mutation):
    body = payload(action)
    value = body[field]
    body[field] = {"empty": "", "invalid-alphabet": "!", "leading-space": " " + value,
                   "trailing-newline": value + "\n"}[mutation]
    refuse_before_sql(rig, monkeypatch, caplog, action, body)


@pytest.mark.parametrize("action", ACTIONS)
@pytest.mark.parametrize("mutation", ["wrong-version", "missing-field", "extra-field", "array", "string", "null"])
def test_closed_request_schema_refused_before_sql(rig, monkeypatch, caplog, action, mutation):
    body = payload(action)
    if mutation == "wrong-version":
        body["version"] = "unrecognized.v1"
    elif mutation == "missing-field":
        body.pop("version")
    elif mutation == "extra-field":
        body["extra"] = "not-allowed"
    else:
        body = {"array": [], "string": "body", "null": None}[mutation]
    refuse_before_sql(rig, monkeypatch, caplog, action, body)


def test_report_schema_enum_refused_before_sql(rig, monkeypatch, caplog):
    body = dict(payload("report"), status="stored")
    refuse_before_sql(rig, monkeypatch, caplog, "report", body)


@pytest.mark.parametrize("action", ACTIONS)
def test_runtime_validation_uses_published_request_schema(rig, monkeypatch, caplog, action):
    import earshot_relay.pairing_api as api

    original = api.request_schema

    def changed_schema(selected):
        schema = original(selected)
        schema["properties"]["version"] = {"const": "unrecognized.v1"}
        return schema

    monkeypatch.setattr(api, "request_schema", changed_schema)
    refuse_before_sql(rig, monkeypatch, caplog, action, payload(action))


def trace(monkeypatch, control):
    statements = []
    original = control.connect

    def connect():
        db = original()
        db.set_trace_callback(statements.append)
        return db

    monkeypatch.setattr(control, "connect", connect)
    return statements


@pytest.mark.parametrize("action", SPEAKER_ACTIONS)
@pytest.mark.parametrize("unknown", ["device", "unenrolled-device", "enrollment", "mismatched-pair"])
def test_unknown_speaker_identity_never_seeks_write_lock(rig, monkeypatch, action, unknown):
    ref, *_ = enrolled(rig)
    body = dict(payload(action), enrollment=ref)
    if unknown == "device":
        body["device"] = "unknown"
    elif unknown in ("unenrolled-device", "mismatched-pair"):
        body["device"] = "second"
        if unknown == "unenrolled-device":
            body["enrollment"] = "B" * 43
    else:
        body["enrollment"] = "B" * 43
    statements = trace(monkeypatch, rig.relay.control)
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as http:
        response = http.post(endpoint(action), json=body)
    assert response.status_code == 403 and response.json() == REFUSAL
    assert any(sql.startswith("SELECT") for sql in statements)
    assert "BEGIN IMMEDIATE" not in statements
    assert not [sql for sql in statements if sql.lstrip().upper().startswith(WRITE_SQL)]
    assert not rig.writer.writes
    print(f"{action}/{unknown}: generic 403; read-only lookup; no BEGIN IMMEDIATE or write SQL")


@pytest.mark.parametrize("action", ACTIONS)
def test_uninitialized_pairing_never_seeks_write_lock(rig, monkeypatch, action):
    from dataclasses import replace

    settings = replace(rig.settings, control_db=str(rig.private / "uninitialized.db"))
    Control.initialize(settings.control_db, settings, rig.control.contract, TOKEN)
    relay = Relay(settings, rig.store, rig.writer)
    statements = trace(monkeypatch, relay.control)
    with TestClient(create_app(relay, mcp=False), base_url=settings.public_url) as http:
        response = http.post(endpoint(action), json=payload(action))
    assert response.status_code == 403 and response.json() == REFUSAL
    assert "BEGIN IMMEDIATE" not in statements
    assert not [sql for sql in statements if sql.lstrip().upper().startswith(WRITE_SQL)]
    assert not rig.writer.writes


@pytest.mark.parametrize("action", SPEAKER_ACTIONS)
@pytest.mark.parametrize("race", ["revoke", "enrollment-changed", "signing-key-changed"])
def test_speaker_precheck_is_not_transaction_authority(rig, monkeypatch, action, race):
    ref, sign, _, transcript = enrolled(rig)
    request_id = "a" * 32
    if action != "send":
        rig.pairing.test(rig.relay, "speaker", ref, request_id,
                         encode(sign.sign(device_proof("send", "speaker", ref, request_id))))
    before_writes = len(rig.writer.writes)
    body = dict(payload(action), enrollment=ref)
    proof = (report_proof("speaker", ref, request_id, body["status"]) if action == "report"
             else device_proof(action, "speaker", ref, request_id))
    body["signature"] = encode(sign.sign(proof))
    original = Pairing.require_device
    prechecked = []

    def raced(pairing, device, enrollment):
        original(pairing, device, enrollment)
        prechecked.append((device, enrollment))
        if race == "revoke":
            rig.pairing.revoke(TOKEN, device)
        else:
            with closing(rig.control.connect()) as db:
                if race == "enrollment-changed":
                    db.execute("UPDATE pairing_devices SET enrollment=? WHERE device=?", ("B" * 43, device))
                else:
                    changed = dict(transcript, signing_key=encode(ed25519.Ed25519PrivateKey.generate().public_key().public_bytes_raw()))
                    db.execute("UPDATE pairing_devices SET transcript=? WHERE device=?", (json.dumps(changed), device))

    monkeypatch.setattr(Pairing, "require_device", raced)
    statements = trace(monkeypatch, rig.relay.control)
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as http:
        response = http.post(endpoint(action), json=body)
    assert prechecked == [("speaker", ref)]
    assert "BEGIN IMMEDIATE" in statements
    assert response.status_code == 403 and response.json() == REFUSAL
    assert len(rig.writer.writes) == before_writes
    with closing(rig.control.connect()) as db:
        assert db.execute("SELECT COUNT(*) FROM pairing_test_reports").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM pairing_tests").fetchone()[0] == (action != "send")
    print(f"{action}/{race}: precheck passed; transaction refused stale identity/proof; no new provider/report write")


@pytest.mark.parametrize("action", SPEAKER_ACTIONS)
def test_speaker_precheck_sqlite_failure_is_generic(rig, monkeypatch, caplog, action):
    def unavailable():
        raise sqlite3.OperationalError("fixture unavailable")

    monkeypatch.setattr(rig.relay.control, "connect", unavailable)
    caplog.set_level(logging.ERROR)
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as http:
        response = http.post(endpoint(action), json=payload(action))
    assert response.status_code == 403 and response.json() == REFUSAL
    assert not [record for record in caplog.records if record.levelno >= logging.ERROR]
    assert not rig.writer.writes
