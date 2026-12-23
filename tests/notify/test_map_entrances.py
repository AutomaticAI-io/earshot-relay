"""Real stores through host/relay HTTP and MCP without live services or credentials."""
import json
import os
import hashlib
import builtins
import queue
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from starlette.testclient import TestClient
import uvicorn

from earshot_maps.map_api import host_app
from earshot_maps.map_config import MapConfigError, open_service
from earshot_maps.map_consent import issue
from earshot_maps.map_consent import _payload, verifier
from earshot_maps.map_cli import main as map_main
from earshot_notify.store import RevisionStore
from earshot_notify import store as store_module
from earshot_relay.api import create_app

from tests.conftest import TOKEN

H = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
WRITER = "w" * 40
READER = "r" * 40


def configured(tmp_path, installation, *, writer=WRITER, sound_available=lambda *_: True):
    key = Ed25519PrivateKey.generate()
    public = tmp_path / "operator.pub"
    public.write_bytes(key.public_key().public_bytes(serialization.Encoding.PEM,
                                                     serialization.PublicFormat.SubjectPublicKeyInfo))
    db = tmp_path / "map.db"
    RevisionStore.create(db, installation, "bootstrap", "operator", "initial")
    conf = tmp_path / "map.json"
    conf.write_text(json.dumps({"installation": installation, "map": "main", "database": str(db),
        "public_key": str(public), "principals": [
            {"name": "agent", "token_env": "EARSHOT_MAP_TOKEN_AGENT", "operations":
             ["active", "history", "reconcile", "propose", "approve", "reject", "undo"]},
            {"name": "reader", "token_env": "EARSHOT_MAP_TOKEN_READER", "operations":
             ["active", "history", "reconcile"]}]}))
    env = {"EARSHOT_MAP_TOKEN_AGENT": writer, "EARSHOT_MAP_TOKEN_READER": READER}
    service = open_service(str(conf), env, sound_available=sound_available)
    return service, key, db


def path(installation):
    return f"/v1/maps/{installation}/main"


def headers(token):
    return {"Authorization": f"Bearer {token}"} if token else {}


def rpc(client, token, tool, args):
    r = client.post("/mcp", headers={**H, **headers(token)}, json={"jsonrpc": "2.0", "id": 1,
         "method": "tools/call", "params": {"name": tool, "arguments": args}})
    return r


def submit(client, installation, token, sid, op, intent, proof=None):
    return client.post(path(installation) + "/submissions", headers=headers(token),
        json={"submission_id": sid, "operation": op, "intent": intent, "proof": proof})


def proposal():
    changes = [
        {"id": "first", "operation": "put_rule", "target": "build", "value": {
            "id": "build", "match": {"type": "example.event"},
            "action": {"sound_id": "tone", "speech": "none", "urgency": "normal"}}},
        {"id": "second", "operation": "put_default", "target": "urn:example", "value": {
            "source": "urn:example", "action": {"sound_id": "tone", "speech": "none", "urgency": "normal"}}}]
    return {"base_revision": 1, "changes_json": json.dumps(changes), "author": "agent", "reason": "draft"}


