# EARS-87 independent SPEC + QUALITY review

## Verdict: CHANGES_REQUIRED

**SPEC / acceptance behavior: PASS, with evidence limits below. QUALITY: CHANGES_REQUIRED.**

The cross-loop lost-wakeup defect is real, and this candidate fixes the reproduced failure. I found no ordinary queued-cancellation, handoff-cancellation, FIFO, mutual-exclusion, same-loop, or graceful task-cancellation regression in the replacement lock. The submitted run counts match the actual logs, and an independent exact-candidate full suite also passes.

Two confirmed defects in the new regression tests must be repaired before calling this a durable regression fix: they accept crashed worker threads as success, and neither forces the contention that exercises the original bug. These are test-oracle defects demonstrated by executing the committed tests unchanged under controlled boundary failures / thread schedules, not stylistic objections or an assertion that the current lock fails ordinary cancellation.

## Scope and identity

- Candidate: `9ea510d53be6dad64904d71ead0b27d56df42057`.
- Base: `0558603c8311208f767869260658159c09a497b4`.
- Reviewed worktree: `/home/delorenj/code/earshot-relay/.worktrees/ears-87-relay-test-hang`.
- Shared main checkout: `/home/delorenj/code/earshot-relay`; read-only final inspection still shows base HEAD and no dirty paths.
- Frozen review root (called `$R` below): `/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears-87/independent-kq7jpui1`.
- Existing dependency interpreter (read-only, called `$P`): `/home/delorenj/code/earshot-relay/.worktrees/ears-87-relay-test-hang/.venv/bin/python`.
- Python 3.12.10; pytest 9.2.0; pytest-timeout 2.4.0; moto 5.2.5; starlette 1.10.0.
- Both complete committed trees were extracted with `git archive` into mode-0700 active-profile scratch and each tracked file compared to `git show REV:path`. `manifest.json` records SHA-256s. All frozen tracked bytes were unchanged after execution.
- Candidate `service.py` SHA-256: `f8919aa5180e4b3627761799205242702475730b8eace9080782ca0cde8ec80d`.
- Candidate `tests/test_cross_loop.py` SHA-256: `c9b150dcaf309810171b1664295f33c653e325b51e66de5a77273375dbb64096`.
- One-level-up scope (`belsky-doctrine`): **cross-loop relay operations**, not a replacement testing framework or unrelated relay redesign.

No repository source, tests, configuration, board, branch, commit, ref, release, service, or other worker's files were modified. Supporting probes and their output are private scratch files. No commit, push, merge, publication, or live-provider action was performed. A reusable fixture-review lesson was added only to this active profile's `earshot-scoped-relay-core` skill, as required by the reviewer's procedural-memory instructions.

## Confirmed findings (actionable)

### R1 — P2: worker exceptions are accepted as successful acquisition / mutual exclusion

**Locations:** `tests/test_cross_loop.py:47-62` and `:81-87`.

`main_done` is set in `finally`, including when `asyncio.run(waiter())` raises. The first test never asserts that the waiter entered the critical section successfully or that either thread returned without error. The hammer test likewise never collects exceptions from any of its three daemon threads, checks their successful iteration counts, or asserts the joins actually terminated. The default pytest configuration treats unhandled thread exceptions as warnings, not failures.

**Concrete reproduction:** `harness/test_regression_quality.py` invokes the exact committed tests. One case replaces only `_wake_waiter` at the wake-delivery boundary with a callback that sets a `RuntimeError` on the real waiting future. The real `hold()` and the committed test execute; the waiter crashes before entry, but the test returns successfully because `finally` set `main_done`. A second case injects the same wake error only in background hammer loops; all three background hammers crash while the main loop finishes 200 uncontended iterations, yet the committed mutual-exclusion test also passes.

**Observed result:** `regression-quality-3.txt`: **4 passed, 4 warnings in 1.45s**, pytest exit **0**. The warnings include one `review-injected waiter wakeup failure` and three `review-injected background hammer failure` tracebacks through the candidate's actual `hold()` at `service.py:191`. These passing checks confirm bad test outcomes; they are not product acceptance results. No candidate source was patched to produce them.

