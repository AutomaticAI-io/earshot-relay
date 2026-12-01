# EARS-87 relay test hang — repaired candidate verification

## Disposition

The final independent **SPEC: PASS / QUALITY: PASS** applies to exact source/test
candidate `8218fe0a7917b3c80d20bab1f08c84e92f8c64d7`. Its complete report is
preserved verbatim in
[ears-87-final-independent-review.md](ears-87-final-independent-review.md).
It closes R1/R2/D1 and confirms all three acceptance criteria. The parent verified
that report and dispatched ordinary source delivery; no further code changes or
review gates are pending.

The delivery commit adds that report and updates this document **only**. Every
other tracked byte must remain identical to `8218fe0...`; the prior 20-target /
three-full-suite receipts therefore retain their exact executable/test/config
binding. This is not a claim of new test executions on documentation changes.

Work branch `ears-87-relay-test-hang`, worktree
`/home/delorenj/code/earshot-relay/.worktrees/ears-87-relay-test-hang`, started from
`0558603c8311208f767869260658159c09a497b4`. Source delivery is authorized and in
progress. Before landing, the worker must pull `origin main` without rebase,
verify the reviewed bytes, fast-forward the clean existing main checkout when
possible, push main, verify remote ancestry, and remove only its merged worktree
and local branch. If concurrent source changes invalidate the reviewed tree, the
combined bytes require their own affected-boundary gates; a conflicting unrelated
file is not authority to resolve someone else's work.

No release, deployment, live-service, credential or board/state/label operations
are part of this delivery. The existing optional `image.yml` publishes `:edge` on
main push, so its active workflow will be temporarily disabled for the source-only
push and immediately restored; required `ci.yml` stays enabled. Actual push,
ancestry, cleanup and bounded CI observations are retained in private delivery
receipts and reported by the worker, not inferred as complete in this pre-push
commit.

The initial candidate `9ea510d53be6dad64904d71ead0b27d56df42057` was independently
reviewed **CHANGES_REQUIRED**: its runtime fix passed review, but its two new
tests could silently pass crashed workers or avoid contention entirely.
The complete review is preserved verbatim in
[ears-87-initial-independent-review.md](ears-87-initial-independent-review.md).
This repair changes **tests and evidence only**; `service.py`, `pyproject.toml`
and `uv.lock` remain byte-identical to that initial candidate.

## Confirmed cause and existing runtime fix (AC1)

The original call path crosses the TestClient portal's lifespan flush loop
(`api._flush_loop` → `relay.flush_due()` → `_tag_locks.hold`) and the test's
main-thread `asyncio.run(relay.flush_due())` at `test_scoped_service.py:718`.
The base shared one `asyncio.Lock` per key across both loops.

CPython 3.12.10 binds a contended asyncio lock to its waiting loop. Releasing
it from a different thread resolves that loop's future using plain
`call_soon`, not `call_soon_threadsafe`: outside debug mode it appends the task
wakeup without writing the selector self-pipe. An indefinitely sleeping
selector never wakes. A further contended acquire from the other loop raises
`RuntimeError: ... is bound to a different event loop`.

The initial standalone reproducer timed out (exit 124) with the cross-loop
RuntimeError traceback. The original named test passed 10/10 unfixed runs,
so this was never evidence of a naturally rediscovered full-test hang.
The reviewer independently forced the actual selector-sleep boundary: the base
stalled until a manual nudge; the candidate woke without one.

The existing fix uses a `threading.Lock`-guarded FIFO of loop-local futures
per key, transfers ownership with `call_soon_threadsafe`, removes cancelled
waiters, and passes ownership on when a granted waiter is cancelled before
resuming. The repair does not change it: the review found no ordinary runtime
cancellation/FIFO regression, and fresh adversarial probes below agree.

**Closed-loop limit:** the implementation skips a waiter whose loop is already
closed **when scheduling the handoff**. It does not guarantee recovery if a
loop abruptly discards an already-accepted callback or abandons a holder.
Graceful `asyncio.run`/TestClient cancellation is different and is covered.

## Review repairs (R1, R2, D1)

One level up (`belsky-doctrine`): reliable **cross-loop relay test operations**,
not a new runtime framework.

### R1: worker failure is failure, cleanup is unconditional

`tests/test_cross_loop.py` now uses one bounded loop-thread helper which:

- captures submitted coroutine `BaseException`s and loop callback/thread errors;
- re-raises them on the test thread, including failures discovered during cleanup;
- cancels and drains remaining tasks, shuts down async generators, and closes
  each loop in `finally`;
- attempts to close **every** worker even if the test or another close failed;
- joins every thread with a bound and fails if any is still alive.

Success requires actual acquisition results, per-worker positive work counts
(25 rounds for each of three workers), empty lock bookkeeping and no overlap.
A finally-set done flag or a silent thread crash can no longer stand in for
successful work. Expected task cancellation is asserted explicitly.

### R2: actual queued-waiter and selector-readiness handshakes

The holder cannot release until each participant's task is proven suspended
inside the actual `hold()` await: there is no other await before that boundary,
and a loop-side assertion verifies its pending `_fut_waiter`. This does not
substitute a fake lock or depend on the runtime's internal queue representation.

The lost-wakeup test additionally observes the waiter's actual indefinite
selector wait before release, with **no later timer or test callback** allowed
to nudge that loop until the acquisition assertion. Cleanup supplies a nudge
only after that assertion, rescuing even the broken base and joining its threads.

The mutual-exclusion test serially proves all three workers queued behind an
owner on each round, then checks FIFO acquisition order, successful results,
mutual exclusion and 25 successful entries per participant. Delaying a thread
cannot create an uncontended green path: readiness either succeeds or fails
within the bound. `asyncio.sleep(0)` yields in the critical section; wall-clock
sleep durations are not readiness evidence.

### Committed additional probes

The file contains **12 collected cases**, including the two repaired tests:

- queued first/middle/last cancellation; FIFO survivors and key cleanup/reuse;
- cancellation before release cleanup, after wake scheduling, and after future
  resolution but before task resumption;
- cancellation of a holder, an exception inside the next holder, and independent
  key progress;
- cross-loop queued and granted-before-resume cancellation with a live successor;
- a waiter loop closed before handoff being skipped for a live successor.

Same-loop cases use asyncio debug mode. Cross-loop probes keep real locks and
real event-loop threads; assertions and teardown are bounded.

### D1: CI triggers corrected

`.github/workflows/ci.yml` runs on **main push or pull_request**, not an ordinary
work-branch push. It also defines Docker smoke and opt-in SeaweedFS/Garage
provider gates. The repair/review phase did not create or infer a PR, remote CI
run, container gate, deployment or publication. The source-delivery phase checks
actual main-push CI separately; it does not relabel those unexecuted local
container gates as passed.

## Repair execution evidence

Durable root (`$R`):
`/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears-87/repair-final-KDf1md08`.

`candidate/` freezes the initial committed tree plus the repaired test bytes;
`base/` freezes `0558603...`. `frozen-manifest.json` records SHA-256s for every
frozen file; the runner verifies them before and after **every** execution.
Final executable/test bytes are compared with this snapshot before handback;
only verification-document edits may follow execution. Each `logs/NAME.json`
records exact argv, cwd, clean environment, timeout, initial/base identity, all
candidate file hashes, process exit, duration, log hash and boundary counts.
`logs/NAME.txt` is the corresponding real stdout/stderr, not synthesized output.
The final `audit-summary.json` verifies all log hashes and repeated-run counts,
records harness hashes and boundary summaries, and compares every frozen file
against the final worktree: **only this verification document differs**. All
executable/test/config bytes and the historical review copy exactly match the
frozen snapshot used by the gates.

Repaired `tests/test_cross_loop.py` SHA-256:
`0bc5eaf53f7f2456005cba624fde32d5d1aa90c93bdafd08d5b6e7fe1f2fb853`.
Unchanged `service.py` SHA-256:
`f8919aa5180e4b3627761799205242702475730b8eace9080782ca0cde8ec80d`.
Repaired named-target module SHA-256:
`98cf92eeb8350a101aee44c7a706c990cb93264c7f0165b62ea0e15bd349d240`.

### Test-oracle proof and lock probes

Executed with the committed strict guard before application/pytest imports,
Python `-I -B`, private HOME/TMPDIR/cache, fake S3 credentials, metadata disabled:

| Gate | Actual result | Meaning |
| --- | --- | --- |
| Repaired two regressions against base under their controlled wait/selector schedule | **2 failed, 10 deselected in 4.09s; exit 1** | Expected red: real lost wakeup and cross-loop RuntimeError; no orphan fixture threads. `baseline-controlled.txt` |
| Inject wake failure into waiter and background workers; holder `KeyboardInterrupt`; callback error | **4 failed in 4.12s; exit 1** | Expected red: all four invoke the repaired tests unchanged, fail with the injected exception, and print `ALL FIXTURE THREADS JOINED AFTER INJECTION` in finally. `injected-worker-errors.txt` |
| All repaired committed lock cases | **12 passed in 0.15s; exit 0** | `candidate-locks.txt` |
| Reviewer's unchanged real-lock adversarial probes | **12 passed, 1 deselected in 0.32s; exit 0** | `independent-probes.txt`; deselection is the base-only known-wrong-outcome test, not omitted candidate behavior. |

Each strict run reports **0 denied boundary attempts after guard self-checks**.
Expected-red runs are defect/oracle proof, not counted as product passes. Probe
counts overlap committed coverage and are not added to the full-suite totals.

### Additional reproduced count race in the named target

The first repair sequence retained `test_scoped_service.py` unchanged. Its first
19 targets passed, but target 20 failed (no hang) with **2 != 3** at the manual
`flush_due()` count assertion. The real lifespan worker can consume a due row
between the test's pre-flush assertion and its manual flush; claiming the whole
count belongs to that single call was wrong. Those failed-sequence logs remain
under `ears-87/repair-Jn0dpSVX/logs/targeted-20.{txt,json}`. The concurrent initial
full run was stopped on discovery and is **incomplete, not passed**; process
inspection confirmed no orphaned full-run child remained.

A controlled schedule then makes the real background loop perform the real
flush just before the test-side call (no mocked results or lock bookkeeping):
**both original parametrizations fail** (2 failed / 2 deselected, exit 1,
`initial-target-count-race-2.txt`), with 3 rows actually written by the worker.

The named test now exits its real lifespan context **before** advancing fixture
time, then uses a `closing(TestClient(...))` without lifespan startup for the
expired-window refusal, manual flush, exact writes, and fresh-after-flush checks.
All original privacy/idempotency/refusal/write assertions are retained. This
creates an explicitly exclusive manual-flush phase without disabling real startup
coverage or weakening the count assertion; dedicated handoff tests above retain
forced concurrent lock coverage. Under the same controlled schedule the repaired
target's original worker loop is closed, both parametrizations pass (2 passed /
2 deselected, exit 0, `repaired-target-controlled-2.txt`). The complete scoped
service module also passes **29 in 8.16s, exit 0** (`scoped-service.txt`).

The first version of this private controlled-count harness omitted the imported
`moto_endpoint` fixture and produced 2 setup errors for each selection. Those
logs are retained (`initial-target-count-race.txt`,
`repaired-target-controlled.txt`) and **are not regression proof**; only the
corrected `-2` invocations above establish red/green behavior. The guard and
candidate executable bytes were unchanged by that harness correction.

### Required repeated gates (AC2)

The repaired test bytes, all source and config are frozen and immutable across
the 20 named-target and three full-suite runs. Each invocation gets a **new**
run root, private HOME/TMPDIR/cache and port registry; no stale listener registry
is reused. Heavy jobs use `heavy`.

Results on the final frozen executable/test bytes (individual process exits are
in their JSON receipts):

- **20/20 consecutive named-target invocations, exit 0 each**: two
  parametrizations each, **40 passed executions**, no hangs (`targeted-01` through
  `targeted-20`). This sequence restarted from zero after the additional count-race
  repair; the earlier failed sequence is not blended into it.
- Full suite run 1: **1712 passed, 7 skipped in 207.67s; exit 0** (`full-1`).
- Full suite run 2: **1712 passed, 7 skipped in 274.33s; exit 0** (`full-2`).
- Full suite run 3: **1712 passed, 7 skipped in 351.63s; exit 0** (`full-3`).
- Generated OpenAPI `scripts/gen_openapi.py --check`: **exit 0**, run under
  `harness/check_openapi.py` and the same full guard (`openapi`).

1712 = 1700 base-suite passes plus 12 committed lock cases (not the overlapping
review probes). Each full run selects all 1719 configured cases; no test-file
exclusions or extra deselections. The seven expected skips remain unexecuted:
six SeaweedFS/Garage Docker-provider cases and the private-network hook case.

### Fail-fast config retained (AC3)

Unchanged candidate configuration:

```toml
timeout = 300
timeout_method = "thread"
faulthandler_timeout = 120
```