def test_host_real_store_matrix_and_scope(tmp_path):
    a, key, db_a = configured(_dir(tmp_path, "a"), "install-a")
    b, _, db_b = configured(_dir(tmp_path, "b"), "install-b", writer="b" * 40)
    with TestClient(host_app(a)) as c:
        for token in (None, "x" * 40, READER, "b" * 40):
            r = submit(c, "install-a", token, "denied", "propose", proposal())
            assert r.status_code >= 400
        assert c.get(path("install-b") + "/history", headers=headers(WRITER)).status_code >= 400
        assert c.get(path("install-a") + "/active", headers=headers(READER)).json()["revision"]["revision"] == 1
        assert submit(c, "install-a", WRITER, "p", "propose", proposal()).json()["revision"] == 2
        assert c.get(path("install-a") + "/active", headers=headers(WRITER)).json()["revision"]["revision"] == 1
        history = c.get(path("install-a") + "/history", headers=headers(WRITER)).json()
        assert [r["state"] for r in history["revisions"]] == ["approved", "proposed"]
        binding = {"operation": "approve", "submission_id": "a", "base_revision": 1,
                   "proposal_revision": 2, "approved_change_ids": ["first"]}
        intent = {"base_revision": 1, "proposal_revision": 2, "approved_change_ids": ["first"],
                  "author": "agent", "reason": "approved"}
        assert submit(c, "install-a", WRITER, "bad", "approve", intent).json()["status"] == "not-applied"
        assert submit(c, "install-a", WRITER, "wrong", "approve", intent,
                      issue(key, "install-a", "main", binding)).json()["status"] == "not-applied"
        proof = issue(key, "install-a", "main", binding)
        assert submit(c, "install-a", WRITER, "a", "approve", intent, proof).json()["revision"] == 3
        active = c.get(path("install-a") + "/active", headers=headers(WRITER)).json()["revision"]
        assert [r["id"] for r in active["rules"]] == ["build"] and active["source_defaults"] == []
        assert c.get(path("install-a") + "/submissions/a", headers=headers(WRITER)).json()["status"] == "applied"
        assert submit(c, "install-a", WRITER, "stale", "propose", proposal()).json()["status"] == "not-applied"
        assert submit(c, "install-a", WRITER, "reject", "reject", {"proposal_revision": 2,
              "author": "agent", "reason": "reject"}).json()["status"] == "not-applied"
        undo = {"base_revision": 3, "restores_revision": 1, "author": "agent", "reason": "restore"}
        proof = issue(key, "install-a", "main", {"operation": "undo", "submission_id": "u",
              "base_revision": 3, "restores_revision": 1})
        assert submit(c, "install-a", WRITER, "u", "undo", undo, proof).json()["revision"] == 4
        assert c.get(path("install-a") + "/active", headers=headers(WRITER)).json()["revision"]["rules"] == []
        result = rpc(c, WRITER, "map_active", {"installation": "install-a", "map_name": "main"}).json()["result"]
        assert json.loads(result["content"][0]["text"])["revision"]["revision"] == 4, result
        for token in (None, "x" * 40, "b" * 40):
            r = rpc(c, token, "map_history", {"installation": "install-a", "map_name": "main"})
            assert r.status_code >= 400 or r.json().get("result", {}).get("isError")
        assert rpc(c, READER, "map_submit", {"installation": "install-a", "map_name": "main",
            "submission_id": "no", "operation": "propose", "intent": proposal()}).json()["result"]["isError"]
    assert json.loads(b.store.active())["revision"] == 1
    assert db_a.exists() and db_b.exists()


def _dir(root, name):
    p = root / name
    p.mkdir()
    return p


def test_relay_map_route_uses_separate_policy(tmp_path, make_relay):
    a, _, _ = configured(_dir(tmp_path, "a"), "relay-a", writer=TOKEN)
    relay = make_relay()
    with TestClient(create_app(relay, map_service=a)) as c:
        assert c.get(path("relay-a") + "/active", headers=headers(TOKEN)).status_code == 200
        assert c.get(path("relay-a") + "/active", headers=headers("x" * 40)).status_code >= 400
        result = rpc(c, TOKEN, "map_history", {"installation": "relay-a", "map_name": "main"}).json()["result"]
        assert json.loads(result["content"][0]["text"])["active_revision"] == 1, result
        assert c.get("/v1/messages", headers=headers(READER)).status_code >= 400


def _server(app):
    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_config=None, access_log=False)
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.02)
    assert server.started
    return server, thread, f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"


