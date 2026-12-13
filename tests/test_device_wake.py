"""Fixture-only wake API, registration and off-path sender checks."""
import asyncio
import json
import threading
import time
from contextlib import closing

import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519
from starlette.testclient import TestClient

from earshot_relay.api import create_app
from earshot_relay.device_wake import PATH, VERSION, WakeSender, endpoint_parts, proof_bytes, send_https
from earshot_relay.device_beacons import DISCONNECT_PATH, proof_bytes as beacon_proof
from earshot_relay.pairing import encode, fingerprint
from .conftest import TOKEN
from .test_pairing import rig, enrolled


def signed(data, key):
    data = {k: v for k, v in data.items() if k != "signature"}
    return {**data, "signature": encode(key.sign(proof_bytes(data)))}


@pytest.fixture
def device(rig):
    ref, sign, _, transcript = enrolled(rig)
    return sign, {"version": VERSION, "workspace": transcript["workspace"], "device": "speaker",
                  "enrollment": ref, "fingerprint": fingerprint(transcript), "route": rig.settings.public_url + PATH,
                  "sequence": 1, "endpoint": "https://push.example.test/private-token"}


def post(rig, body):
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as api:
        return api.post(PATH, json=body)


def test_registration_auth_replacement_removal_and_stale_replay(rig, device):
    key, data = device
    assert post(rig, signed(data, ed25519.Ed25519PrivateKey.generate())).status_code == 403
    assert post(rig, signed({**data, "device": "second"}, key)).status_code == 403
    response = post(rig, signed(data, key))
    assert response.status_code == 200 and response.json() == {"version": VERSION, "sequence": 1, "registered": True}
    assert "private-token" not in response.text
    assert post(rig, signed(data, key)).status_code == 403
    assert rig.relay.device_wake.followers({"other"}) == [(data["enrollment"], 1)]
    assert post(rig, signed({**data, "sequence": 2, "channels": []}, key)).status_code == 200
    assert rig.relay.device_wake.followers({"phone"}) == []
    assert post(rig, signed({**data, "sequence": 3, "channels": ["other"]}, key)).status_code == 403
    assert post(rig, signed({**data, "sequence": 3, "channels": ["phone"]}, key)).status_code == 200
    assert rig.relay.device_wake.followers({"other"}) == []
    assert len(rig.relay.device_wake.followers({"phone"})) == 1
    assert post(rig, signed({**data, "sequence": 4, "endpoint": None}, key)).status_code == 200
    assert rig.relay.device_wake.current(data["enrollment"], 3, {"phone"}) is None
    assert post(rig, signed({**data, "sequence": 3}, key)).status_code == 403
    with closing(rig.control.connect()) as db:
        assert tuple(db.execute("SELECT endpoint,channels FROM device_wake").fetchone()) == (None, None)


@pytest.mark.parametrize("method", ["revoke", "disconnect"])
def test_cleanup_blocks_queued_old_registration(rig, device, method):
    key, data = device
    assert post(rig, signed(data, key)).status_code == 200
    if method == "revoke":
        rig.pairing.revoke(TOKEN, "speaker")
    else:
        body = {k: data[k] for k in ("workspace", "device", "enrollment", "fingerprint")}
        body |= {"version": "device-beacon.v1", "route": rig.settings.public_url + DISCONNECT_PATH}
        body["signature"] = encode(key.sign(beacon_proof(body, disconnect=True)))
        with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as api:
            assert api.post(DISCONNECT_PATH, json=body).status_code == 200
    assert rig.relay.device_wake.current(data["enrollment"], 1, {"phone"}) is None
    assert post(rig, signed({**data, "sequence": 2}, key)).status_code == 403
    with closing(rig.control.connect()) as db:
        assert tuple(db.execute("SELECT endpoint,channels FROM device_wake").fetchone()) == (None, None)


def test_async_postcommit_filter_coalesce_and_failure(rig, device):
    key, data = device
    assert post(rig, signed({**data, "channels": ["phone"]}, key)).status_code == 200
    called = threading.Event()
    sent = []
    def fake(endpoint, counter):
        sent.append((endpoint, counter))
        called.set()
        raise OSError("secret should not be logged")
    rig.relay.wake_sender = WakeSender(rig.relay.device_wake, fake)
    async def sends():
        await rig.relay._put("other/a.say", b"private message", "text/plain")
        await rig.relay._put("phone/a.say", b"private message", "text/plain")
        await rig.relay._put("phone/b.say", b"private message", "text/plain")
    before = time.monotonic()
    asyncio.run(sends())
    assert time.monotonic() - before < 0.5
    assert called.wait(3)
    assert len(sent) == 1 and sent[0][1] == 1
    rig.writer.fail = True
    with pytest.raises(OSError):
        asyncio.run(rig.relay._put("phone/fail.say", b"x", "text/plain"))
    time.sleep(.65)
    assert len(sent) == 1


