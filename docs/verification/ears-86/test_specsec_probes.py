"""Spec/security re-review probes for EARS-84 candidate ed21d33 (reviewer-owned, fixture-only).

Attacks the repaired public pairing dispatch (pairing_api.py / pairing.py) and the
agent-kit JSON boundary (agent_kit.py). No provider, network, subprocess or live state.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
import hashlib
import json
import logging
import sqlite3

import pytest
from starlette.testclient import TestClient

from earshot_relay import pairing as pairing_module
from earshot_relay.agent_kit import SKILL_NAME
from earshot_relay.api import create_app
from earshot_relay.control import Control
from earshot_relay.pairing import Pairing, VERSION, encode, fingerprint, open_envelope, proof_bytes
from earshot_relay.pairing import test_proof as device_proof
from earshot_relay.service import Relay
from tests.conftest import TOKEN
from tests.test_pairing import rig, claim, approved, enrolled  # noqa: F401
from tests.test_agent_kit import generate, kit, run_cli  # noqa: F401

REFUSAL_BODY = {"error": {"code": "pairing_refused", "message": "pairing request refused"}}
KIT_REFUSAL = "earshot-relay: agent kit operation refused; check arguments, provenance, and unchanged local files\n"
WRITE_SQL = ("CREATE", "ALTER", "DROP", "INSERT", "UPDATE", "DELETE", "REPLACE")
ENDPOINTS = {a: f"/v1/{'pairing' if a in ('challenge', 'claim', 'redeem') else 'speaker-test'}/{a}"
             for a in ("challenge", "claim", "redeem", "send", "result", "report")}


def payload_for(action, ref="A" * 43, device="speaker"):
    if action in ("send", "result", "report"):
        body = {"version": "speaker-test.v1", "device": device, "enrollment": ref,
                "request_id": "a" * 32, "signature": "A" * 86}
        if action == "report":
            body["status"] = "finished"
        return body
    body = {"version": VERSION, "session": ref}
    if action == "claim":
        body.update(signing_key="A" * 43, encryption_key="A" * 43, signature="A" * 86)
    elif action == "redeem":
        body.update(fingerprint="0000-" * 7 + "0000", signature="A" * 86)
    return body


def traced(monkeypatch, control):
    statements = []
    actual = control.connect

    def connect():
        db = actual()
        db.set_trace_callback(statements.append)
        return db
    monkeypatch.setattr(control, "connect", connect)
    return statements


# ---------------------------------------------------------------- error normalization

@pytest.mark.parametrize("action,field", [("send", "device"), ("send", "enrollment"),
                                          ("result", "device"), ("result", "enrollment"),
                                          ("report", "device"), ("report", "enrollment"),
                                          ("challenge", "session"), ("claim", "session"),
                                          ("redeem", "session")])
def test_out_of_range_integer_fields_get_documented_generic_403(rig, action, field):
    """docs/device-pairing.md: 'Refusals are generic 403 pairing_refused'."""
    body = payload_for(action)
    body[field] = 10 ** 30  # valid JSON integer; too large for an SQLite INTEGER binding
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url,
                    raise_server_exceptions=False) as http:
        response = http.post(ENDPOINTS[action], json=body)
        # The control DB must not be left locked by the failed request.
        ref, *_ = claim(rig.pairing)
        assert ref
    print(f"HUGE-INT {action}.{field}: status={response.status_code} body={response.text}")
    assert response.status_code == 403 and response.json() == REFUSAL_BODY
    assert not rig.writer.writes


def test_internal_failures_never_echo_reader_credentials(rig, monkeypatch, caplog):
    secret = rig.value["secret_key"]
    key = rig.value["access_key"]
    ref, sign, enc, transcript = enrolled(rig)
    caplog.set_level(logging.DEBUG)

    class LeakyWriter:
        writes = []

        def put(self, *a):
            raise RuntimeError(f"provider said {key}:{secret}")
    relay = Relay(rig.settings, rig.store, LeakyWriter())
    request_id = "c" * 32
    body = {"version": "speaker-test.v1", "device": "speaker", "enrollment": ref, "request_id": request_id,
            "signature": encode(sign.sign(device_proof("send", "speaker", ref, request_id)))}
    with TestClient(create_app(relay, mcp=False), base_url=rig.settings.public_url,
                    raise_server_exceptions=False) as http:
        sent = http.post(ENDPOINTS["send"], json=body)
        # A SQLite failure whose text carries the secret must normalize too.
        def poisoned():
            raise sqlite3.OperationalError(f"disk said {secret}")
        monkeypatch.setattr(relay.control, "connect", poisoned)
        poisoned_resp = http.post(ENDPOINTS["challenge"], json=payload_for("challenge"))
    texts = [sent.text, poisoned_resp.text, caplog.text]
    print(f"LEAK: send={sent.status_code}:{sent.text}; poisoned={poisoned_resp.status_code}")
    assert sent.status_code == 200 and sent.json()["state"] == "attempted" and sent.json()["status"] == "unknown"
    assert poisoned_resp.status_code == 403 and poisoned_resp.json() == REFUSAL_BODY
    assert not any(secret in t or key in t for t in texts)


# ---------------------------------------------------------------- DDL / write reachability

@pytest.mark.parametrize("action", list(ENDPOINTS))
def test_uninitialized_pairing_schema_public_requests_never_write(rig, monkeypatch, action):
    settings = replace(rig.settings, control_db=str(rig.private / f"fresh-{action}.db"))
    control = Control.initialize(settings.control_db, settings, rig.control.contract, TOKEN)
    relay = Relay(settings, rig.store, rig.writer)
    with closing(control.connect()) as db:
        before = db.execute("SELECT type,name,sql FROM sqlite_master ORDER BY name").fetchall()
        before = [tuple(r) for r in before]
    statements = traced(monkeypatch, relay.control)
    with TestClient(create_app(relay, mcp=False), base_url=settings.public_url) as http:
        response = http.post(ENDPOINTS[action], json=payload_for(action))
    with closing(Control(settings.control_db, settings).connect()) as db:
        after = [tuple(r) for r in db.execute("SELECT type,name,sql FROM sqlite_master ORDER BY name").fetchall()]
    writes = [s for s in statements if s.lstrip().upper().startswith(WRITE_SQL)]
    immediate = "BEGIN IMMEDIATE" in statements
    print(f"UNINIT {action}: status={response.status_code}; write_sql={writes}; begin_immediate={immediate}")
    assert response.status_code == 403 and response.json() == REFUSAL_BODY
    assert after == before and not writes
    if action in ("challenge", "claim", "redeem"):
        assert not immediate


@pytest.mark.parametrize("action", list(ENDPOINTS))
def test_initialized_unknown_identifiers_issue_no_write_sql(rig, monkeypatch, action):
    statements = traced(monkeypatch, rig.relay.control)
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as http:
        response = http.post(ENDPOINTS[action], json=payload_for(action, device="second"))
    writes = [s for s in statements if s.lstrip().upper().startswith(WRITE_SQL)]
    print(f"UNKNOWN {action}: status={response.status_code}; write_sql={writes}; "
          f"begin_immediate={'BEGIN IMMEDIATE' in statements}")
    assert response.status_code == 403 and not writes and not rig.writer.writes


# ---------------------------------------------------------------- TOCTOU of the read-only pre-check

def _wrap_precheck(monkeypatch, after):
    original = Pairing.require_session

    def wrapped(self, ref):
        original(self, ref)
        after(self)
    monkeypatch.setattr(Pairing, "require_session", wrapped)


@pytest.mark.parametrize("stage", ["challenge", "claim", "redeem"])
@pytest.mark.parametrize("race", ["revoke", "expire"])
def test_precheck_pass_then_revoke_or_expiry_is_refused_in_transaction(rig, monkeypatch, stage, race):
    if stage == "challenge":
        ref = rig.pairing.start(TOKEN, "speaker", ["phone"])["session"]
        body = {"version": VERSION, "session": ref}
    elif stage == "claim":
        ref = rig.pairing.start(TOKEN, "speaker", ["phone"])["session"]
        from cryptography.hazmat.primitives.asymmetric import ed25519, x25519
        sign, enc = ed25519.Ed25519PrivateKey.generate(), x25519.X25519PrivateKey.generate()
        transcript = dict(rig.pairing.discover(ref), signing_key=encode(sign.public_key().public_bytes_raw()),
                          encryption_key=encode(enc.public_key().public_bytes_raw()))
        body = {"version": VERSION, "session": ref, "signing_key": transcript["signing_key"],
                "encryption_key": transcript["encryption_key"],
                "signature": encode(sign.sign(proof_bytes("claim", transcript)))}
    else:
        ref, sign, enc, transcript = approved(rig)
        body = {"version": VERSION, "session": ref, "fingerprint": fingerprint(transcript),
                "signature": encode(sign.sign(proof_bytes("redeem", transcript)))}

    def after(pairing):
        if race == "revoke":
            rig.pairing.revoke(TOKEN, "speaker")
        else:
            pairing.clock = lambda: 10 ** 12  # session expired between pre-check and BEGIN IMMEDIATE
    _wrap_precheck(monkeypatch, after)
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as http:
        response = http.post(ENDPOINTS[stage], json=body)
    with closing(rig.control.connect()) as db:
        devices = db.execute("SELECT COUNT(*) FROM pairing_devices").fetchone()[0]
        row = db.execute("SELECT state, transcript FROM pairing_sessions WHERE ref=?", (ref,)).fetchone()
    print(f"TOCTOU {stage}/{race}: status={response.status_code}; state={row['state']}; devices={devices}")
    assert response.status_code == 403 and response.json() == REFUSAL_BODY
    assert devices == 0
    if stage == "claim":
        assert row["transcript"] is None  # a stale pre-check never records a claim


def test_concurrent_http_redemption_has_one_winner(rig):
    ref, sign, enc, transcript = approved(rig)
    body = {"version": VERSION, "session": ref, "fingerprint": fingerprint(transcript),
            "signature": encode(sign.sign(proof_bytes("redeem", transcript)))}
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as http:
        with ThreadPoolExecutor(max_workers=8) as pool:
            responses = list(pool.map(lambda _: http.post(ENDPOINTS["redeem"], json=body), range(8)))
    codes = sorted(r.status_code for r in responses)
    winners = [r for r in responses if r.status_code == 200]
    print(f"RACE redeem x8: {codes}")
    assert codes.count(200) == 1 and codes.count(403) == 7
    assert open_envelope(enc, transcript, winners[0].json())["reader"] == rig.value
    with closing(rig.control.connect()) as db:
        assert db.execute("SELECT COUNT(*) FROM pairing_devices").fetchone()[0] == 1
        assert db.execute("SELECT envelope FROM pairing_sessions WHERE ref=?", (ref,)).fetchone()[0] is None


def test_wrong_workspace_selector_and_bearer_do_not_unlock_unknown_session(rig):
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as http:
        a = http.post(ENDPOINTS["challenge"], json=payload_for("challenge"),
                      headers={"Authorization": "Bearer " + TOKEN})
        b = http.post(ENDPOINTS["challenge"], json=payload_for("challenge"),
                      headers={"X-Earshot-Workspace": "other"})
    print(f"BEARER/WS: owner-bearer={a.status_code}; wrong-ws={b.status_code}")
    assert a.status_code == 403 and a.json() == REFUSAL_BODY
    assert b.status_code == 403


# ---------------------------------------------------------------- agent-kit JSON boundary

def _rehash(path, name):
    manifest = json.loads((path / "agent-kit.json").read_text())
    manifest["sha256"][name] = hashlib.sha256((path / name).read_bytes()).hexdigest()
    (path / "agent-kit.json").write_text(json.dumps(manifest))


@pytest.mark.parametrize("mutation", ["config-depth-40", "config-list", "channels-nested", "endpoint-object",
                                      "examples-toplevel-list", "examples-depth-33", "invalid-utf8",
                                      "bigint-5000-digits", "duplicate-key-depth"])
@pytest.mark.parametrize("operation", ["inspect", "install"])
def test_agent_kit_adversarial_json_normalized(kit, tmp_path, run_cli, mutation, operation):
    skills = tmp_path / "skills"
    skills.mkdir()
    manifest = json.loads((kit / "agent-kit.json").read_text())
    nest = lambda d: "[" * d + "0" + "]" * d  # noqa: E731
    if mutation == "config-depth-40":
        manifest["configuration"]["channels"] = json.loads(nest(40))
        (kit / "agent-kit.json").write_text(json.dumps(manifest))
    elif mutation == "config-list":
        manifest["configuration"] = [1, 2]
        (kit / "agent-kit.json").write_text(json.dumps(manifest))
    elif mutation == "channels-nested":
        manifest["configuration"]["channels"] = [[1], {"a": 1}]
        (kit / "agent-kit.json").write_text(json.dumps(manifest))
    elif mutation == "endpoint-object":
        manifest["configuration"]["endpoint"] = {"scheme": "https"}
        (kit / "agent-kit.json").write_text(json.dumps(manifest))
    elif mutation == "examples-toplevel-list":
        (kit / "examples.json").write_text("[1]")
        _rehash(kit, "examples.json")
    elif mutation == "examples-depth-33":
        (kit / "examples.json").write_text('{"x":' + nest(32) + "}")
        _rehash(kit, "examples.json")
    elif mutation == "invalid-utf8":
        (kit / "examples.json").write_bytes(b'{"x":"\xff\xfe"}')
        _rehash(kit, "examples.json")
    elif mutation == "bigint-5000-digits":
        (kit / "agent-kit.json").write_text('{"x":' + "9" * 5000 + "}")
    elif mutation == "duplicate-key-depth":
        (kit / "agent-kit.json").write_text('{"a":1,"a":' + nest(33) + "}")
    before = {str(p.relative_to(tmp_path)): p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    args = (["agent-kit", "inspect", "--kit", str(kit)] if operation == "inspect" else
            ["agent-kit", "install", "--kit", str(kit), "--skills-dir", str(skills)])
    result = run_cli(args)
    after = {str(p.relative_to(tmp_path)): p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    print(f"KIT {operation}/{mutation}: {result[0]}")
    assert result == (1, "", KIT_REFUSAL)
    assert after == before and not (skills / SKILL_NAME).exists() and not list(skills.glob(".earshot-kit-*"))


def test_agent_kit_depth_boundary_is_exactly_32(kit, run_cli):
    # The accepted generated examples are shallow; a 32-deep extra value inside examples.json is
    # refused by canonical re-rendering, but must still be a normalized refusal, not a crash.
    for depth in (31, 32, 33):
        (kit / "examples.json").write_text('{"x":' + "[" * depth + "0" + "]" * depth + "}")
        _rehash(kit, "examples.json")
        assert run_cli(["agent-kit", "inspect", "--kit", str(kit)]) == (1, "", KIT_REFUSAL)