def test_host_cli_and_stdio_without_relay(tmp_path):
    service, _, _ = configured(_dir(tmp_path, "host"), "host-alone")
    server, thread, url = _server(host_app(service))
    source = Path(__file__).resolve().parents[2]
    host_source = os.environ.get("EARSHOT_HOST_SOURCE")
    if host_source:
        assert Path(host_source).is_file()
    # A host checkout can be supplied explicitly. The only network endpoint is
    # the fixture-owned dynamic loopback port. No standalone relay is started.
    env = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(source / "src"),
           "TMPDIR": str(tmp_path), "EARSHOT_MAP_TOKEN_AGENT": WRITER,
           "EARSHOT_MAP_TOKEN_READER": READER}
    try:
        executables = [["-m", "earshot_maps.map_cli"], ["-m", "earshot_relay", "map"]]
        if host_source:
            executables.append([host_source, "map"])
        for executable in executables:
            command = [sys.executable, *executable, "active", "--url", url,
                       "--token-env", "EARSHOT_MAP_TOKEN_READER", "--installation", "host-alone", "--map", "main"]
            r = subprocess.run(command, env=env, capture_output=True, text=True, timeout=15)
            assert r.returncode == 0, r.stderr
            assert json.loads(r.stdout)["revision"]["revision"] == 1
        missing = subprocess.run([sys.executable, "-m", "earshot_maps.map_cli", "active",
            "--url", url, "--token-env", "EARSHOT_MAP_TOKEN_MISSING", "--installation", "host-alone",
            "--map", "main"], env=env, capture_output=True, text=True, timeout=15)
        assert missing.returncode != 0
        unknown = subprocess.run([sys.executable, "-m", "earshot_maps.map_cli", "reconcile",
            "--url", url, "--token-env", "EARSHOT_MAP_TOKEN_READER", "--installation", "host-alone",
            "--map", "main", "--submission-id", "never-submitted"],
            env=env, capture_output=True, text=True, timeout=15)
        assert unknown.returncode != 0 and json.loads(unknown.stdout)["status"] == "unknown"
        intent_file = tmp_path / "reader-intent.json"
        intent_file.write_text(json.dumps(proposal()))
        denied = subprocess.run([sys.executable, "-m", "earshot_maps.map_cli", "submit",
            "--url", url, "--token-env", "EARSHOT_MAP_TOKEN_READER", "--installation", "host-alone",
            "--map", "main", "--submission-id", "denied", "--operation", "propose",
            "--intent-file", str(intent_file)], env=env, capture_output=True, text=True, timeout=15)
        assert denied.returncode != 0
        proc = subprocess.Popen([sys.executable, "-m", "earshot_maps.map_cli", "mcp", "--url", url,
                                 "--token-env", "EARSHOT_MAP_TOKEN_READER"], env=env,
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        lines = queue.Queue()
        threading.Thread(target=lambda: [lines.put(line) for line in proc.stdout], daemon=True).start()
        def request(body):
            proc.stdin.write(json.dumps(body) + "\n")
            proc.stdin.flush()
            return json.loads(lines.get(timeout=15))
        try:
            request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                "protocolVersion": "2025-06-18", "capabilities": {},
                "clientInfo": {"name": "pytest", "version": "0"}}})
            history = request({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
                "name": "map_history", "arguments": {"installation": "host-alone", "map_name": "main"}}})
            assert json.loads(history["result"]["content"][0]["text"])["active_revision"] == 1
            refused = request({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
                "name": "map_submit", "arguments": {"installation": "host-alone", "map_name": "main",
                "submission_id": "denied", "operation": "propose", "intent": proposal()}}})
            assert refused["result"]["isError"]
        finally:
            proc.stdin.close()
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()
    finally:
        server.should_exit = True
        thread.join(10)


