"""Confirm new pairing schema initialization does not block unrelated ASGI traffic."""
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor, TimeoutError
import threading
import time

import pytest
from starlette.testclient import TestClient
from earshot_relay.api import create_app
from earshot_relay.pairing import VERSION
from tests.conftest import TOKEN
from tests.test_pairing import rig


@pytest.mark.parametrize('lock_mode', ['EXCLUSIVE', 'IMMEDIATE'])
def test_pairing_sqlite_schema_lock_does_not_block_healthz(rig, monkeypatch, lock_mode):
    # A guessed/nonexistent reference still reaches blocking constructor work.
    ref = 'A'*43
    actual_connect = rig.relay.control.connect
    entered = threading.Event()
    def bounded_connect():
        db = actual_connect()
        db.execute('PRAGMA busy_timeout=1200')
        entered.set()
        return db
    monkeypatch.setattr(rig.relay.control,'connect',bounded_connect)
    with TestClient(create_app(rig.relay,mcp=False),base_url=rig.settings.public_url) as http:
        with closing(rig.control.connect()) as lock:
            lock.execute('BEGIN '+lock_mode)
            with ThreadPoolExecutor(max_workers=2) as pool:
                challenge = pool.submit(http.post,'/v1/pairing/challenge',json={'version':VERSION,'session':ref})
                assert entered.wait(2)
                start = time.monotonic()
                health = pool.submit(http.get,'/healthz')
                try:
                    response = health.result(timeout=.2)
                    responsive = True
                except TimeoutError:
                    responsive = False
                    response = health.result(timeout=3)
                elapsed = time.monotonic()-start
                refused = challenge.result(timeout=3)
                lock.rollback()
    print(f'SCHEMA LOCK: challenge={refused.status_code}; health={response.status_code}; responsive_within_200ms={responsive}; health_elapsed={elapsed:.3f}s; SQLite_busy_timeout=1.2s (production5s)')
    assert response.status_code == 200 and refused.status_code == 403
    assert responsive, 'untrusted pairing request synchronously blocked the ASGI loop on SQLite schema initialization'