def test_sender_rechecks_replaced_registration(rig, device):
    key, data = device
    assert post(rig, signed(data, key)).status_code == 200
    selected, release = threading.Event(), threading.Event()
    registry = rig.relay.device_wake
    class PausedRegistry:
        def followers(self, channels):
            result = registry.followers(channels)
            selected.set()
            assert release.wait(3)
            return result
        def current(self, *args):
            return registry.current(*args)
    sent = []
    sender = WakeSender(PausedRegistry(), lambda *args: sent.append(args))
    sender.schedule("phone")
    assert selected.wait(3)
    try:
        assert post(rig, signed({**data, "sequence": 2, "endpoint": "https://push.example.test/new"}, key)).status_code == 200
    finally:
        release.set()
    worker = sender.worker
    assert worker is not None
    worker.join(4)
    assert not worker.is_alive()
    assert sent == []


def test_two_enrollments_cannot_mutate_each_other(rig, device):
    from .test_pairing import claim
    key, data = device
    ref, other_key, _, transcript = claim(rig.pairing, "second")
    rig.handoff.write_text(json.dumps({**rig.value, "device": "second"}))
    rig.pairing.approve(TOKEN, ref, fingerprint(transcript), rig.handoff)
    from earshot_relay.pairing import proof_bytes as pairing_proof
    rig.pairing.redeem(ref, fingerprint(transcript), encode(other_key.sign(pairing_proof("redeem", transcript))))
    second = {**data, "device": "second", "enrollment": ref, "fingerprint": fingerprint(transcript),
              "endpoint": "https://push.example.test/second"}
    assert post(rig, signed(data, key)).status_code == 200
    assert post(rig, signed(second, other_key)).status_code == 200
    assert post(rig, signed({**second, "sequence": 2, "endpoint": None}, key)).status_code == 403
    assert len(rig.relay.device_wake.followers({"phone"})) == 2


def test_real_put_returns_while_scheduler_lock_held(rig):
    sender = rig.relay.wake_sender
    finished = threading.Event()
    errors = []
    sender.lock.acquire()
    def write():
        try:
            asyncio.run(rig.relay._put("phone/locked.say", b"x", "text/plain"))
        except BaseException as exc:
            errors.append(exc)
        finally:
            finished.set()
    thread = threading.Thread(target=write)
    thread.start()
    try:
        assert rig.writer.entered.wait(3)
        assert finished.wait(2), "committed write waited for scheduler lock"
    finally:
        sender.lock.release()
        thread.join(5)
    assert not thread.is_alive() and not errors


def test_real_puts_return_while_worker_start_stalled(rig, monkeypatch):
    sender = rig.relay.wake_sender
    entered, release, delivered = threading.Event(), threading.Event(), threading.Event()
    started = threading.Thread.start
    failures = []
    def delayed(thread):
        if thread.name == "earshot-wake":
            entered.set()
            if not release.wait(5):
                failures.append("worker start barrier timed out")
                raise RuntimeError("fixture timeout")
        return started(thread)
    monkeypatch.setattr(threading.Thread, "start", delayed)
    monkeypatch.setattr(sender.registry, "followers", lambda channels: [("fixture", 1)])
    monkeypatch.setattr(sender.registry, "current", lambda *args: "fixture")
    sender.transport = lambda *args: delivered.set()
    finished = threading.Event()
    errors = []
    def write(key, done=None):
        try:
            asyncio.run(rig.relay._put(key, b"x", "text/plain"))
        except BaseException as exc:
            errors.append(exc)
        finally:
            if done:
                done.set()
    first = threading.Thread(target=write, args=("phone/first.say",))
    second = threading.Thread(target=write, args=("phone/second.say", finished))
    first.start()
    try:
        assert entered.wait(3)
        second.start()
        deadline = time.monotonic() + 3
        while len(rig.writer.writes) < 2 and time.monotonic() < deadline:
            time.sleep(.01)
        assert len(rig.writer.writes) == 2
        assert finished.wait(2), "committed second write waited for worker startup"
    finally:
        release.set()
        first.join(5)
        if second.ident is not None:
            second.join(5)
    assert not first.is_alive() and not second.is_alive() and not errors
    assert delivered.wait(4) and not failures


