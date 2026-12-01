# EARS-87 relay test hang — candidate verification

## Status: source candidate for independent review, not landed

Fixes the indefinite hang in
`tests/test_scoped_service.py::test_real_base_crash_gap_compat_retry_is_refused`.
Branch `ears-87-relay-test-hang` in worktree
`/home/delorenj/code/earshot-relay/.worktrees/ears-87-relay-test-hang`, based on
origin/main `0558603c8311208f767869260658159c09a497b4`. Not landed on main, not
released, not deployed. No board/state/labels were touched.

## Root cause (confirmed with real reproduction)

`KeyedLocks` (`src/earshot_relay/service.py`) cached one `asyncio.Lock` per key
and shared it between two event loops running in different threads:

- the TestClient portal thread runs the app's lifespan flush loop
  (`api._flush_loop` → `relay.flush_due()` → `_flush_one` →
  `_tag_locks.hold(key)`), and
- the test's main thread drives relay coroutines directly with
  `asyncio.run(...)` (line 718: `run(relay.flush_due())`), which enters the same
  `hold(key)` while the portal may hold or wake it.

CPython 3.12.10 mechanics, verified against the installed interpreter:

1. The main thread's contended `acquire` binds the lock to the **main** loop
   (`Lock._get_loop()` caches the first waiting loop) and suspends the main
   task on a main-loop future.
2. The portal thread's `release()` → `_wake_up_first()` →
   `fut.set_result(True)` schedules the main task's wakeup with plain
   `loop.call_soon`. `BaseEventLoop._check_thread` only runs when the loop is
   in **debug mode** (verified in `asyncio/base_events.py`); in default mode
   `call_soon` from the wrong thread appends the wakeup handle to the main
   loop's `_ready` queue **without writing the self-pipe**.
3. The main loop is blocked in `select()` with no scheduled work, so it never
   wakes: `asyncio.run(flush_due())` hangs forever. This is the observed hang.
4. The portal thread then contends for the same lock again; its `acquire` slow
   path hits `_get_loop()` and dies with
   `RuntimeError('<asyncio.locks.Lock ...> is bound to a different event loop')`.

Reproduction evidence (durable logs under
`/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears-87/logs/`):

- `repro-trace.log` — standalone reproducer on the pre-fix `KeyedLocks`:
  portal died with the "bound to a different event loop" traceback at
  `locks.py:105 acquire → mixins.py:20 _get_loop`, and the main thread hung
  forever (`timeout` exit 124). A cross-thread `Future.set_result` probe
  confirmed `call_soon` does not raise in default mode (see mechanism above).
- `regression-prefixed.log` — the new regression tests
  `tests/test_cross_loop.py` run against the pre-fix code: **2 failed in
  5.09s**, one with the hang signature (waiter never woken, detected by a
  bounded `join(5)`) and one with the cross-loop RuntimeError. Both fail
  deterministically, no flaky timing window.

## Fix (one level up: cross-loop relay operations as a class)

`KeyedLocks` is now a cross-thread FIFO lock instead of a shared
`asyncio.Lock`:

- Per key, a `deque` of futures is kept under a `threading.Lock` guard; each
  waiter's future is bound to **its own** running loop. `queue[0]` is the
  current holder; all bookkeeping (append, grant, remove, drop) happens under
  the guard, so no interleaving can create two locks for one key.
- Release wakes the next waiter with
  `head.get_loop().call_soon_threadsafe(_wake_waiter, head)`, which is legal
  from any thread and always wakes that loop's selector — the lost-wakeup hang
  cannot recur.
- Cancelled waiters are skipped or remove themselves; a waiter woken as holder
  but cancelled before resuming passes the key onward; a waiter whose loop
  closed is dropped. Entries are still dropped when nobody holds or waits,
  preserving the original memory semantics.

This fixes the whole class of operations — any test that drives relay
coroutines directly with `asyncio.run` while a TestClient portal loop runs —
without changing the relay's in-loop behavior, and it is equally safe in
production where all users share one loop. `BeaconSignal` was already
loop-aware (rebinds per loop, wakes with `call_soon_threadsafe`); `KeyedLocks`
was the remaining shared state. No new framework introduced.

## Regression tests (committed)

`tests/test_cross_loop.py`:

- `test_keyed_locks_release_wakes_a_waiter_on_another_loop` — portal thread
  holds a key, main-thread `asyncio.run` waits on it, portal releases; asserts
  the waiter completes within a bounded join. Fails deterministically on the
  pre-fix code (hang signature) instead of hanging the suite.
