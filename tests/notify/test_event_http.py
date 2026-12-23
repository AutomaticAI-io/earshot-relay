import json
import os
import socket
import threading
import time
from types import SimpleNamespace

import httpx
import pytest
import uvicorn

from starlette.testclient import TestClient

from earshot_maps.map_api import host_app
from earshot_notify.admission import AdmissionStore
from earshot_notify.event_config import EventService
from earshot_notify.event_door import MEDIA_TYPE
from earshot_notify.store import RevisionStore
from earshot_relay.api import create_app, openapi_document
from earshot_relay.control import Control
from earshot_relay.config import load_settings
from earshot_relay.service import Relay
from earshot_relay.store import Store
from tests.conftest import base_env, TOKEN


@pytest.mark.parametrize("which", ["host", "relay"])
def test_owned_loopback_http_boundaries(which, tmp_path, relay, auth, capsys, monkeypatch):
    from tests.notify.test_map_entrances import configured, WRITER, READER
    from earshot_maps.map_config import open_service
    host_dir = tmp_path / "host-map"
    host_dir.mkdir()
    _, _, _ = configured(host_dir, "host-test")
    config_path = host_dir / "map.json"
    map_config = json.loads(config_path.read_text())
    for entry in map_config["principals"]:
        entry["operations"].append("event")
    config_path.write_text(json.dumps(map_config))
    real_host = open_service(str(config_path), {"EARSHOT_MAP_TOKEN_AGENT": WRITER, "EARSHOT_MAP_TOKEN_READER": READER})
    grants = {"agent" if which == "host" else "owner": ["urn:example:test"], "reader": ["urn:example:test"]}
    if which == "host":
        service = EventService(AdmissionStore.initialize(real_host.store, tmp_path / "witness"), grants)
    else:
        service = event_service(tmp_path, grants)
    app = host_app(real_host, service) if which == "host" else create_app(relay, mcp=False, event_service=service)
    path = "/events" if which == "host" else "/v1/events"
    token = WRITER if which == "host" else auth["Authorization"].split()[1]
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(16)
    server = uvicorn.Server(uvicorn.Config(app, log_config=None, access_log=False))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]})
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(.01)
        assert server.started
        url = "http://127.0.0.1:" + str(sock.getsockname()[1])
        headers = {"Authorization": "Bearer " + token, "Content-Type": MEDIA_TYPE}
        with httpx.Client(base_url=url, trust_env=False) as client:
            assert client.post(path, content=body(), headers=headers).json()["code"] == "admitted"
            alias = json.loads(body())
            alias["id"] = alias["id"].upper()
            alias["correlationid"] = alias["correlationid"].upper()
            assert client.post(path, content=json.dumps(alias).encode(), headers=headers).json()["code"] == "retry"
            service.store = AdmissionStore(service.store.revisions, tmp_path / "witness")
            assert client.post(path, content=body(), headers=headers).json()["code"] == "retry"
            (tmp_path / "witness").rename(tmp_path / "witness-offline")
            try:
                unavailable = client.post(path, content=body(), headers=headers)
                assert unavailable.status_code == 503 and unavailable.json()["code"] == "temporarily_unavailable"
            finally:
                (tmp_path / "witness-offline").rename(tmp_path / "witness")
            assert client.post(path, content=body(), headers=headers).json()["code"] == "retry"
            if which == "host":
                assert client.post(path, content=body(), headers=headers | {"Authorization": "Bearer " + READER}).json()["code"] == "retry"
            assert client.post(path, content=body("changed"), headers=headers).status_code == 409
            bad_version = json.loads(body()); bad_version["specversion"] = "2.0"
            assert client.post(path, content=json.dumps(bad_version).encode(), headers=headers).status_code == 415
            missing = json.loads(body()); del missing["correlationid"]
            assert client.post(path, content=json.dumps(missing).encode(), headers=headers).status_code == 400
            assert client.post(path, content=body(), headers=headers | {"Authorization": "Bearer invalid"}).status_code in (401, 403)
            import earshot_notify.admission as admission
            fresh = json.loads(body())
            fresh["id"] = "550e8400-e29b-41d4-a716-446655440099"
            with monkeypatch.context() as limits:
                limits.setattr(admission, "PENDING_OCCURRENCES", 0)
                full = client.post(path, content=json.dumps(fresh).encode(), headers=headers)
                assert full.status_code == 503 and full.json()["code"] == "backpressure"
            assert client.post(path, content=b"\xff", headers=headers).status_code == 400
            assert client.post(path, content=b'{"id":"x","id":"y"}', headers=headers).status_code == 400
            assert client.post(path, content=b"{}", headers=headers | {"Content-Type": "application/json"}).status_code == 415
            exact = body() + b" " * (65536 - len(body()))
            assert client.post(path, content=exact, headers=headers).json()["code"] == "retry"
            assert client.post(path, content=exact + b" ", headers=headers).status_code == 413
            assert client.post(path, content=iter([b" " * 32768, b" " * 32768, b"x"]), headers=headers).status_code == 413
            before = service.store.revisions._connection()
            with before as db:
                pending_before = db.execute("SELECT count(*) FROM admission_events").fetchone()[0]
            # Fixed, local fixture cases: the HTTP parser may reject framing before ASGI.
            authline = ("Authorization: Bearer " + token + "\r\n").encode()
            prefix = ("POST " + path + " HTTP/1.1\r\nHost: localhost\r\n").encode() + authline + ("Content-Type: " + MEDIA_TYPE + "\r\n").encode()
            for framing in (b"", b"Content-Length: 0\r\nContent-Length: 1\r\n", b"Transfer-Encoding: gzip\r\n", b"Content-Length: 0\r\nTransfer-Encoding: chunked\r\n"):
                with socket.create_connection(("127.0.0.1", sock.getsockname()[1]), timeout=3) as wire:
                    wire.sendall(prefix + framing + b"Connection: close\r\n\r\n")
                    response = wire.recv(4096)
                    assert response.startswith(b"HTTP/1.1 4")
            with socket.create_connection(("127.0.0.1", sock.getsockname()[1]), timeout=3) as wire:
                wire.sendall(prefix + b"Content-Length: 40\r\nConnection: close\r\n\r\n{")
                wire.shutdown(socket.SHUT_WR)
                assert not wire.recv(4096).startswith(b"HTTP/1.1 202")
            with service.store.revisions._connection() as db:
                assert db.execute("SELECT count(*) FROM admission_events").fetchone()[0] == pending_before
            doc = client.get("/openapi.json", headers=headers).json()
            assert MEDIA_TYPE in doc["paths"][path]["post"]["requestBody"]["content"]
            assert doc["paths"][path]["post"]["security"]
            if which == "host":
                import contextlib
                import io
                import runpy
                from pathlib import Path
                generated = io.StringIO()
                with contextlib.redirect_stdout(generated):
                    runpy.run_path(str(Path(__file__).resolve().parents[2] / "scripts" / "gen_host_openapi.py"), run_name="__main__")
                assert json.loads(generated.getvalue()) == doc
                import importlib.util
                from pathlib import Path
                host_file = os.environ.get("EARSHOT_HOST_SOURCE")
                if not host_file:
                    return
                host_path = Path(host_file)
                spec = importlib.util.spec_from_file_location("earshot_host_candidate", host_path)
                assert spec is not None and spec.loader is not None
                host_module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(host_module)
                project = tmp_path / ".project.json"
                project.write_text(json.dumps({"project_name": "Fixture"}))
                monkeypatch.setenv("EARSHOT_FIXTURE_NOTIFY", WRITER)
                args = ["notify", "--project-file", str(project), "--source", "urn:example:test", "--type", "example.test",
                        "--url", url, "--token-env", "EARSHOT_FIXTURE_NOTIFY"]
                assert host_module.main(args) == 0
                lines = capsys.readouterr().out.splitlines()
                identity = json.loads(lines[-2])
                assert json.loads(lines[-1])["code"] == "admitted"
                assert host_module.main(args + ["--id", identity["id"], "--correlationid", identity["correlationid"], "--time", identity["time"]]) == 0
                retry_lines = capsys.readouterr().out.splitlines()
                assert json.loads(retry_lines[-2]) == identity and json.loads(retry_lines[-1])["code"] == "retry"
            if which == "relay":
                assert MEDIA_TYPE in openapi_document(relay)["paths"][path]["post"]["requestBody"]["content"]
    finally:
        server.should_exit = True
        thread.join(10)
        sock.close()
        assert not thread.is_alive()