def test_full_queue_recovers_after_transient_worker_start_failure(rig, monkeypatch):
    from earshot_relay.device_wake import MAX_QUEUE
    sender = rig.relay.wake_sender
    attempted, delivered = threading.Event(), threading.Event()
    real_start = threading.Thread.start
    def fail(thread):
        if thread.name == "earshot-wake":
            attempted.set()
            raise RuntimeError("fixture start failure")
        return real_start(thread)
    monkeypatch.setattr(sender.registry, "followers", lambda channels: [("fixture", 1)])
    monkeypatch.setattr(sender.registry, "current", lambda *args: "fixture")
    sender.transport = lambda *args: delivered.set()
    def saturate():
        async def writes():
            for _ in range(MAX_QUEUE + 2):
                await rig.relay._put("phone/full.say", b"x", "text/plain")
        asyncio.run(writes())
    with monkeypatch.context() as patch:
        patch.setattr(threading.Thread, "start", fail)
        saturate()
        assert attempted.wait(3)
        queued = sender.queue.qsize() if hasattr(sender.queue, "qsize") else len(sender.queue)
        assert queued == MAX_QUEUE
    asyncio.run(rig.relay._put("phone/recovery.say", b"x", "text/plain"))
    assert delivered.wait(5), "saturated queue prevented worker recovery"


def test_scoped_commit_failure_never_schedules(rig, device, monkeypatch):
    import sqlite3
    from earshot_relay.control import Principal
    key, data = device
    assert post(rig, signed(data, key)).status_code == 200
    issued = rig.private / "scoped-token"
    rig.control.issue(TOKEN, "agent", ["phone"], receipts=True, alarm=False, expires_at=None, output=issued)
    principal = rig.control.authenticate(issued.read_text().strip())
    assert isinstance(principal, Principal)
    scheduled = []
    monkeypatch.setattr(rig.relay.wake_sender, "schedule", scheduled.append)
    original = rig.relay.control.connect
    class FailedCommit:
        def __init__(self, wrapped):
            self.wrapped = wrapped
        def __getattr__(self, name):
            return getattr(self.wrapped, name)
        def commit(self):
            raise sqlite3.OperationalError("fixture commit failed")
    monkeypatch.setattr(rig.relay.control, "connect", lambda: FailedCommit(original()))
    with pytest.raises(sqlite3.OperationalError):
        asyncio.run(rig.relay._put("phone/failure.say", b"x", "text/plain", principal=principal))
    assert rig.writer.writes and scheduled == []
    monkeypatch.setattr(rig.relay.control, "connect", original)
    asyncio.run(rig.relay._put("phone/success.say", b"x", "text/plain", principal=principal))
    assert scheduled == ["phone"]


def test_real_sender_constructs_exact_request_without_following_redirect(monkeypatch):
    import http.client
    import socket
    from earshot_relay import device_wake
    observed = []
    monkeypatch.setattr(device_wake._RESOLVER, "resolve", lambda *a: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))])
    def request(self, method, path, body=None, headers=None):
        observed.append((method, path, body, headers))
    class Redirect:
        status = 302
        def close(self):
            pass
    monkeypatch.setattr(http.client.HTTPSConnection, "request", request)
    monkeypatch.setattr(http.client.HTTPSConnection, "getresponse", lambda self: Redirect())
    monkeypatch.setattr(http.client.HTTPSConnection, "close", lambda self: None)
    send_https("https://push.example.test/secret?token=fixture", 7)
    assert observed == [("POST", "/secret?token=fixture", b'{"v":1,"w":7}', {"Content-Type": "application/json"})]


def test_invalid_endpoints_and_wire_payload(monkeypatch):
    for value in ("http://x.test/a", "https://user:pass@x.test/a", "https://x.test/a#fragment", "https://x.test\\@evil/a"):
        with pytest.raises(Exception):
            endpoint_parts(value)
    # No socket is opened for a private or mixed DNS answer.
    import socket
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('127.0.0.1', 443))])
    monkeypatch.setattr(socket, "socket", lambda *a, **k: pytest.fail("private socket opened"))
    send_https("https://push.example.test/secret", 7)
    from earshot_relay.pairing import canonical
    assert canonical({"v": 1, "w": 7}) == b'{"v":1,"w":7}'