**Consequence:** the new guards can go green when cross-loop users fail instead of acquiring the key, precisely the class of cross-loop RuntimeError described in the root-cause evidence. A process timeout does not help a test that returns success promptly.

**Narrow correction:** use one fixture-thread wrapper that captures and re-raises every `BaseException` on the test thread; assert explicit successful acquisition / nonzero work from each required participant; stop in `finally`, join all spawned threads, and fail if any remains alive. A warning-as-error policy can supplement, but should not replace, explicit worker outcome and cleanup assertions. Re-run the injected-error cases and require nonzero pytest results.

### R2 — P2: both regression tests can pass the original broken lock without exercising cross-loop contention

**Locations:** `tests/test_cross_loop.py:33-36,43-59,81-85`; inaccurate determinism claims in `docs/verification/ears-87.md:49-53,84-90`.

The holder sleeps 0.2 seconds and assumes the waiter has queued. Nothing prevents the holder releasing before that thread reaches `hold()`. The hammer test starts threads but never proves any background loop queued or acquired before the main loop finishes and sets `stop`. If those threads are delayed, the background loops perform zero iterations.

**Concrete reproduction:** `test_both_committed_regressions_can_pass_base_without_contention` in `harness/test_regression_quality.py` imports the exact base `KeyedLocks` and invokes both committed test functions. Only fixture thread scheduling is controlled: delay the first waiter until its holder has finished, and postpone background hammer targets until the main loop sets the existing stop event. Neither test body, lock implementation, nor assertions is rewritten. **Both tests return success on the unfixed base.** This is one selected thread schedule, not a claim that a normally scheduled base run always passes.

**Control:** with ordinary scheduling the same committed tests against the frozen base give **2 failed, 2 warnings in 5.11s**, exit **1** (`committed-against-base.txt`), including the lost wakeup and `bound to a different event loop`. A separate deterministic selector-readiness probe shows the base fails to wake until explicitly nudged while the candidate wakes normally.

**Consequence:** the claimed deterministic red/green proof depends on wall-clock scheduling and can omit the entire failure boundary. This matters for a ticket whose original target already passed 10/10 unfixed runs.

**Narrow correction:** hold release behind explicit queued-waiter readiness and ensure each hammer participant has actually acquired / contended before allowing the main work to finish. Readiness must prove enqueue/suspension, not merely that a thread started. Retain an outer bound and thread outcome collection. Commit the now-exercised queued / granted-before-resume cancellation cases alongside the repaired tests so the new primitive's cleanup paths remain covered; absence of cancellation tests alone is not a separately confirmed runtime blocker.

## Nonblocking accuracy correction

**D1 — P3:** `docs/verification/ears-87.md:148-151` says Docker/provider gates run on the branch push. `.github/workflows/ci.yml:2-5` only triggers push CI for `main`, plus `pull_request`. `image.yml:5-9` runs on main/tag push or manual dispatch. Merely pushing this candidate branch does **not** run those jobs. Correct the sentence to main/PR applicability and do not imply candidate Docker/provider evidence exists. This review did not create a PR or invoke those jobs.

## Behavioral verification

### Root cause and fix

The original target's real call path crosses the TestClient portal flush loop and test-side `asyncio.run(relay.flush_due())` at `tests/test_scoped_service.py:718`, both entering the same tag locks. Base `KeyedLocks` uses a shared `asyncio.Lock`; on contention it binds to the waiter's loop, but release on the other thread resolves that loop's future without its selector wakeup.

The review's `test_deterministic_selector_sleep_handoff` waits for the actual waiter's indefinite selector wait before releasing the real lock. On the frozen base, acquisition remains false through the observation window and completes only after a manual `call_soon_threadsafe` nudge. On the frozen candidate, acquisition completes without the nudge. The reviewer rescues the base loop and joins every thread instead of leaking a hanging fixture. `locks-base-selector.txt` is **1 passed, 12 deselected in 0.50s**, exit 0, because it asserts the known wrong base outcome. This is reproduction evidence, not a base acceptance pass.

