"""Real KeyedLocks handoffs across relay test loops (EARS-87).

Waiters must be suspended inside hold(), not merely started. The lost-wakeup
regression also waits for an indefinite selector wait before releasing the key.
Every fixture worker reports errors to the test thread and is drained and joined,
including on assertion failure and against the broken historical implementation.
"""
from __future__ import annotations

import asyncio
from concurrent.futures import CancelledError
from contextlib import contextmanager
import threading

import pytest

from earshot_relay.service import KeyedLocks

BOUND = 4


class _LoopThread:
    """A bounded fixture loop; task and callback failures cannot become warnings."""

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        self.ready = threading.Event()
        self.errors = []
        self.loop.set_exception_handler(self._callback_error)
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _callback_error(self, loop, context):
        self.errors.append(context.get("exception") or AssertionError(context["message"]))

    def _run(self):
        try:
            asyncio.set_event_loop(self.loop)
            self.loop.call_soon(self.ready.set)
            self.loop.run_forever()
        except BaseException as exc:
            self.errors.append(exc)
        finally:
            try:
                pending = asyncio.all_tasks(self.loop)
                for task in pending:
                    task.cancel()
                if pending:
                    self.loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                self.loop.run_until_complete(self.loop.shutdown_asyncgens())
            except BaseException as exc:
                self.errors.append(exc)
            finally:
                self.loop.close()

    def start(self):
        self.thread.start()
        assert self.ready.wait(BOUND), "fixture loop did not start"

    def submit(self, coro):
        async def checked():
            try:
                return await coro
            except asyncio.CancelledError:
                raise  # intentional cancellation and teardown are checked by the caller
            except BaseException as exc:
                self.errors.append(exc)
                raise

        return asyncio.run_coroutine_threadsafe(checked(), self.loop)

    def wait_for_selector(self):
        asleep = threading.Event()

        async def arm():
            selector = getattr(self.loop, "_selector")
            original = selector.select

            def select(timeout=None):
                if timeout is None:
                    selector.select = original
                    asleep.set()
                return original(timeout)

            selector.select = select

        self.submit(arm()).result(BOUND)
        assert asleep.wait(BOUND), "queued waiter never entered indefinite selector wait"

    def close(self):
        # This thread-safe nudge also rescues the pre-fix lost-wakeup fixture.
        if not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(BOUND)
        assert not self.thread.is_alive(), "fixture loop thread failed to terminate"
        if self.errors:
            raise BaseExceptionGroup("fixture worker failures", self.errors)


@contextmanager
def _loop_threads(count):
    workers = []
    errors = []
    try:
        for _ in range(count):
            worker = _LoopThread()
            workers.append(worker)
            worker.start()
        yield workers
    except BaseException as exc:
        errors.append(exc)
    finally:
        # Close every worker even if an earlier worker or the test body failed.
        for worker in workers:
            try:
                worker.close()
            except BaseException as exc:
                errors.append(exc)
    if errors:
        raise BaseExceptionGroup("cross-loop fixture failures", errors)


async def _enter(locks, key="k"):
    cm = locks.hold(key)
    await cm.__aenter__()
    return cm


async def _leave(cm):
    await cm.__aexit__(None, None, None)


def _start_waiter(worker, locks, action):
    tasks = []

    async def waiter():
        tasks.append(asyncio.current_task())
        # There is no await before hold: a pending Task._fut_waiter below is
        # the real lock wait, irrespective of KeyedLocks' internal representation.
        async with locks.hold("k"):
            return await action()

    future = worker.submit(waiter())

    async def check_queued():
        if future.done():
            future.result()  # re-raise a failed acquisition before checking readiness
        assert len(tasks) == 1 and not tasks[0].done(), "waiter did not queue at hold()"
        waiting = tasks[0]._fut_waiter
        assert waiting is not None and not waiting.done(), "waiter not suspended inside hold()"

    worker.submit(check_queued()).result(BOUND)
    return future, tasks[0]


