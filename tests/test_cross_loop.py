"""Cross-loop relay operations: tests drive relay coroutines with asyncio.run on the main
thread while a TestClient portal thread runs the app's own loop and flush loop, and both
contend for the same tag/idempotency KeyedLocks keys (EARS-87).

asyncio.Lock must not be shared across loops: a release from the holding loop wakes the
waiting loop's future with plain call_soon, which in default mode appends the wakeup to
the other loop's ready queue without writing its self-pipe, so a select()-blocked loop
never resumes and the test hangs forever (observed as the indefinite hang in
test_scoped_service.py::test_real_base_crash_gap_compat_retry_is_refused). These tests
hold the lock from a "portal" thread while the main thread waits on it, so a regression
fails fast instead of hanging the suite.
"""
from __future__ import annotations

import asyncio
import threading

from earshot_relay.service import KeyedLocks


def _loop_thread(target):
    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    return thread


def test_keyed_locks_release_wakes_a_waiter_on_another_loop():
    locks = KeyedLocks()
    holding = threading.Event()
    portal_done = threading.Event()

    async def holder():
        async with locks.hold("k"):
            holding.set()
            # Main must be waiting on the key when this thread releases it.
            await asyncio.sleep(0.2)

    def portal():
        try:
            asyncio.run(holder())
        finally:
            portal_done.set()

    _loop_thread(portal)
    assert holding.wait(2), "portal never held the key"

    main_done = threading.Event()

    def main_waiter():
        async def waiter():
            async with locks.hold("k"):
                pass

        try:
            asyncio.run(waiter())
        finally:
            main_done.set()

    waiter_thread = _loop_thread(main_waiter)
    waiter_thread.join(5)
    assert portal_done.wait(2), "portal never released the key"
    assert main_done.is_set(), ("cross-loop release never woke the waiter: the release from the portal loop did not "
                                "wake the main loop (EARS-87 hang)")


def test_keyed_locks_mutual_exclusion_across_loops():
    locks = KeyedLocks()
    overlap = []
    held = [0]
    stop = threading.Event()

    async def hammer():
        while not stop.is_set():
            async with locks.hold("k"):
                if held[0]:
                    overlap.append("two loops inside hold at once")
                held[0] += 1
                await asyncio.sleep(0.001)
                held[0] -= 1

    threads = [_loop_thread(lambda: asyncio.run(hammer())) for _ in range(3)]
    for _ in range(200):
        asyncio.run(hammer_once(locks, held, overlap))
    stop.set()
    for thread in threads:
        thread.join(5)
    assert not overlap


async def hammer_once(locks, held, overlap):
    async with locks.hold("k"):
        if held[0]:
            overlap.append("two loops inside hold at once")
        held[0] += 1
        await asyncio.sleep(0.001)
        held[0] -= 1