def body(value="test"):
    return json.dumps({"id": "550e8400-e29b-41d4-a716-446655440000", "source": "urn:example:test",
                       "type": "example.test", "time": "2026-12-23T12:00:00Z", "subject": "fixture",
                       "correlationid": "550e8400-e29b-41d4-a716-446655440001", "data": {"value": value}}).encode()


def event_service(tmp_path, grants):
    revisions = RevisionStore.create(tmp_path / "events.db", "test", "bootstrap", "operator", "initial")
    store = AdmissionStore.initialize(revisions, tmp_path / "witness")
    return EventService(store, grants)


def host_map():
    return SimpleNamespace(event_principal=lambda token: {"owner-token": "owner", "scoped-token": "scoped"}.get(token))


def test_host_event_admission_and_auth(tmp_path):
    service = event_service(tmp_path, {"owner": ["urn:example:test"], "scoped": ["urn:example:test"]})
    app = host_app(host_map(), service)
    headers = {"Content-Type": MEDIA_TYPE, "Authorization": "Bearer owner-token"}
    with TestClient(app) as client:
        assert client.post("/events", content=body(), headers={"Content-Type": MEDIA_TYPE}).status_code == 401
        assert client.post("/events", content=body(), headers=headers).json()["code"] == "admitted"
        assert client.post("/events", content=body(), headers=headers).json()["code"] == "retry"
        assert client.post("/events", content=body("different"), headers=headers).status_code == 409
        assert client.post("/events", content=body(), headers=headers | {"Content-Type": "application/json"}).status_code == 415
        assert client.post("/events", content=body(), headers=headers | {"Authorization": "Bearer scoped-token"}).status_code == 202
        assert "/events" in client.get("/openapi.json", headers=headers).json()["paths"]
    service.store.clock = lambda: 9999999999
    assert service.store.close("550e8400-e29b-41d4-a716-446655440000")["outcome"] == "source_disabled"


