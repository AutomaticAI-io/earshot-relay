"""EARS-84 S1/S3: actual ASGI entrypoints with locked DB and independent ID/name order."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
import json
import threading
import time

import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519, x25519
from starlette.testclient import TestClient

from earshot_relay.api import create_app
from earshot_relay.control import Control
from earshot_relay.pairing import Pairing, VERSION, encode, fingerprint, proof_bytes, test_proof as device_proof
from earshot_relay.service import Relay
from .conftest import TOKEN
from .test_pairing import rig


@pytest.mark.parametrize("lock_mode", ["EXCLUSIVE", "IMMEDIATE"])
@pytest.mark.parametrize("action", ["challenge", "claim", "redeem", "send", "report", "result"])
def test_all_pairing_session_work_stays_off_asgi_loop(rig, monkeypatch, lock_mode, action):
    ref = "A" * 43  # A syntactically valid unknown locator is not authority.
    payload = {"version": VERSION, "session": ref}
    if action == "claim":
        payload.update(signing_key="A" * 43, encryption_key="A" * 43, signature="A" * 86)
    elif action == "redeem":
        payload.update(fingerprint="0000-" * 7 + "0000", signature="A" * 86)
    elif action in ("send", "report", "result"):
        payload = {"version": "speaker-test.v1", "device": "speaker", "enrollment": ref,
                   "request_id": "a" * 32, "signature": "A" * 86}
        if action == "report":
            payload["status"] = "finished"
    endpoint = f"/v1/{'pairing' if action in ('challenge', 'claim', 'redeem') else 'speaker-test'}/{action}"
    actual_connect = rig.relay.control.connect
    entered = threading.Event()
    threads, statements = [], []
    def observed_connect():
        db = actual_connect()
        threads.append(threading.current_thread().name)
        db.set_trace_callback(statements.append)
        entered.set()
        return db
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as http:
        with closing(rig.control.connect()) as lock:
            lock.execute("BEGIN " + lock_mode)
            monkeypatch.setattr(rig.relay.control, "connect", observed_connect)
            with ThreadPoolExecutor(max_workers=2) as pool:
                request = pool.submit(http.post, endpoint, json=payload)
                try:
                    assert entered.wait(2)
                    started = time.monotonic()
                    health = pool.submit(http.get, "/healthz").result(timeout=.2)
                    elapsed = time.monotonic() - started
                    assert health.status_code == 200
                finally:
                    lock.rollback()
                refusal = request.result(timeout=3)
    assert refusal.status_code == 403
    assert refusal.json() == {"error": {"code": "pairing_refused", "message": "pairing request refused"}}
    assert threads and all(name.startswith("AnyIO worker thread") for name in threads)
    assert not any("CREATE " in sql.upper() for sql in statements)
    if action in ("challenge", "claim", "redeem"):
        assert "BEGIN IMMEDIATE" not in statements  # Unknown refs never seek a write lock.
    assert not rig.writer.writes
    print(f"{action}/{lock_mode}: real 5s busy timeout; health={elapsed:.4f}s; worker-only DB; refusal=403; no DDL")


def test_unknown_pairing_request_does_not_initialize_missing_schema(rig):
    settings = replace(rig.settings, control_db=str(rig.private / "uninitialized.db"))
    control = Control.initialize(settings.control_db, settings, rig.control.contract, TOKEN)
    relay = Relay(settings, rig.store, rig.writer)
    with TestClient(create_app(relay, mcp=False), base_url=settings.public_url) as http:
        response = http.post("/v1/pairing/challenge", json={"version": VERSION, "session": "A" * 43})
        assert response.status_code == 403
    with closing(control.connect()) as db:
        assert not db.execute("SELECT name FROM sqlite_master WHERE name LIKE 'pairing_%'").fetchall()
    assert not rig.writer.writes


@pytest.mark.parametrize("approved_ids, expected", [(["aa", "zz", "zero"], "other"),
                                                    (["zero", "zz", "aa"], "other"),
                                                    (["aa", "zero"], "phone")])
def test_signed_test_uses_approved_normal_names_not_ids(rig, approved_ids, expected):
    contract = json.loads(json.dumps(rig.control.contract))
    contract["channels"] = [{"id": "aa", "name": "phone", "workspace_id": "ws"},
                            {"id": "zz", "name": "other", "workspace_id": "ws"},
                            {"id": "zero", "name": "alarm", "workspace_id": "ws"}]
    settings = replace(rig.settings, control_db=str(rig.private / "names.db"))
    control = Control.initialize(settings.control_db, settings, contract, TOKEN)
    pairing = Pairing(control)
    ref = pairing.start(TOKEN, "speaker", approved_ids)["session"]
    sign, enc = ed25519.Ed25519PrivateKey.generate(), x25519.X25519PrivateKey.generate()
    transcript = dict(pairing.discover(ref), signing_key=encode(sign.public_key().public_bytes_raw()),
                      encryption_key=encode(enc.public_key().public_bytes_raw()))
    pairing.claim(ref, transcript["signing_key"], transcript["encryption_key"],
                  encode(sign.sign(proof_bytes("claim", transcript))))
    names = [c["name"] for c in transcript["channels"]]
    rig.handoff.write_text(json.dumps(dict(rig.value, channels=names)))
    pairing.approve(TOKEN, ref, fingerprint(transcript), rig.handoff)
    pairing.redeem(ref, fingerprint(transcript), encode(sign.sign(proof_bytes("redeem", transcript))))
    relay = Relay(settings, rig.store, rig.writer)
    request_id = "1" * 32
    payload = {"version": "speaker-test.v1", "device": "speaker", "enrollment": ref, "request_id": request_id,
               "signature": encode(sign.sign(device_proof("send", "speaker", ref, request_id)))}
    with TestClient(create_app(relay, mcp=False), base_url=settings.public_url) as http:
        response = http.post("/v1/speaker-test/send", json=payload)
        assert response.status_code == 200 and response.json()["state"] == "stored"
        assert http.post("/v1/speaker-test/send", json=payload).json() == response.json()
    assert len(rig.writer.writes) == 1
    assert rig.writer.writes[0][0].startswith(expected + "/")
    assert expected in names and expected != "alarm"
    assert {c["id"] for c in control.contract["channels"]} == {"aa", "zz", "zero"}
    with closing(control.connect()) as db:
        assert db.execute("SELECT COUNT(*) FROM principals").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM grants").fetchone()[0] == 0
    print(f"ID aa=phone zz=other; approved={approved_ids}; selected={expected}; no alarm or grant expansion")