def test_keyed_locks_release_wakes_a_waiter_on_another_loop():
    locks = KeyedLocks()
    acquired = threading.Event()
    with _loop_threads(2) as (holder, waiter):
        owner = holder.submit(_enter(locks)).result(BOUND)

        async def enter():
            acquired.set()
            return "acquired"

        future, _ = _start_waiter(waiter, locks, enter)
        waiter.wait_for_selector()
        holder.submit(_leave(owner)).result(BOUND)
        # No callback, timer or sync command may nudge the waiting loop between
        # release and this assertion: only KeyedLocks' real handoff can wake it.
        assert acquired.wait(BOUND), "cross-loop release lost the selector wakeup (EARS-87)"
        assert future.result(BOUND) == "acquired"
        assert locks._locks == {}


def test_keyed_locks_mutual_exclusion_across_loops():
    locks = KeyedLocks()
    state_guard = threading.Lock()
    active = 0
    counts = [0, 0, 0]
    rounds = 25
    with _loop_threads(4) as workers:
        for _ in range(rounds):
            owner = workers[0].submit(_enter(locks)).result(BOUND)
            order = []

            async def enter(index):
                nonlocal active
                with state_guard:
                    assert active == 0, "two loops inside hold() at once"
                    active += 1
                try:
                    order.append(index)
                    counts[index] += 1
                    await asyncio.sleep(0)
                    return index
                finally:
                    with state_guard:
                        active -= 1

            pending = []
            for index, worker in enumerate(workers[1:]):
                async def action(index=index):
                    return await enter(index)

                future, _ = _start_waiter(worker, locks, action)
                worker.wait_for_selector()
                pending.append(future)
            # Every worker has actually queued, in a known order, before release.
            workers[0].submit(_leave(owner)).result(BOUND)
            assert [future.result(BOUND) for future in pending] == [0, 1, 2]
            assert order == [0, 1, 2]  # FIFO, not merely a lack of observed overlap
            assert active == 0 and locks._locks == {}
    assert counts == [rounds] * 3  # zero work or a crashed worker is never success


@pytest.mark.parametrize("position", [0, 1, 2], ids=["first", "middle", "last"])
def test_cancel_queued_waiter_preserves_fifo_and_key_reuse(position):
    async def scenario():
        for _ in range(25):
            locks = KeyedLocks()
            owner = await _enter(locks)
            order = []

            async def waiter(index):
                async with locks.hold("k"):
                    order.append(index)

            tasks = [asyncio.create_task(waiter(index)) for index in range(3)]
            await asyncio.sleep(0)
            assert len(locks._locks["k"]) == 4
            tasks[position].cancel()
            with pytest.raises(asyncio.CancelledError):
                await tasks[position]
            await _leave(owner)
            await asyncio.gather(*(task for i, task in enumerate(tasks) if i != position))
            assert order == [i for i in range(3) if i != position]
            assert locks._locks == {}
            async with locks.hold("k"):
                pass
            assert locks._locks == {}

    asyncio.run(asyncio.wait_for(scenario(), BOUND), debug=True)


@pytest.mark.parametrize("phase", ["cancel-before-release", "wake-scheduled", "resolved-before-resume"])
def test_cancel_during_same_loop_handoff_passes_key_on(phase):
    async def scenario():
        for _ in range(25):
            locks = KeyedLocks()
            owner = await _enter(locks)
            entered = []

            async def waiter(name):
                async with locks.hold("k"):
                    entered.append(name)

            first = asyncio.create_task(waiter("cancelled"))
            second = asyncio.create_task(waiter("live"))
            await asyncio.sleep(0)
            assert len(locks._locks["k"]) == 3
            if phase == "cancel-before-release":
                first.cancel()  # future cancelled, task's cleanup has not run
                await _leave(owner)
            elif phase == "wake-scheduled":
                await _leave(owner)
                first.cancel()  # real _wake_waiter callback enqueued, not executed
            else:
                await _leave(owner)
                # Wake resolves the future, then cancel runs before task_wakeup.
                asyncio.get_running_loop().call_soon(first.cancel)
            with pytest.raises(asyncio.CancelledError):
                await first
            await second
            assert entered == ["live"] and locks._locks == {}

    asyncio.run(asyncio.wait_for(scenario(), BOUND), debug=True)


