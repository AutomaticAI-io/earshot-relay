"""Enrolled-device wake registration and bounded best-effort hint delivery."""
from __future__ import annotations

import http.client
import ipaddress
import json
import os
import queue
import re
import select
import socket
import ssl
import threading
import time
import weakref
from collections import deque
from contextlib import closing
from urllib.parse import urlsplit

from .control import ControlError
from .device_beacons import IDENTITY_FIELDS, validate as validate_identity
from .keys import CHANNEL_RE
from .pairing import Pairing, canonical, fingerprint, verify

VERSION = "device-wake.v1"
PATH = "/v1/device-wake"
MAX_QUEUE = 256


def proof_bytes(data):
    return canonical({k: v for k, v in data.items() if k != "signature"} | {"method": "POST", "action": "wake-registration"})


def endpoint_parts(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 2048 or any(ord(c) < 33 or ord(c) > 126 for c in value):
        raise ControlError("invalid wake endpoint")
    try:
        p = urlsplit(value)
        port = p.port or 443
        host = p.hostname
        if (p.scheme != "https" or not host or p.username is not None or p.password is not None
                or p.fragment or not 1 <= port <= 65535 or "\\" in value or "%" in host
                or not re.fullmatch(r"[a-zA-Z0-9.:-]+", host)):
            raise ValueError()
        # Require a well-formed authority; no ambiguous empty port or stray brackets.
        if p.netloc.endswith(":") or p.hostname is None:
            raise ValueError()
        return p, host, port
    except ValueError:
        raise ControlError("invalid wake endpoint") from None


def validate(data):
    fields = IDENTITY_FIELDS | {"signature", "sequence", "endpoint"}
    if not isinstance(data, dict) or not fields <= data.keys() or data.keys() - fields - {"channels"}:
        raise ControlError("invalid wake request")
    identity = {k: data[k] for k in IDENTITY_FIELDS | {"signature"}}
    identity["version"] = "device-beacon.v1"
    validate_identity(identity, disconnect=True)
    if data["version"] != VERSION or type(data["sequence"]) is not int or not 1 <= data["sequence"] <= 2**63 - 1:
        raise ControlError("invalid wake request")
    if data["endpoint"] is not None:
        endpoint_parts(data["endpoint"])
    if "channels" in data:
        channels = data["channels"]
        if (not isinstance(channels, list) or len(channels) > 128
                or any(not isinstance(c, str) or not CHANNEL_RE.fullmatch(c) or c == "replies" for c in channels)
                or len(channels) != len(set(channels)) or data["endpoint"] is None):
            raise ControlError("invalid wake request")


class WakeRegistry(Pairing):
    SCHEMA = """CREATE TABLE IF NOT EXISTS device_wake (
        enrollment TEXT PRIMARY KEY, sequence INTEGER NOT NULL, endpoint TEXT, channels TEXT);
    """

    def __init__(self, control, *, initialize=False):
        super().__init__(control, initialize=False)
        if initialize:
            with closing(control.connect()) as db:
                db.executescript("BEGIN IMMEDIATE;" + self.SCHEMA + "COMMIT;")

    def register(self, data):
        validate(data)
        self.require_device(data["device"], data["enrollment"])
        with self.transaction() as db:
            row = self._device_row(db, data["device"], data["enrollment"])
            transcript = json.loads(row["transcript"])
            if (transcript["endpoint"] != self.endpoint or transcript["workspace"] != self.control.contract["workspace"]
                    or data["workspace"] != transcript["workspace"] or data["fingerprint"] != fingerprint(transcript)
                    or data["route"] != self.endpoint + PATH
                    or db.execute("SELECT 1 FROM device_beacon_disconnected WHERE enrollment=?", (data["enrollment"],)).fetchone()):
                raise ControlError("wake binding unavailable")
            verify(transcript["signing_key"], data["signature"], proof_bytes(data))
            if "channels" in data and not set(data["channels"]) <= {c["name"] for c in transcript["channels"]}:
                raise ControlError("wake channel unavailable")
            old = db.execute("SELECT sequence FROM device_wake WHERE enrollment=?", (data["enrollment"],)).fetchone()
            if old and data["sequence"] <= old[0]:
                raise ControlError("stale wake registration")
            channels = json.dumps(data["channels"], separators=(",", ":")) if "channels" in data else None
            db.execute("INSERT INTO device_wake VALUES(?,?,?,?) ON CONFLICT(enrollment) DO UPDATE SET "
                       "sequence=excluded.sequence,endpoint=excluded.endpoint,channels=excluded.channels",
                       (data["enrollment"], data["sequence"], data["endpoint"], channels))
        return {"version": VERSION, "sequence": data["sequence"], "registered": data["endpoint"] is not None}

    def followers(self, channels):
        with closing(self.control.connect()) as db:
            self.control._live_contract(db)
            rows = db.execute("SELECT w.enrollment,w.sequence,w.endpoint,w.channels FROM device_wake w "
                              "JOIN pairing_devices d ON d.enrollment=w.enrollment AND d.revoked=0 "
                              "WHERE w.endpoint IS NOT NULL AND d.device NOT IN (SELECT device FROM pairing_revoked) "
                              "AND w.enrollment NOT IN (SELECT enrollment FROM device_beacon_disconnected)").fetchall()
            return [(r[0], r[1]) for r in rows if r[3] is None or set(json.loads(r[3])) & channels]

    def current(self, enrollment, sequence, channels):
        with closing(self.control.connect()) as db:
            self.control._live_contract(db)
            row = db.execute("SELECT w.endpoint,w.channels FROM device_wake w JOIN pairing_devices d "
                             "ON d.enrollment=w.enrollment AND d.revoked=0 WHERE w.enrollment=? AND w.sequence=? "
                             "AND w.endpoint IS NOT NULL AND d.device NOT IN (SELECT device FROM pairing_revoked) "
                             "AND w.enrollment NOT IN (SELECT enrollment FROM device_beacon_disconnected)",
                             (enrollment, sequence)).fetchone()
            if row and (row[1] is None or set(json.loads(row[1])) & channels):
                return row[0]
        return None


class BoundedResolver:
    """At most one blocked DNS worker; callers wait at most three seconds."""
    def __init__(self):
        self.jobs = queue.Queue(maxsize=1)
        self.lock = threading.Lock()
        self.worker = None

    def resolve(self, host, port):
        result = queue.Queue(maxsize=1)
        with self.lock:
            if self.worker is None:
                self.worker = threading.Thread(target=self._work, name="earshot-wake-dns", daemon=True)
                self.worker.start()
            try:
                self.jobs.put_nowait((host, port, result))
            except queue.Full:
                return []
        try:
            return result.get(timeout=3)
        except queue.Empty:
            return []

    def _work(self):
        while True:
            host, port, result = self.jobs.get()
            try:
                answer = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            except Exception:
                answer = []
            result.put_nowait(answer)


_RESOLVER = BoundedResolver()


def send_https(endpoint, counter, valid=lambda: True):
    """Resolve once, reject unsafe answers, pin the selected address, and verify TLS hostname."""
    parts, host, port = endpoint_parts(endpoint)
    answers = _RESOLVER.resolve(host, port)
    if not answers:
        return
    for _, _, _, _, address in answers:
        ip = ipaddress.ip_address(address[0])
        if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
            return
    family, socktype, proto, _, address = answers[0]

    class PinnedHTTPS(http.client.HTTPSConnection):
        def connect(self):
            sock = socket.socket(family, socktype, proto)
            try:
                sock.settimeout(3)
                sock.connect(address)
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                context.load_default_certs()
                self.sock = context.wrap_socket(sock, server_hostname=host)
                if not valid():
                    raise OSError("wake registration changed")
            except BaseException:
                sock.close()
                raise

    conn = PinnedHTTPS(host, port, timeout=3)
    try:
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        conn.request("POST", path, body=canonical({"v": 1, "w": counter}), headers={"Content-Type": "application/json"})
        response = conn.getresponse()
        response.close()
    finally:
        conn.close()


class WakeDispatcher:
    """A process-wide event-driven starter; request threads never start or lock workers."""
    def __init__(self):
        self.pending = deque(maxlen=MAX_QUEUE)
        self.read_fd, self.write_fd = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
        self.worker = threading.Thread(target=self._run, name="earshot-wake-dispatch", daemon=True)
        try:
            self.worker.start()
        except BaseException:
            os.close(self.read_fd)
            os.close(self.write_fd)
            raise

    def notify(self, sender):
        self.pending.append(weakref.ref(sender))
        try:
            os.write(self.write_fd, b"w")
        except BlockingIOError:
            # An unread byte already makes the dispatcher runnable.
            pass

    def _run(self):
        poller = select.poll()
        poller.register(self.read_fd, select.POLLIN)
        while True:
            poller.poll()
            try:
                os.read(self.read_fd, 4096)
            except BlockingIOError:
                pass
            # Bound each drain: an endless producer must not starve worker starts.
            for _ in range(MAX_QUEUE):
                try:
                    ref = self.pending.popleft()
                except IndexError:
                    break
                sender = ref()
                if sender is not None:
                    try:
                        sender._start_worker()
                    except Exception:
                        pass
            if self.pending:
                try:
                    os.write(self.write_fd, b"w")
                except BlockingIOError:
                    pass


_DISPATCHER = None
_DISPATCHER_LOCK = threading.Lock()
_BOOTSTRAP = None
_BOOTSTRAP_LOCK = threading.Lock()


class WakeBootstrap:
    """One dedicated, bounded event-driven recovery worker per process."""
    def __init__(self):
        self.pending = deque(maxlen=MAX_QUEUE)
        self.read_fd, self.write_fd = os.pipe()
        try:
            os.set_blocking(self.read_fd, False)
            os.set_blocking(self.write_fd, False)
        except BaseException:
            os.close(self.read_fd)
            os.close(self.write_fd)
            raise
        self.worker = threading.Thread(target=self._run, name="earshot-wake-bootstrap", daemon=True)
        try:
            self.worker.start()
        except BaseException:
            os.close(self.read_fd)
            os.close(self.write_fd)
            raise

    def notify(self, sender):
        self.pending.append(weakref.ref(sender))
        try:
            os.write(self.write_fd, b"w")
        except BlockingIOError:
            pass

    def _run(self):
        poller = select.poll()
        poller.register(self.read_fd, select.POLLIN)
        while True:
            poller.poll()
            try:
                os.read(self.read_fd, 4096)
            except BlockingIOError:
                pass
            for _ in range(MAX_QUEUE):
                try:
                    ref = self.pending.popleft()
                except IndexError:
                    break
                sender = ref()
                if sender is not None:
                    try:
                        _recover_dispatcher(sender)
                    except Exception:
                        pass
            if self.pending:
                try:
                    os.write(self.write_fd, b"w")
                except BlockingIOError:
                    pass


def _ensure_bootstrap():
    # Relay construction is outside the asynchronous write path. Failed setup
    # disables hints, not relay boot; a later Relay construction can retry.
    global _BOOTSTRAP
    with _BOOTSTRAP_LOCK:
        if _BOOTSTRAP is None or not _BOOTSTRAP.worker.is_alive():
            old = _BOOTSTRAP
            _BOOTSTRAP = None
            if old is not None:
                for fd in (old.read_fd, old.write_fd):
                    try:
                        os.close(fd)
                    except OSError:
                        pass
            try:
                _BOOTSTRAP = WakeBootstrap()
            except Exception:
                pass


def _after_fork():
    global _DISPATCHER, _DISPATCHER_LOCK, _BOOTSTRAP, _BOOTSTRAP_LOCK, _RESOLVER
    for old in (_DISPATCHER, _BOOTSTRAP):
        if old is not None:
            for fd in (old.read_fd, old.write_fd):
                try:
                    os.close(fd)
                except OSError:
                    pass
    _DISPATCHER = None
    _DISPATCHER_LOCK = threading.Lock()
    _BOOTSTRAP = None
    _BOOTSTRAP_LOCK = threading.Lock()
    _RESOLVER = BoundedResolver()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_after_fork)