def test_relay_event_admission_and_auth(tmp_path, relay, auth):
    service = event_service(tmp_path, {"owner": ["urn:example:test"]})
    app = create_app(relay, mcp=False, event_service=service)
    headers = auth | {"Content-Type": MEDIA_TYPE}
    with TestClient(app) as client:
        assert client.post("/v1/events", content=body()).status_code == 401
        assert client.post("/v1/events", content=body(), headers=headers).json()["code"] == "admitted"
        assert client.post("/v1/events", content=body(), headers=headers).json()["code"] == "retry"
        assert client.post("/v1/events", content=body("different"), headers=headers).status_code == 409
        assert client.post("/v1/events", content=body(), headers=headers | {"Content-Type": "application/json"}).status_code == 415
        assert "/v1/events" in client.get("/openapi.json", headers=auth).json()["paths"]


def test_relay_scoped_principal_real_control(tmp_path):
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    settings = load_settings(base_env("http://127.0.0.1:9", str(tmp_path / "data"),
        EARSHOT_RELAY_CONTROL_DB=str(private / "control.db")), check_ffmpeg=False)
    contract = {"version": "control.v1", "workspace": {"id": "ws", "endpoint": settings.s3_endpoint,
                "bucket": settings.bucket, "region": settings.region},
                "channels": [{"id": "phone", "name": "phone", "workspace_id": "ws"}],
                "agents": [{"id": "agent", "workspace_id": "ws"}], "devices": []}
    control = Control.initialize(private / "control.db", settings, contract, TOKEN)
    target = private / "token"
    principal = control.issue(TOKEN, "agent", ["phone"], alarm=False, receipts=False, expires_at=None, output=target)
    token = target.read_text().strip()
    index = Store(str(tmp_path / "index.db"))
    relay = Relay(settings, index, object())
    service = event_service(tmp_path, {"scoped:" + principal: ["urn:example:test"]})
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(16)
    server = uvicorn.Server(uvicorn.Config(create_app(relay, mcp=False, event_service=service), log_config=None, access_log=False))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]})
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(.01)
        assert server.started
        url = "http://127.0.0.1:" + str(sock.getsockname()[1])
        with httpx.Client(base_url=url, trust_env=False) as client:
            headers = {"Authorization": "Bearer " + token, "Content-Type": MEDIA_TYPE}
            assert client.post("/v1/events", content=body(), headers=headers).status_code == 202
            assert client.post("/v1/events", content=body(), headers=headers | {"Authorization": "Bearer " + TOKEN}).status_code == 403
    finally:
        server.should_exit = True
        thread.join(10)
        sock.close()
        index.close()
        assert not thread.is_alive()