def test_cancel_holder_and_raising_waiter_release_key_without_blocking_other_keys():
    async def scenario():
        locks = KeyedLocks()
        holding = asyncio.Event()

        async def holder():
            async with locks.hold("k"):
                holding.set()
                await asyncio.Future()

        owner = asyncio.create_task(holder())
        await holding.wait()
        async with locks.hold("other"):
            pass
        entered = []

        async def waiter():
            async with locks.hold("k"):
                entered.append(True)
                raise ValueError("fixture critical-section failure")

        waiting = asyncio.create_task(waiter())
        await asyncio.sleep(0)
        assert len(locks._locks["k"]) == 2
        owner.cancel()
        with pytest.raises(asyncio.CancelledError):
            await owner
        with pytest.raises(ValueError, match="fixture critical-section failure"):
            await waiting
        assert entered == [True] and locks._locks == {}

    asyncio.run(asyncio.wait_for(scenario(), BOUND), debug=True)


@pytest.mark.parametrize("phase", ["queued", "granted-before-resume"])
def test_cross_loop_cancelled_waiter_passes_key_to_live_successor(phase):
    locks = KeyedLocks()
    entered = []
    blocked = threading.Event()
    resume = threading.Event()
    with _loop_threads(3) as (holder, cancelled, live):
        owner = holder.submit(_enter(locks)).result(BOUND)

        async def first_action():
            entered.append("cancelled")

        async def live_action():
            entered.append("live")
            return "live acquired"

        first, task = _start_waiter(cancelled, locks, first_action)
        second, _ = _start_waiter(live, locks, live_action)
        try:
            if phase == "queued":
                cancelled.loop.call_soon_threadsafe(task.cancel)
                with pytest.raises(CancelledError):
                    first.result(BOUND)
                holder.submit(_leave(owner)).result(BOUND)
            else:
                def block():
                    blocked.set()
                    assert resume.wait(BOUND), "handoff barrier expired"

                cancelled.loop.call_soon_threadsafe(block)
                assert blocked.wait(BOUND)
                holder.submit(_leave(owner)).result(BOUND)
                # The accepted wake callback precedes cancel; task_wakeup follows it.
                cancelled.loop.call_soon_threadsafe(task.cancel)
                resume.set()
                with pytest.raises(CancelledError):
                    first.result(BOUND)
            assert second.result(BOUND) == "live acquired"
            assert entered == ["live"] and locks._locks == {}
        finally:
            resume.set()  # never leave a fixture callback blocked on a failed assertion


def test_waiter_loop_closed_before_handoff_is_skipped():
    locks = KeyedLocks()
    dead = asyncio.new_event_loop()
    abandoned = []
    try:
        with _loop_threads(2) as (holder, live):
            owner = holder.submit(_enter(locks)).result(BOUND)

            async def waiter():
                async with locks.hold("k"):
                    raise AssertionError("closed fixture loop acquired the key")

            async def enqueue():
                abandoned.append(asyncio.create_task(waiter()))
                await asyncio.sleep(0)
                assert abandoned[0]._fut_waiter is not None
                assert not abandoned[0]._fut_waiter.done()

            dead.run_until_complete(enqueue())
            dead.close()  # closed BEFORE scheduling, not after an accepted handoff

            async def enter():
                return "live acquired"

            future, _ = _start_waiter(live, locks, enter)
            holder.submit(_leave(owner)).result(BOUND)
            assert future.result(BOUND) == "live acquired" and locks._locks == {}
    finally:
        if not dead.is_closed():
            dead.close()
        # Only this deliberately abandoned, closed-loop fixture cannot be drained.
        # Do not imply supported recovery after a loop discards an accepted callback.
        for task in abandoned:
            task.get_coro().close()
            task._log_destroy_pending = False