def child_result(operation, timeout=8):
    import os
    import select
    import signal
    read_fd, write_fd = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(read_fd)
        try:
            os.write(write_fd, operation().encode())
        except BaseException as exc:
            os.write(write_fd, (type(exc).__name__ + ": " + str(exc)).encode())
        finally:
            os.close(write_fd)
            os._exit(0)
    os.close(write_fd)
    try:
        ready, _, _ = select.select([read_fd], [], [], timeout)
        if not ready:
            os.kill(pid, signal.SIGKILL)
            raise AssertionError("fixture child timed out")
        return os.read(read_fd, 4096).decode()
    finally:
        os.close(read_fd)
        os.waitpid(pid, 0)


def test_forked_relay_recovers_dispatcher(rig, device):
    from earshot_relay.service import Relay
    key, data = device
    assert post(rig, signed(data, key)).status_code == 200
    delivered = threading.Event()
    rig.relay.wake_sender.transport = lambda *args: delivered.set()
    asyncio.run(rig.relay._put("phone/parent.say", b"x", "text/plain"))
    assert delivered.wait(3)
    def child():
        relay = Relay(rig.settings, rig.store, rig.writer)
        sent = threading.Event()
        relay.wake_sender.transport = lambda *args: sent.set()
        asyncio.run(relay._put("phone/child.say", b"x", "text/plain"))
        return "delivered" if sent.wait(3) else "missing"
    assert child_result(child) == "delivered"


@pytest.mark.parametrize("fault", ["thread", "pipe"])
def test_optional_boot_and_later_recovery(rig, device, fault):
    key, data = device
    assert post(rig, signed(data, key)).status_code == 200
    def child():
        import os
        from earshot_relay.service import Relay
        real_start, real_pipe = threading.Thread.start, os.pipe2
        attempted = threading.Event()
        def fail_start(thread):
            if thread.name == "earshot-wake-dispatch":
                attempted.set()
                raise RuntimeError("injected dispatcher failure")
            return real_start(thread)
        def fail_pipe(*args):
            attempted.set()
            raise OSError("injected pipe failure")
        if fault == "thread":
            threading.Thread.start = fail_start
        else:
            os.pipe2 = fail_pipe
        relay = Relay(rig.settings, rig.store, rig.writer)
        sent = threading.Event()
        relay.wake_sender.transport = lambda *args: sent.set()
        asyncio.run(relay._put("phone/fault.say", b"x", "text/plain"))
        if not attempted.wait(3):
            return "fault not triggered"
        threading.Thread.start, os.pipe2 = real_start, real_pipe
        asyncio.run(relay._put("phone/retry.say", b"x", "text/plain"))
        return "delivered" if sent.wait(3) else "missing"
    assert child_result(child) == "delivered"


def test_bootstrap_creation_failure_does_not_break_relay_and_new_relay_retries(rig, device):
    key, data = device
    assert post(rig, signed(data, key)).status_code == 200
    def child():
        from earshot_relay.service import Relay
        original = threading.Thread.start
        attempted = threading.Event()
        def fail(thread):
            if thread.name == "earshot-wake-bootstrap":
                attempted.set()
                raise RuntimeError("injected bootstrap failure")
            return original(thread)
        threading.Thread.start = fail
        relay = Relay(rig.settings, rig.store, rig.writer)
        asyncio.run(relay._put("phone/fault.say", b"x", "text/plain"))
        if not attempted.is_set():
            return "fault not triggered"
        threading.Thread.start = original
        relay = Relay(rig.settings, rig.store, rig.writer)
        sent = threading.Event()
        relay.wake_sender.transport = lambda *args: sent.set()
        asyncio.run(relay._put("phone/retry.say", b"x", "text/plain"))
        return "delivered" if sent.wait(3) else "missing"
    assert child_result(child) == "delivered"


def test_dead_dispatcher_recovers_after_read_failure(rig, device):
    key, data = device
    assert post(rig, signed(data, key)).status_code == 200
    def child():
        import os
        from earshot_relay import device_wake
        from earshot_relay.service import Relay
        real_read = os.read
        failed = threading.Event()
        def fail_read(fd, count):
            if threading.current_thread().name == "earshot-wake-dispatch":
                failed.set()
                raise OSError("injected read failure")
            return real_read(fd, count)
        threading.excepthook = lambda args: None
        os.read = fail_read
        relay = Relay(rig.settings, rig.store, rig.writer)
        sent = threading.Event()
        relay.wake_sender.transport = lambda *args: sent.set()
        asyncio.run(relay._put("phone/first.say", b"x", "text/plain"))
        if not failed.wait(3):
            return "read fault not triggered"
        device_wake._DISPATCHER.worker.join(3)
        if device_wake._DISPATCHER.worker.is_alive():
            return "dispatcher did not stop"
        os.read = real_read
        asyncio.run(relay._put("phone/retry.say", b"x", "text/plain"))
        return "delivered" if sent.wait(3) else "missing"
    assert child_result(child) == "delivered"