- `test_keyed_locks_mutual_exclusion_across_loops` — three portal threads plus
  200 main-thread `asyncio.run` holds on one key; asserts no overlap. Fails
  deterministically on the pre-fix code (cross-loop RuntimeError).

## Fail-fast on recurrence (AC3)

`pyproject.toml` now configures pytest-timeout and faulthandler:

```toml
timeout = 300
timeout_method = "thread"
faulthandler_timeout = 120
```

The thread method runs a timer thread per test that dumps every thread's stack
and `os._exit(1)`s on expiry — it fires even when the test thread is
select()-blocked with no wakeup scheduled (the original hang signature), so a
recurrence fails the suite instead of hanging CI. `faulthandler_timeout = 120`
dumps stacks earlier for diagnosis. `pytest-timeout>=2` added to the dev
dependency group; `uv.lock` updated (`uv lock`, verified with
`uv sync --locked`).

Proof against the real pre-fix implementation (HEAD copy loaded as
`earshot_relay._ears87_buggy`): a test performing the original deadlock
(portal releases after 0.3s; main waits forever on the lost wakeup) run with
`--timeout=5` exited **1 in ~5s** with the main-thread stack dumped at
`selectors.py select` — see `failfast-simulation.log`. Without the config the
same run hangs indefinitely (exit 124 via outer timeout).

## Acceptance-criteria evidence

### AC1 — cause confirmed, fix applied

As above; fix is in `src/earshot_relay/service.py` (the wrong code), not a test
workaround.

### AC2 — 20 consecutive targeted runs + 3 full suite runs, no hang

All runs fixture-only with `XDG_CACHE_HOME`/`TMPDIR` under the private scratch
(`/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears-87`), each with
an outer `timeout` bound so nothing can hang silently:

- 20 consecutive runs of
  `tests/test_scoped_service.py::test_real_base_crash_gap_compat_retry_is_refused`
  (both parametrizations each run): **20/20 passed** (`targeted-run-1..20.log`,
  summary `targeted-20.log`). Baseline before the fix: 10/10 passed
  (`repro-baseline.log`) — the natural race window is tiny, which is why the
  deterministic reproducer and regression tests above carry the proof.
- 3 consecutive full suite runs (`uv run pytest -q` through `heavy`):
  RUN1/2/3 results recorded below in "Full suite results".

### AC3 — fail-fast config

As above, demonstrated against the real pre-fix implementation.

## Repo checks

- `uv run pytest -q` — see "Full suite results".
- `uv run python scripts/gen_openapi.py --check` — **exit 0**
  (`gen-openapi-check.log`).
- CI additionally runs docker-smoke and opt-in provider tests (`EARSHOT_COMPAT_PROVIDERS=1`,
  SeaweedFS/Garage containers); these build/run containers and were not run
  locally — no Docker/provider proof is claimed here. They run in CI on the
  branch push.

## Full suite results

`uv run pytest -q` (through `heavy`), 3 consecutive runs, each exit 0, no hang:

- RUN 1: **1702 passed, 7 skipped in 272.32s** (`full-run-1.log`)
- RUN 2: **1702 passed, 7 skipped in 215.48s** (`full-run-2.log`)
- RUN 3: **1702 passed, 7 skipped in 208.46s** (`full-run-3.log`)

1702 vs 1700 on main: the two new regression tests in `tests/test_cross_loop.py`.
The 7 skips are the previously documented opt-in cases (verified in
`full-run-3.log`): six Docker SeaweedFS/Garage provider compatibility cases
(`EARSHOT_COMPAT_PROVIDERS=1`) and one private-network-namespace hook case.
They remain deliberately unexecuted, not passed.

## Owned files

- `src/earshot_relay/service.py` — KeyedLocks cross-thread fix.
- `tests/test_cross_loop.py` — new regression tests (committed).
- `pyproject.toml` — pytest-timeout dev dep + timeout/faulthandler config.
- `uv.lock` — locked pytest-timeout.
- `docs/verification/ears-87.md` — this evidence doc.

## Remaining concerns

- The natural reproduction is rare (10/10 clean baseline runs); the proof
  relies on the deterministic unit reproducer and the regression tests, which
  fail 2/2 deterministically on the pre-fix code.
- `timeout = 300` is per-test; the full suite's slowest fixture paths
  (moto-backed and subprocess replays) finish well under that.
- pytest-timeout 2.4.0 with `timeout_method = "thread"` kills the process on a
  real deadlock, so a recurrence reports as a hard failure with full stacks,
  not a flaky skip.