Candidate bookkeeping is serialized by `threading.Lock`; per-loop futures and `call_soon_threadsafe` fix this reproduced lost wakeup. Normal cancellation paths either remove a queued waiter, skip an already-cancelled future during release, or transfer ownership if cancellation arrives after the head was granted but before its task resumes.

### Adversarial real-lock cases

`harness/test_locks_review.py`, using actual candidate `KeyedLocks` and bounded fixture loops, produced **12 passed, 1 deselected in 0.41s**, exit **0** (`locks-candidate-config.txt`). The one deselected case is the base-only wrong-outcome check, executed separately above. Assertions cover:

- Same-loop queued first/middle/last cancellation, 50 iterations each; FIFO survivors and empty-key cleanup / reuse.
- Same-loop cancellation before release cleanup, after grant was scheduled but before wake callback, and after future resolution but before task resumption, 100 iterations each.
- Cancelling a holder and raising from the next holder releases the key; another key progresses independently.
- Six real event-loop threads: holder plus five known queued waiters; exact FIFO order and no simultaneous critical sections.
- Cross-loop queued cancellation and accepted-wakeup-before-resume cancellation; the next live waiter enters and the key disappears.
- Waiter loop closed **before** handoff: release catches the real closed-loop scheduling error, skips it and wakes the live successor.
- Deterministic selector-blocked cross-loop handoff succeeds.

Same-loop cancellation probes run with asyncio debug mode enabled. Reviewer loop threads collect their exceptions, assert bounded termination, and fail on loop exception-handler errors. The committed cross-loop tests themselves pass **2 in 1.13s**, exit 0 (`committed-cross-loop.txt`).

### Closed-loop boundary, not promoted into an ordinary-runtime blocker

An additional destructive fixture intentionally stops and closes a loop with an uncancelled waiter after `call_soon_threadsafe` accepted its wake but before the callback executes. `loop.close()` discards that callback; the dead future remains queue head and a fresh caller times out. `abrupt-loop-characterization-2.txt` confirms that observation (**1 passed in 0.23s**, exit 0, asserting the wrong outcome). This is **not** graceful `asyncio.run()` / TestClient shutdown, which cancels and drains pending tasks. Abruptly abandoning a holder or granted waiter has no established supported recovery contract here, so I do not claim this demonstrates a new ordinary cancellation regression. The evidence doc's unconditional closed-loop-drop wording should be read as closed **at scheduling time**, not guaranteed recovery after accepted handoff.

The first version of this reviewer-only characterization also asserted that closing the abandoned outer coroutine cleaned its nested async generator immediately. That cleanup assertion failed (`abrupt-loop-characterization.txt`, exit 1); the stale-head timeout itself was already observed correctly. The later fixture removes only that invalid reviewer cleanup assumption and retains the timeout / closed-head assertions. Both outputs remain available; neither is counted in product pass totals.

## Acceptance criteria and submitted evidence audit

| Criterion | Verdict | Evidence / qualification |
| --- | --- | --- |
| AC1: reproduce suspected cross-loop hang; fix wrong test/code | **PASS (behavior)** | Deterministic frozen-base selector lost-wakeup repro, base committed regressions fail, candidate real-lock handoff passes, named target both parametrizations passes. Natural full original-test hang was not rediscovered during this review; evidence correctly shows unfixed target can pass 10/10. Test-oracle repairs R1/R2 still required for quality. |
| AC2: 20 consecutive targeted + 3 full suites without hang | **PASS (submitted execution evidence)** | All 20 individual target logs exist and exactly match the 20-line summary: 2 passed each, 40 parametrized executions total, monotonically increasing log mtimes. All 3 full logs reach 100% with the results below and no errors, timeout, traceback or warning summary. Independent exact-frozen targeted + full rerun agrees. |
| AC3: pytest timeout / faulthandler fails fast on recurrence | **PASS** | Config loads timeout 300s, thread method, faulthandler 120s; locked dev plugin present and installed by CI's `uv sync --locked --extra discovery`. A real base lost-wakeup test with candidate config, shortened timeout 2s / faulthandler 1s, dumps selector stacks then exits 1, not outer timeout 124. |