@pytest.mark.parametrize("kind", ["host", "relay"])
@pytest.mark.parametrize("entrance", ["http", "mcp", "cli"])
def test_operation_matrix(tmp_path, make_relay, kind, entrance):
    installation = f"{kind}-{entrance}"
    token = WRITER if kind == "host" else TOKEN
    service, key, _ = configured(_dir(tmp_path, "map"), installation, writer=token)
    app = host_app(service) if kind == "host" else create_app(make_relay(), map_service=service)
    server = thread = None
    if entrance == "cli":
        server, thread, url = _server(app)
    else:
        client = TestClient(app)
        client.__enter__()

    def invoke(op, *, sid=None, intent=None, proof=None):
        if entrance == "http":
            if op == "submit":
                r = submit(client, installation, token, sid, intent[0], intent[1], proof)
            else:
                suffix = op if op != "reconcile" else "submissions/" + sid
                r = client.get(path(installation) + "/" + suffix, headers=headers(token))
            assert r.status_code == 200, r.text
            return r.json()
        if entrance == "mcp":
            name = "map_submit" if op == "submit" else "map_" + op
            args = {"installation": installation, "map_name": "main"}
            if sid:
                args["submission_id"] = sid
            if intent:
                args.update(operation=intent[0], intent=intent[1], proof=proof)
            r = rpc(client, token, name, args)
            assert r.status_code == 200, r.text
            data = r.json()["result"]
            assert not data["isError"], data
            return json.loads(data["content"][0]["text"])
        env = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src"),
               "TMPDIR": str(tmp_path), "EARSHOT_MAP_TOKEN_AGENT": token}
        cmd = [sys.executable, "-m", "earshot_relay", "map", op,
               "--url", url, "--token-env", "EARSHOT_MAP_TOKEN_AGENT",
               "--installation", installation, "--map", "main"]
        if sid:
            cmd += ["--submission-id", sid]
        if intent:
            intent_file = tmp_path / "intent.json"
            intent_file.write_text(json.dumps(intent[1]))
            cmd += ["--operation", intent[0], "--intent-file", str(intent_file)]
            if proof:
                proof_file = tmp_path / "proof.txt"
                proof_file.write_text(proof)
                cmd += ["--proof-file", str(proof_file)]
        r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=15)
        assert r.returncode == 0, (r.stderr, r.stdout)
        return json.loads(r.stdout)

    try:
        assert invoke("active")["revision"]["revision"] == 1
        assert invoke("submit", sid="p1", intent=("propose", proposal()))["revision"] == 2
        assert invoke("active")["revision"]["revision"] == 1
        assert invoke("history")["active_revision"] == 1
        approve = {"base_revision": 1, "proposal_revision": 2, "approved_change_ids": ["first"],
                   "author": "agent", "reason": "select first"}
        binding = {"operation": "approve", "submission_id": "a1", "base_revision": 1,
                   "proposal_revision": 2, "approved_change_ids": ["first"]}
        assert invoke("submit", sid="a1", intent=("approve", approve),
                      proof=issue(key, installation, "main", binding))["revision"] == 3
        assert invoke("reconcile", sid="a1")["status"] == "applied"
        active = invoke("active")["revision"]
        assert [r["id"] for r in active["rules"]] == ["build"] and active["source_defaults"] == []
        delete = {"base_revision": 3, "changes_json": json.dumps([{"id": "delete",
            "operation": "delete_rule", "target": "build", "value": None}]),
            "author": "agent", "reason": "draft deletion"}
        assert invoke("submit", sid="p2", intent=("propose", delete))["revision"] == 4
        reject = {"proposal_revision": 4, "author": "agent", "reason": "keep build"}
        assert invoke("submit", sid="r2", intent=("reject", reject))["revision"] == 5
        assert invoke("active")["revision"]["revision"] == 3
        undo = {"base_revision": 3, "restores_revision": 1, "author": "agent", "reason": "restore empty"}
        binding = {"operation": "undo", "submission_id": "u", "base_revision": 3, "restores_revision": 1}
        assert invoke("submit", sid="u", intent=("undo", undo),
                      proof=issue(key, installation, "main", binding))["revision"] == 6
        assert invoke("active")["revision"]["rules"] == []
        default_change = proposal()
        default_change["base_revision"] = 6
        default_change["changes_json"] = json.dumps(json.loads(default_change["changes_json"])[1:])
        assert invoke("submit", sid="p3", intent=("propose", default_change))["revision"] == 7
        approve_default = {"base_revision": 6, "proposal_revision": 7, "approved_change_ids": ["second"],
                           "author": "agent", "reason": "enable default"}
        binding = {"operation": "approve", "submission_id": "a3", "base_revision": 6,
                   "proposal_revision": 7, "approved_change_ids": ["second"]}
        assert invoke("submit", sid="a3", intent=("approve", approve_default),
                      proof=issue(key, installation, "main", binding))["revision"] == 8
        assert [d["source"] for d in invoke("active")["revision"]["source_defaults"]] == ["urn:example"]
        remove_default = {"base_revision": 8, "changes_json": json.dumps([{"id": "remove-default",
            "operation": "delete_default", "target": "urn:example", "value": None}]),
            "author": "agent", "reason": "remove default"}
        assert invoke("submit", sid="p4", intent=("propose", remove_default))["revision"] == 9
        approve_remove = {"base_revision": 8, "proposal_revision": 9,
                          "approved_change_ids": ["remove-default"], "author": "agent", "reason": "approve removal"}
        binding = {"operation": "approve", "submission_id": "a4", "base_revision": 8,
                   "proposal_revision": 9, "approved_change_ids": ["remove-default"]}
        assert invoke("submit", sid="a4", intent=("approve", approve_remove),
                      proof=issue(key, installation, "main", binding))["revision"] == 10
        assert invoke("active")["revision"]["source_defaults"] == []
        assert [r["state"] for r in invoke("history")["revisions"]] == [
            "approved", "proposed", "approved", "proposed", "rejected", "approved",
            "proposed", "approved", "proposed", "approved"]
    finally:
        if entrance == "cli":
            server.should_exit = True
            thread.join(10)
        else:
            client.__exit__(None, None, None)