def _recover_dispatcher(sender):
    global _DISPATCHER
    with _DISPATCHER_LOCK:
        if _DISPATCHER is None or not _DISPATCHER.worker.is_alive():
            old = _DISPATCHER
            _DISPATCHER = None
            if old is not None:
                for fd in (old.read_fd, old.write_fd):
                    try:
                        os.close(fd)
                    except OSError:
                        pass
            try:
                _DISPATCHER = WakeDispatcher()
            except (OSError, RuntimeError):
                return
        _DISPATCHER.notify(sender)


class WakeSender:
    """Bounded best-effort signals; worker lifecycle is entirely off the write path."""
    def __init__(self, registry, transport=None):
        self.registry = registry
        self.transport = transport
        self.queue = deque(maxlen=MAX_QUEUE)
        self.lock = threading.Lock()
        self.worker = None
        self.counter = 0
        _ensure_bootstrap()

    def schedule(self, channel):
        # Only bounded deque appends and a nonblocking pipe write occur on the
        # caller. Recovery and all wake thread starts run on dedicated threads.
        self.queue.append(channel)
        dispatcher = _DISPATCHER
        try:
            if dispatcher is not None and dispatcher.worker.is_alive():
                dispatcher.notify(self)
            elif _BOOTSTRAP is not None and _BOOTSTRAP.worker.is_alive():
                _BOOTSTRAP.notify(self)
        except OSError:
            # Concurrent recovery may close an old pipe; later writes retry.
            pass

    def _start_worker(self):
        with self.lock:
            if self.worker is None or not self.worker.is_alive():
                worker = threading.Thread(target=self._run, name="earshot-wake", daemon=True)
                try:
                    worker.start()
                except Exception:
                    # A later submission signals the dispatcher again, even if saturated.
                    self.worker = None
                    return
                self.worker = worker

    def _run(self):
        while True:
            with self.lock:
                try:
                    first = self.queue.popleft()
                except IndexError:
                    self.worker = None
                    return
            time.sleep(0.5)
            channels = {first}
            while True:
                try:
                    channels.add(self.queue.popleft())
                except IndexError:
                    break
            try:
                followers = self.registry.followers(channels)
                for enrollment, sequence in followers:
                    endpoint = self.registry.current(enrollment, sequence, channels)
                    if endpoint is None:
                        continue
                    self.counter += 1
                    try:
                        if self.transport is None:
                            send_https(endpoint, self.counter,
                                       lambda: self.registry.current(enrollment, sequence, channels) == endpoint)
                        else:
                            self.transport(endpoint, self.counter)
                    except Exception:
                        pass
            except Exception:
                pass