### Actual submitted logs (not only the documentation)

Read and checked `/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears-87/logs/`:

- `targeted-run-1.log` through `targeted-run-20.log`: every file has `.. [100%]` then `2 passed`; exact summary lines equal `targeted-20.log`, 2.05–3.12 seconds per run.
- `full-run-1.log`: **1702 passed, 7 skipped in 272.32s**.
- `full-run-2.log`: **1702 passed, 7 skipped in 215.48s**.
- `full-run-3.log`: **1702 passed, 7 skipped in 208.46s**.
- Full-log SHA-256s, respectively: `02730ed4ce045084cbfe7dd82ac5d5929f6a4a95af9125f50cd047cf51192175`, `7aad68fa26c814c53e46125b8333ea0df861da14ddfceffc8d2663156fda73fd`, `bc6748b4edec813e4019c7f29bfdd4851df6c9925361821634d60a1c02796d9c`.
- `regression-prefixed.log`: actually 2 failed in 5.09s with both expected failure signatures; `repro-trace.log`: actual cross-loop-bound traceback; `failfast-simulation.log`: actual pytest-timeout selector stack output. These are consistent with the stated mechanism.

**Provenance limit:** original green logs are plain pytest stdout, not self-contained receipts: they omit exact command, commit hash, explicit process exit and boundary/environment audit. They corroborate the counts and no visible hang but alone cannot certify which bytes/environment were used or independently prove live-network isolation. I therefore froze the exact commit and ran the following independent checks. I did not silently upgrade the historical logs into cryptographically bound execution receipts or independently repeat all 23 historical runs.

### Independent exact-candidate gates

- Named target, both `compat-created` and `owner-created`: **2 passed in 3.23s**, exit **0** (`targeted-independent.txt`).
- Complete configured `tests` suite, once through `heavy`: **1702 passed, 7 skipped in 301.80s**, exit **0** (`full-independent.txt`). No test deselections or additional skips; all 1709 collected cases accounted for. This includes the two new committed tests, and is not additive to their separate counts.
- Generated OpenAPI `--check`: exit **0** (`openapi-independent-2.txt`). Initial reviewer invocation used HOME outside its declared run root and was refused by the unchanged guard before application import (`openapi-independent.txt`, exit 1); corrected by supplying the existing run's private HOME/TMPDIR, not weakening the guard.
- Seven skips in every full run: six opt-in SeaweedFS/Garage Docker cases (`tests/test_providers.py:167,185,196`, two each), plus the private-network-namespace real hook case (`tests/test_hermes_hook.py:192`). They are **unexecuted, not passed**.
- No Docker build/smoke, paid provider, live MinIO, device, audio, deployment, remote CI result, or physical playback proof is claimed. Only Python 3.12.10 was executed here; CI declares 3.11/3.12/3.13.

## Fixture safety and reproducible commands

All reviewer execution used private scratch HOME/TMPDIR/cache, explicit fake S3 credentials, metadata disabled, Python `-I -B`, frozen imports, and network/process guards installed **before** application / pytest import. No system `/tmp` was used for fixtures. Strict lock probes use the committed `scripts/test_agent_kit_guarded.py`, whose self-check rejects external IP, unrelated localhost, DNS, subprocess and shell access; all lock probes report **zero denied attempts after those self-checks**.

The full-suite / historical-base target runner uses an inspected adaptation of the committed EARS-84 full-suite guard (`harness/full_guard.py`, inherited by inspected Python subprocesses via `sitecustomize.py`). It allows only loopback ports registered by this run's fixtures; exact read-only legacy `git archive`, inspected fixture Python/admin commands and local ffmpeg/ffprobe shapes. The curl example gets a destination-checking curl wrapper, not live-host access. Historical objects were copied with a local fetch into private scratch `objects.git`; test Git reads use that scratch `GIT_DIR`, not shared worktree writes. Recorded denied destinations were self-checks and loopback unreachable-test destinations, never allowed external service access.