Locked dev dependency `pytest-timeout==2.4.0` is present. The initial independent
review proved a real base selector deadlock fails with
shortened timeout 2s / faulthandler 1s, rather than outer timeout 124. The repair
reran that unchanged reviewer fixture against the frozen base with the final
config: **exit 1 in 2.268s**, faulthandler stacks at 1s and timer-thread stacks
at 2s (`base-failfast.txt` / `.json`), including the main selector wait. This is
expected-red fail-fast proof, not a product pass. Current strict/full runs load
the retained timeout plugin and config. The thread method
intentionally kills a wedged pytest process with all stacks, instead of allowing
an indefinite hang.

## Fixture boundary and reproducible commands

The inspected review harness was copied into `$R/harness/`, **not weakened**:
`full_guard.py`, `full_runner.py`, `sitecustomize.py`, `check_openapi.py`, and
`test_locks_review.py`. The full guard is installed explicitly before parent
imports and inherited by inspected Python children. It permits only dynamically
registered fixture loopback ports and exact inspected subprocess shapes (legacy
read-only `git archive`, fixture CLI/admin, local ffmpeg/ffprobe, guarded examples).
Legacy Git objects live in private `$R/objects.git`, fetched locally read-only;
tests do not use a shared mutable checkout for Git writes.

The parent launcher `harness/run_gates.py` supplies env from an empty dictionary:
private PATH/HOME/TMPDIR/cache, fake AWS credentials, metadata disabled,
`NO_PROXY=*`, `LC_CTYPE=C.UTF-8`; full runs additionally get private guard metadata,
`GIT_DIR=$R/objects.git`, and disabled plugin autoload (pytest-timeout explicitly
loaded). Inspected curl examples use the reviewer's destination-checking wrapper.
Every full-run parent self-checks external IP, unrelated localhost, DNS and
operational subprocess refusal. Full-suite boundary logs retain refused fixture
unreachable/closed-listener loopback destinations as refusals, not live access;
external IP/DNS/process denials are the explicit self-checks. Each run's exact
counts/destinations are in its receipt and `audit-summary.json`. The guard is
Python instrumentation, not an OS network namespace; inspected shell examples
remain separately constrained.

Reproduce with the existing dependency interpreter (`$P`), no shared venv sync:

```sh
P=/home/delorenj/code/earshot-relay/.worktrees/ears-87-relay-test-hang/.venv/bin/python
R=/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears-87/repair-final-KDf1md08
# Each command allocates fresh run-NAME roots; use a new owned root on repeat.
"$P" -I -B "$R/harness/run_gates.py" oracle
heavy "$P" -I -B "$R/harness/run_gates.py" targeted
heavy "$P" -I -B "$R/harness/run_gates.py" full
```

The launcher enforces 90-second outer bounds on individual target/oracle checks
and 900 seconds per full suite; in-test thread assertions are bounded at 4s.
`logs/*.json` retains the actual child commands/environments. The complete
configured `tests` suite is selected with no file exclusions. OpenAPI `--check`
is also executed under the full guard.

## Initial-candidate history (not repaired-candidate gate evidence)

The initial 20 targets passed (40 parametrizations), and three full suites
reported 1702 passed / 7 skipped in 272.32s, 215.48s and 208.46s. Those logs remain
under `ears-87/logs/`. The review independently reran a full suite (1702/7) and
confirmed the runtime fix but required test-oracle repair. The original two
regression tests failed under ordinary baseline scheduling yet **could both pass
under controlled non-contentious scheduling**. Their original "deterministic"
claim was wrong and is superseded by the queued/selector proof above.

## Limits and outstanding work

- Final independent review passed exact `8218fe0...`; its verbatim report is
  linked above. The only delivery additions are documentation. Remote landing and
  CI completion must be verified from actual Git/GitHub results, not this text.
- Only Python 3.12.10 is exercised locally; CI declares 3.11/3.12/3.13.
- Seven expected full-suite skips (six Docker providers, one private-namespace
  hook) are unexecuted, not passed. No Docker build/smoke, real provider IAM,
  live MinIO, device/audio/playback, remote CI, release or deployment proof.
- Abrupt loop abandonment after an accepted handoff is not claimed supported.
- This repair owns `tests/test_cross_loop.py`, the six-line lifespan/count-race
  repair in `tests/test_scoped_service.py`, this document, and the historical
  review copy only; production source and dependency/config files are unchanged
  from the first reviewed candidate.