def test_dispatcher_start_stall_never_delays_real_puts(rig, device):
    key, data = device
    assert post(rig, signed(data, key)).status_code == 200
    def child():
        from earshot_relay.service import Relay
        relay = Relay(rig.settings, rig.store, rig.writer)
        entered, release, sent = threading.Event(), threading.Event(), threading.Event()
        relay.wake_sender.transport = lambda *args: sent.set()
        original = threading.Thread.start
        def stall(thread):
            if thread.name == "earshot-wake-dispatch":
                entered.set()
                if not release.wait(4):
                    raise RuntimeError("fixture timeout")
            return original(thread)
        threading.Thread.start = stall
        async def run():
            try:
                await asyncio.wait_for(relay._put("phone/first.say", b"x", "text/plain"), 2)
                assert await asyncio.to_thread(entered.wait, 2)
                await asyncio.wait_for(relay._put("phone/second.say", b"x", "text/plain"), 2)
            finally:
                release.set()
            assert await asyncio.to_thread(sent.wait, 3)
        asyncio.run(run())
        return "ok"
    assert child_result(child) == "ok"


def test_cancelled_queued_send_text_never_writes_or_indexes(rig):
    import anyio
    import sqlite3
    started, release = threading.Event(), threading.Event()
    async def scenario():
        limiter = anyio.to_thread.current_default_thread_limiter()
        previous = limiter.total_tokens
        limiter.total_tokens = 1
        def hold():
            started.set()
            assert release.wait(8)
        holder = asyncio.create_task(anyio.to_thread.run_sync(hold))
        try:
            assert await asyncio.to_thread(started.wait, 3)
            task = asyncio.create_task(rig.relay.send_text(text="fixture", channel="phone"))
            await asyncio.sleep(.15)
            assert not rig.writer.writes
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            release.set()
            await holder
            await asyncio.sleep(.35)
            with sqlite3.connect(rig.settings.db_path) as db:
                count = db.execute("SELECT count(*) FROM messages").fetchone()[0]
            assert not rig.writer.writes and count == 0
        finally:
            release.set()
            await holder
            limiter.total_tokens = previous
    asyncio.run(scenario())


@pytest.mark.parametrize("occupied", [0, 39])
def test_stalled_dispatcher_does_not_consume_shared_put_capacity(rig, device, monkeypatch, occupied):
    import anyio
    from earshot_relay import device_wake
    key, data = device
    assert post(rig, signed(data, key)).status_code == 200
    monkeypatch.setattr(device_wake, "_DISPATCHER", None)
    entered, release, all_busy = threading.Event(), threading.Event(), threading.Event()
    original = threading.Thread.start
    count, lock = [], threading.Lock()
    def stalled(thread):
        if thread.name == "earshot-wake-dispatch":
            entered.set()
            if not release.wait(10):
                raise RuntimeError("fixture timeout")
        return original(thread)
    monkeypatch.setattr(threading.Thread, "start", stalled)
    def hold():
        with lock:
            count.append(1)
            if len(count) == occupied:
                all_busy.set()
        assert release.wait(10)
    async def scenario():
        limiter = anyio.to_thread.current_default_thread_limiter()
        previous = limiter.total_tokens
        assert previous == 40
        if not occupied:
            limiter.total_tokens = 1
        holders = [asyncio.create_task(anyio.to_thread.run_sync(hold)) for _ in range(occupied)]
        try:
            if occupied:
                assert await asyncio.to_thread(all_busy.wait, 5)
            await asyncio.wait_for(rig.relay._put("phone/first.say", b"x", "text/plain"), 2)
            assert await asyncio.to_thread(entered.wait, 3)
            await asyncio.wait_for(rig.relay._put("phone/second.say", b"x", "text/plain"), 2)
            assert len(rig.writer.writes) == 2
        finally:
            release.set()
            await asyncio.gather(*holders)
            limiter.total_tokens = previous
    asyncio.run(scenario())