The full run left port-registry files for fixture sockets whose process teardown bypassed the close hook. No second run reused this registry. Any rerun needs a **new run root**; a stale port file is not acceptable future proof of listener ownership. Guards are Python boundary instrumentation, not an OS network namespace; shell examples were inspected and constrained as described.

Commands below name the retained harness and exact revisions. Use fresh basetemp children on rerun; do not reuse another worker's test directories.

```sh
R=/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears-87/independent-kq7jpui1
P=/home/delorenj/code/earshot-relay/.worktrees/ears-87-relay-test-hang/.venv/bin/python
# Equivalent strict environment used for the lock / regression-quality probes:
strict() {
  env -i PATH=/usr/bin:/bin HOME="$R/home" TMPDIR="$R/temp" \
    XDG_CACHE_HOME="$R/cache" AWS_ACCESS_KEY_ID=fixture \
    AWS_SECRET_ACCESS_KEY=fixture-secret AWS_EC2_METADATA_DISABLED=true \
    NO_PROXY='*' LC_CTYPE=C.UTF-8 /usr/bin/timeout 60 "$P" -I -B "$@"
}
cd "$R/candidate"
strict scripts/test_agent_kit_guarded.py --repo "$R/candidate" \
  --basetemp "$R/temp/pytest-locks-config" -c pyproject.toml -vv \
  "$R/harness/test_locks_review.py" \
  -k 'not deterministic_selector_sleep_handoff or candidate'
# 12 passed, 1 deselected in 0.41s, exit 0.
strict scripts/test_agent_kit_guarded.py --repo "$R/candidate" \
  --basetemp "$R/temp/pytest-regression-quality-3" -vv -c pyproject.toml \
  "$R/harness/test_regression_quality.py"
# 4 passed, 4 warnings in 1.45s, exit 0: CONFIRMS R1/R2 false passes.
strict scripts/test_agent_kit_guarded.py --repo "$R/base" \
  --basetemp "$R/temp/pytest-base-actual" -c "$R/candidate/pyproject.toml" \
  --timeout=8 "$R/candidate/tests/test_cross_loop.py"
# 2 failed, 2 warnings in 5.11s, exit 1: expected pre-fix control.
strict scripts/test_agent_kit_guarded.py --repo "$R/base" \
  --basetemp "$R/temp/pytest-failfast" -c "$R/candidate/pyproject.toml" \
  --timeout=2 -o faulthandler_timeout=1 "$R/harness/test_timeout_review.py"
# faulthandler at 1s, pytest thread-timeout at 2s, process exit 1.
# Actual independent full-run launcher (creates run-full; requires a fresh root on repeat):
heavy "$P" -I -B "$R/harness/execute_full.py"
# child full_runner.py -q --basetemp=.../run-full/temp/pytest tests
# 1702 passed, 7 skipped in 301.80s, exit 0.
```

The named-target command was `full_runner.py -vv --basetemp=$R/run-targeted/temp/pytest tests/test_scoped_service.py::test_real_base_crash_gap_compat_retry_is_refused` under an `env -i` run-targeted HOME/TMPDIR/cache, fake credentials, `EARS87_RUN=$R/run-targeted`, `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`, `GIT_DIR=$R/objects.git`, and an outer 90-second bound. `execute_full.py` records the exact child argv and constructs the corresponding clean full-suite environment.

## Required handback

Repair **R1 and R2** in the committed regression fixture, correct D1, preserve the passing lock cancellation behavior, and rerun the bounded regression / named target / full-suite gates on the resulting new candidate. No source repair or landing was performed by this reviewer. The current implementation's observed acceptance behavior is green, but the exact candidate's durable QUALITY verdict remains **CHANGES_REQUIRED**.