@pytest.mark.parametrize("case", ["absent", "forged", "altered", "self-issued", "cross-install", "stale"])
def test_approval_evidence_refusal_through_http(tmp_path, case):
    service, key, _ = configured(_dir(tmp_path, "map"), "proof-a")
    with TestClient(host_app(service)) as c:
        assert submit(c, "proof-a", WRITER, "p", "propose", proposal()).json()["revision"] == 2
        binding = {"operation": "approve", "submission_id": "a", "base_revision": 1,
                   "proposal_revision": 2, "approved_change_ids": ["first"]}
        intent = {"base_revision": 1, "proposal_revision": 2, "approved_change_ids": ["first"],
                  "author": "agent", "reason": "attempt"}
        if case == "absent":
            proof = None
        elif case in ("forged", "self-issued"):
            proof = issue(Ed25519PrivateKey.generate(), "proof-a", "main", binding)
        elif case == "altered":
            valid = issue(key, "proof-a", "main", binding)
            proof = ("A" if valid[0] != "A" else "B") + valid[1:]
        elif case == "cross-install":
            proof = issue(key, "proof-b", "main", binding)
        else:
            proof = issue(key, "proof-a", "main", {**binding, "base_revision": 2})
        result = submit(c, "proof-a", WRITER, "a", "approve", intent, proof).json()
        assert result["status"] == "not-applied"
        assert c.get(path("proof-a") + "/active", headers=headers(WRITER)).json()["revision"]["revision"] == 1


def test_unknown_reconciliation_and_intervening_revision(tmp_path, monkeypatch):
    service, _, _ = configured(_dir(tmp_path, "map"), "outcome")
    with TestClient(host_app(service)) as c:
        def lose_after(stage):
            if stage == "after_commit":
                raise OSError("response lost")
        monkeypatch.setattr(store_module, "_operation_point", lose_after)
        result = submit(c, "outcome", WRITER, "lost-after", "propose", proposal()).json()
        assert result["status"] == "unknown"
        monkeypatch.setattr(store_module, "_operation_point", lambda _: None)
        assert c.get(path("outcome") + "/submissions/lost-after", headers=headers(WRITER)).json()["revision"] == 2
        # Another revision may land; exact correlation still identifies the first.
        reject = {"proposal_revision": 2, "author": "agent", "reason": "reject"}
        assert submit(c, "outcome", WRITER, "later", "reject", reject).json()["revision"] == 3
        assert c.get(path("outcome") + "/submissions/lost-after", headers=headers(WRITER)).json()["revision"] == 2
        def lose_before(stage):
            if stage == "before_commit":
                raise OSError("writer interrupted")
        monkeypatch.setattr(store_module, "_operation_point", lose_before)
        result = submit(c, "outcome", WRITER, "lost-before", "propose", proposal()).json()
        assert result["status"] == "unknown"
        assert c.get(path("outcome") + "/submissions/lost-before", headers=headers(WRITER)).json()["status"] == "unknown"
        monkeypatch.setattr(store_module, "_operation_point", lambda _: None)
        service.store.fence("lost-before")
        assert c.get(path("outcome") + "/submissions/lost-before", headers=headers(WRITER)).json()["status"] == "not-applied"
        assert c.get(path("outcome") + "/active", headers=headers(WRITER)).json()["revision"]["revision"] == 1


def test_unavailable_reconciliation_is_unknown(tmp_path, monkeypatch):
    service, _, _ = configured(_dir(tmp_path, "map"), "unavailable")
    with TestClient(host_app(service)) as c:
        monkeypatch.setattr(service.store, "reconcile", lambda _: (_ for _ in ()).throw(OSError("offline")))
        result = c.get(path("unavailable") + "/submissions/exact", headers=headers(WRITER)).json()
        assert result == {"installation": "unavailable", "map": "main", "submission_id": "exact",
                          "status": "unknown"}


def test_activation_failure_through_adapter(tmp_path):
    service, key, _ = configured(_dir(tmp_path, "map"), "activation", sound_available=lambda *_: False)
    with TestClient(host_app(service)) as c:
        assert submit(c, "activation", WRITER, "p", "propose", proposal()).json()["revision"] == 2
        intent = {"base_revision": 1, "proposal_revision": 2, "approved_change_ids": ["first"],
                  "author": "agent", "reason": "attempt"}
        binding = {"operation": "approve", "submission_id": "a", "base_revision": 1,
                   "proposal_revision": 2, "approved_change_ids": ["first"]}
        result = submit(c, "activation", WRITER, "a", "approve", intent,
                        issue(key, "activation", "main", binding)).json()
        assert result["status"] == "not-applied" and "sound_unavailable" in result["detail"]
        assert c.get(path("activation") + "/active", headers=headers(WRITER)).json()["revision"]["revision"] == 1


