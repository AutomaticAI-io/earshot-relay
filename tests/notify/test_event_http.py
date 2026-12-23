import json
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
def test_owned_loopback_http_boundaries(which, tmp_path, relay, auth):
    service = event_service(tmp_path, {"owner": ["urn:example:test"]})
    app = host_app(host_map(), service) if which == "host" else create_app(relay, mcp=False, event_service=service)
    path = "/events" if which == "host" else "/v1/events"
    token = "owner-token" if which == "host" else auth["Authorization"].split()[1]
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
            assert client.post(path, content=body(), headers=headers).json()["code"] == "retry"
            assert client.post(path, content=body("changed"), headers=headers).status_code == 409
            assert client.post(path, content=b"\\xff", headers=headers).status_code == 400
            assert client.post(path, content=b"{}", headers=headers | {"Content-Type": "application/json"}).status_code == 415
            assert client.post(path, content=iter([b" " * 32768, b" " * 32768, b"x"]), headers=headers).status_code == 413
            doc = client.get("/openapi.json", headers=headers).json()
            assert MEDIA_TYPE in doc["paths"][path]["post"]["requestBody"]["content"]
            assert doc["paths"][path]["post"]["security"]
            if which == "host":
                from earshot_notify.event_cli import main as notify
                project = tmp_path / ".project.json"
                project.write_text(json.dumps({"project_name": "Fixture"}))
                import os
                os.environ["EARSHOT_FIXTURE_NOTIFY"] = "owner-token"
                try:
                    assert notify(["--project-file", str(project), "--source", "urn:example:test", "--type", "example.test",
                                   "--url", url, "--token-env", "EARSHOT_FIXTURE_NOTIFY"]) == 0
                finally:
                    del os.environ["EARSHOT_FIXTURE_NOTIFY"]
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
    try:
        with TestClient(create_app(relay, mcp=False, event_service=service)) as client:
            headers = {"Authorization": "Bearer " + token, "Content-Type": MEDIA_TYPE}
            assert client.post("/v1/events", content=body(), headers=headers).status_code == 202
            assert client.post("/v1/events", content=body(), headers=headers | {"Authorization": "Bearer " + TOKEN}).status_code == 403
    finally:
        index.close()