def test_installations_are_independent(tmp_path, relay, auth):
    host_dir = tmp_path / "a"
    relay_dir = tmp_path / "b"
    host_dir.mkdir(); relay_dir.mkdir()
    host_service = event_service(host_dir, {"owner": ["urn:example:test"]})
    relay_service = event_service(relay_dir, {"owner": ["urn:example:test"]})
    host_headers = {"Authorization": "Bearer owner-token", "Content-Type": MEDIA_TYPE}
    relay_headers = auth | {"Content-Type": MEDIA_TYPE}
    with TestClient(host_app(host_map(), host_service)) as client:
        assert client.post("/events", content=body(), headers=host_headers).json()["code"] == "admitted"
    # Host is stopped before relay sees the same ID in its independent ledger.
    with TestClient(create_app(relay, mcp=False, event_service=relay_service)) as client:
        assert client.post("/v1/events", content=body(), headers=relay_headers).json()["code"] == "admitted"
    with TestClient(host_app(host_map(), host_service)) as client:
        assert client.post("/events", content=body(), headers=host_headers).json()["code"] == "retry"


def test_notify_manifest_fail_closed(tmp_path, monkeypatch, capsys):
    from earshot_notify.event_cli import main
    project = tmp_path / ".project.json"
    monkeypatch.setenv("EARSHOT_TEST_TOKEN", "synthetic-secret-not-for-output")
    args = ["--project-file", str(project), "--source", "urn:example:test", "--type", "example.test", "--token-env", "EARSHOT_TEST_TOKEN"]
    for content in (b"{}", b"\xff", b"x" * 65537):
        project.write_bytes(content)
        assert main(args) == 1
        captured = capsys.readouterr()
        assert "synthetic-secret-not-for-output" not in captured.out + captured.err
        assert not captured.out


def test_configured_policy_port_and_default_deny(tmp_path):
    from earshot_notify.event_config import open_events
    from tests.notify.test_admission_store import Allow, approve, body as sample, ident
    db = tmp_path / "configured.db"
    revisions = RevisionStore.create(db, "test", "bootstrap", "operator", "initial",
                                     verify_consent=lambda *_: True,
                                     sound_available=lambda *_: True,
                                     device_available=lambda *_: True)
    approve(revisions)
    config = tmp_path / "events.json"
    config.write_text(json.dumps({"installation": "test", "database": str(db),
        "witness": str(tmp_path / "witness"), "grants": {"owner": ["urn:test"]}}))
    service = open_events(config, revisions=revisions, initialize=True)
    service.store.admit(sample(1), kind="raw", provenance="fixture")
    service.store.clock = lambda: 9999999999
    assert service.store.close(ident(1))["outcome"] == "source_disabled"
    service = open_events(config, revisions=revisions, policy=Allow(), sound_available=lambda *_: True)
    service.store.admit(sample(2), kind="raw", provenance="fixture")
    service.store.clock = lambda: 9999999999
    result = service.store.close(ident(2))
    assert result["outcome"] not in {"source_disabled", "policy_refused"}
    with revisions._connection() as dbconn:
        assert dbconn.execute("SELECT count(*) FROM admission_outbox").fetchone()[0] == 1