def test_approval_cas_refuses_intervening_active_revision(tmp_path):
    service, key, _ = configured(_dir(tmp_path, "map"), "cas")
    with TestClient(host_app(service)) as c:
        assert submit(c, "cas", WRITER, "p1", "propose", proposal()).json()["revision"] == 2
        first = {"base_revision": 1, "proposal_revision": 2, "approved_change_ids": ["first"],
                 "author": "agent", "reason": "first"}
        proof = issue(key, "cas", "main", {"operation": "approve", "submission_id": "a1",
            "base_revision": 1, "proposal_revision": 2, "approved_change_ids": ["first"]})
        assert submit(c, "cas", WRITER, "a1", "approve", first, proof).json()["revision"] == 3
        second = {"base_revision": 3, "changes_json": json.dumps([{"id": "remove",
            "operation": "delete_rule", "target": "build", "value": None}]),
            "author": "agent", "reason": "second"}
        assert submit(c, "cas", WRITER, "p2", "propose", second).json()["revision"] == 4
        undo = {"base_revision": 3, "restores_revision": 1, "author": "agent", "reason": "restore"}
        proof = issue(key, "cas", "main", {"operation": "undo", "submission_id": "u",
            "base_revision": 3, "restores_revision": 1})
        assert submit(c, "cas", WRITER, "u", "undo", undo, proof).json()["revision"] == 5
        stale = {"base_revision": 3, "proposal_revision": 4, "approved_change_ids": ["remove"],
                 "author": "agent", "reason": "stale"}
        proof = issue(key, "cas", "main", {"operation": "approve", "submission_id": "stale",
            "base_revision": 3, "proposal_revision": 4, "approved_change_ids": ["remove"]})
        result = submit(c, "cas", WRITER, "stale", "approve", stale, proof).json()
        assert result["status"] == "not-applied" and result["detail"] == "stale_base"
        assert c.get(path("cas") + "/active", headers=headers(WRITER)).json()["revision"]["revision"] == 5


@pytest.mark.parametrize("kind", ["host", "relay"])
def test_http_and_http_mcp_credentials_do_not_cross_scope(tmp_path, make_relay, kind):
    token = WRITER if kind == "host" else TOKEN
    a, _, _ = configured(_dir(tmp_path, "a"), "scope-a", writer=token)
    b, _, _ = configured(_dir(tmp_path, "b"), "scope-b", writer="b" * 40)
    app = host_app(a) if kind == "host" else create_app(make_relay(), map_service=a)
    with TestClient(app) as c:
        for credential in (None, "x" * 40, "b" * 40):
            assert c.get(path("scope-a") + "/history", headers=headers(credential)).status_code >= 400
            r = rpc(c, credential, "map_history", {"installation": "scope-a", "map_name": "main"})
            assert r.status_code >= 400 or r.json().get("result", {}).get("isError")
        for credential in (READER, "x" * 40, "b" * 40, None):
            assert submit(c, "scope-a", credential, "forbidden", "propose", proposal()).status_code >= 400
            r = rpc(c, credential, "map_submit", {"installation": "scope-a", "map_name": "main",
                "submission_id": "forbidden", "operation": "propose", "intent": proposal()})
            assert r.status_code >= 400 or r.json().get("result", {}).get("isError")
        assert c.get(path("scope-b") + "/history", headers=headers(token)).status_code >= 400
        assert json.loads(a.store.active())["revision"] == 1
        assert json.loads(b.store.active())["revision"] == 1
    other_app = host_app(b) if kind == "host" else create_app(make_relay(), map_service=b)
    with TestClient(other_app) as other:
        assert other.get(path("scope-b") + "/active", headers=headers("b" * 40)).json()["revision"]["revision"] == 1
        assert other.get(path("scope-a") + "/history", headers=headers("b" * 40)).status_code >= 400
        assert other.get(path("scope-b") + "/history", headers=headers(token)).status_code >= 400


@pytest.mark.parametrize("kind", ["host", "relay"])
def test_stdio_process_credentials(tmp_path, make_relay, kind):
    token = WRITER if kind == "host" else TOKEN
    root = _dir(tmp_path, "a")
    service, _, _ = configured(root, "stdio-a", writer=token)
    app = host_app(service) if kind == "host" else create_app(make_relay(), map_service=service)
    server, thread, url = _server(app)
    base = {"PATH": os.environ.get("PATH", ""),
            "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src"),
            "TMPDIR": str(tmp_path), "EARSHOT_MAP_CONFIG": str(root / "map.json")}
    if kind == "host":
        command = [sys.executable, "-m", "earshot_maps.map_cli", "mcp", "--url", url,
                   "--token-env", "EARSHOT_MAP_TOKEN_PROCESS"]
        key_name = "EARSHOT_MAP_TOKEN_PROCESS"
    else:
        command = [sys.executable, "-m", "earshot_relay", "mcp"]
        base["EARSHOT_API_URL"] = url
        key_name = "EARSHOT_API_TOKEN"
    try:
        absent = subprocess.run(command, env=base, capture_output=True, text=True, timeout=10)
        assert absent.returncode != 0
        for credential, allowed_read in (("x" * 40, False), ("b" * 40, False), (READER, True)):
            env = {**base, key_name: credential}
            proc = subprocess.Popen(command, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True)
            lines = queue.Queue()
            threading.Thread(target=lambda: [lines.put(line) for line in proc.stdout], daemon=True).start()
            def request(body):
                proc.stdin.write(json.dumps(body) + "\n")
                proc.stdin.flush()
                return json.loads(lines.get(timeout=15))
            try:
                request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                    "protocolVersion": "2025-06-18", "capabilities": {},
                    "clientInfo": {"name": "pytest", "version": "0"}}})
                read = request({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
                    "name": "map_history", "arguments": {"installation": "stdio-a", "map_name": "main"}}})
                assert (not read["result"]["isError"]) is allowed_read, read
                write = request({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
                    "name": "map_submit", "arguments": {"installation": "stdio-a", "map_name": "main",
                    "submission_id": "denied", "operation": "propose", "intent": proposal()}}})
                assert write["result"]["isError"], write
            finally:
                proc.stdin.close()
                try:
                    proc.wait(5)
                except subprocess.TimeoutExpired:
                    proc.kill()
        assert json.loads(service.store.active())["revision"] == 1
    finally:
        server.should_exit = True
        thread.join(10)


def test_operator_issuer_requires_separate_confirmation(tmp_path, monkeypatch, capsys):
    key = Ed25519PrivateKey.generate()
    private = key.private_bytes(serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    monkeypatch.setenv("EARSHOT_MAP_SIGNING_KEY_PEM", private)
    binding = {"operation": "undo", "submission_id": "confirmed", "base_revision": 3,
               "restores_revision": 1}
    binding_file = tmp_path / "binding.json"
    binding_file.write_text(json.dumps(binding))
    argv = ["issue", "--installation", "issuer-a", "--map", "main", "--binding-file", str(binding_file)]
    class Terminal:
        def isatty(self):
            return True
    monkeypatch.setattr(sys, "stdin", Terminal())
    monkeypatch.setattr(builtins, "input", lambda prompt: "wrong")
    assert map_main(argv) == 1
    digest = hashlib.sha256(_payload("issuer-a", "main", binding)).hexdigest()[:16]
    monkeypatch.setattr(builtins, "input", lambda prompt: f"APPROVE {digest}")
    assert map_main(argv) == 0
    proof = capsys.readouterr().out.strip()
    assert verifier(key.public_key(), "main")("issuer-a", binding, proof) is True
    assert verifier(key.public_key(), "main")("issuer-b", binding, proof) is False


def test_config_and_missing_store_fail_closed(tmp_path):
    with pytest.raises(MapConfigError):
        open_service(environ={})
    root = _dir(tmp_path, "config")
    _, _, db = configured(root, "configured")
    config = root / "map.json"
    with pytest.raises(MapConfigError):
        open_service(str(config), {})
    body = json.loads(config.read_text())
    body["database"] = str(root / "not-created.db")
    config.write_text(json.dumps(body))
    with pytest.raises(sqlite3.OperationalError):
        open_service(str(config), {"EARSHOT_MAP_TOKEN_AGENT": WRITER,
                                   "EARSHOT_MAP_TOKEN_READER": READER})
    assert db.exists() and not (root / "not-created.db").exists()
