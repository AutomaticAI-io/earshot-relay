# EARS-87 final independent SPEC + QUALITY review

## Verdict: PASS

- **Exact candidate:** `8218fe0a7917b3c80d20bab1f08c84e92f8c64d7`.
- **Repair diff reviewed against:** `9ea510d53be6dad64904d71ead0b27d56df42057`.
- **Entire feature reviewed against original base:** `0558603c8311208f767869260658159c09a497b4`.
- **SPEC: PASS. QUALITY: PASS. R1/R2 closed. No outstanding actionable blocker found.**
- No source edits, commits, pushes, board writes, releases or main landing performed. The parent owns integration and the ticket verdict.

The production lock fix remains the previously verified implementation, byte-identical to the initial candidate. The repaired committed tests now force real cross-loop contention, assert successful results and positive work, fail on coroutine/thread/callback errors, and join their fixture threads even on the reproduced failure paths. The added count-race repair preserves the target's assertions while making its manual flush phase exclusive. I independently re-executed these changed boundaries rather than repeating the complete historical matrix without cause.

## Identity and evidence binding

Reviewed worktree: `/home/delorenj/code/earshot-relay/.worktrees/ears-87-relay-test-hang`.

Own exact-commit snapshots, probes, receipts and logs (`$R`):
`/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears-87/final-independent-evy72ghj`.

Submitted final evidence (`$E`):
`/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears-87/repair-final-KDf1md08`.

Existing read-only interpreter (`$P`):
`/home/delorenj/code/earshot-relay/.worktrees/ears-87-relay-test-hang/.venv/bin/python`.
Python 3.12.10, pytest 9.2.0, pytest-timeout 2.4.0.

I extracted candidate, initial candidate and original base using `git archive`, compared each frozen tracked file to `git show REV:path`, and recorded hashes in `$R/manifest.json`. Candidate has 239 tracked files. I then independently checked:

1. Every submitted frozen candidate/base file still matches `$E/frozen-manifest.json`.
2. Every submitted receipt's complete candidate hash map matches that manifest; every executable/test/config byte matches exact commit `8218fe0...`.
3. The **only** candidate-snapshot/commit difference is `docs/verification/ears-87.md`, edited to record the results after execution. The full filename set matches; there are no unbound executable additions.
4. All **34** submitted execution receipts match their actual output hashes, exits, summaries, declared private environments, run roots, and recorded boundary counts/refused destinations.
5. `candidate-binding.json` names this exact candidate and its `audit-summary.json` hash is correct; the audit's manifest and harness hashes also verify.
6. Submitted `full_guard.py`, `full_runner.py`, `sitecustomize.py`, original independent lock probes and timeout probe remain byte-identical to the inspected first-review harness. The committed initial review copy is byte-identical to the original review report.
7. `src/`, `pyproject.toml` and `uv.lock` have **no changes from `9ea510d...`**. The final repair owns only the two test files and two review/evidence documents.

Important SHA-256s:

| File | SHA-256 |
| --- | --- |
| `src/earshot_relay/service.py` | `f8919aa5180e4b3627761799205242702475730b8eace9080782ca0cde8ec80d` |
| `tests/test_cross_loop.py` | `0bc5eaf53f7f2456005cba624fde32d5d1aa90c93bdafd08d5b6e7fe1f2fb853` |
| `tests/test_scoped_service.py` | `98cf92eeb8350a101aee44c7a706c990cb93264c7f0165b62ea0e15bd349d240` |

`$R/receipt-audit.json` retains the independently computed binding summary. Hashes establish byte/result consistency, not a signed execution attestation; the independent checks below exercised the frozen final commit directly.

## Findings disposition

### R1 — closed: crashed workers and callback errors no longer pass

Relevant repaired paths: `tests/test_cross_loop.py:22-119,155-213`.

`_LoopThread.submit()` records submitted coroutine `BaseException`s, and a loop exception handler collects callback failures. `_loop_threads()` closes every started worker even if an earlier close or test failed, then raises aggregated errors. Successful handoff requires the acquired event **and** the actual future result; mutual exclusion requires 25 successful entries from each of three workers, FIFO ordering, empty bookkeeping and no overlap. Joins are bounded and asserted terminated.

I reran four fault injections through the committed tests unchanged: failed waiter delivery, background-worker delivery errors, holder `KeyboardInterrupt`, and an uncaught loop callback exception. **All four fail, pytest exit 1, 4 failed in 4.12s.** All four failure paths print `ALL FIXTURE THREADS JOINED AFTER INJECTION`; no thread-warning-only false pass remains. The reproduced exception messages appear in the failure groups rather than being lost as pytest warnings.

These are deliberate expected-red oracle checks, not candidate defects or product pass counts.

### R2 — closed: real queued/suspended and selector readiness replaces elapsed-time assumptions

Relevant paths: `tests/test_cross_loop.py:71-87,132-172,175-213`.

`_start_waiter()` proves the actual submitted task is suspended at `hold()` with a pending `_fut_waiter`. There is no preceding await in that coroutine, so this is actual lock-wait evidence, not merely thread startup. The lost-wakeup test then waits for its real indefinite selector wait and does not issue a timer/test nudge until after its acquisition assertion. Every FIFO/mutual-exclusion participant is queued behind a held key before release, every round.

Independent negative controls:

- Run the repaired two tests against the original real `asyncio.Lock` implementation: **2 failed, 10 deselected in 4.11s; exit 1**. Output shows the lost selector wakeup and cross-event-loop-bound exception. Cleanup rescues/joins the fixtures.
- Postpone each waiter coroutine before it begins until teardown cancellation: **both repaired tests fail at `waiter did not queue at hold()`**, **2 failed in 0.14s; exit 1**, with both fixtures fully joined. Slow/nonparticipating workers can no longer yield the earlier zero-contention green result.

The runtime lock is not reimplemented or substituted in the scheduling check. Only worker scheduling is controlled. Original-base comparison selects the actual historical implementation via frozen imports.

### D1 — closed: CI trigger claim corrected

`docs/verification/ears-87.md:105-110` now correctly says `ci.yml` runs on main push / pull request, not an ordinary branch push. No branch-push CI/container proof is inferred. Production workflow/config files are unchanged.

### No new runtime blocker

The original real-lock cancellation probes and all **12 committed cases** pass on the exact final source. They cover queued first/middle/last cancellation, cancelled-before-release cleanup, scheduled wake and resolved-before-task-resume cancellation, holder cancellation, exception release, independent keys, cross-loop queued/granted cancellation, FIFO/mutual exclusion and a loop closed before scheduling its handoff.

The existing limit remains explicit: abruptly closing a loop **after it accepted but discarded a handoff callback**, or abandoning a holder, is not claimed supported recovery. It is not the graceful cancellation exercised by `asyncio.run`/TestClient shutdown and is not promoted into an unproven ordinary-runtime blocker.

## Additional scoped-service count-race repair

`tests/test_scoped_service.py:714-728` adds only `closing` plus a context split: finish the real lifespan context before the fake clock is advanced; use `closing(TestClient(...))` without lifespan startup for expiry/refusal, manual flush and fresh-after-flush requests. It does not replace the real API, auth, DB, writer, or lock.

I inspected `create_app()` and the actual Starlette behavior: startup spawns the real flush/prune tasks; lifespan exit cancels/drains the task group. The second client retains the same Relay, Store, auth middleware and routes but does not start another background flush worker. No prerequisite for these requests requires startup-only state.

**No original assertion was removed or weakened:** an AST comparison finds all **20** original target assertion expressions byte-structure equivalent before and after the repair. They still verify:

- Real legacy schema/crash gap, absent alias and repeated migration guard.
- Generic 409 for coalescing/cooldown/combined and no-key retries, with no owner ID/text/header disclosure.
- Unchanged original text/merge/provenance, owner retrieval and scoped 404.
- No writer effects on refusal; independent namespace replay wins with the original receipt ID.
- Fresh tag / channel acceptance and exact pending counts.
- Expired-but-unflushed ambiguity remains 409 with no writes.
- Manual flush returns exactly 3, exactly three writes occur, original text is emitted exactly once, and a fresh-after-flush request is accepted.

**Independent real-effect red/green schedule:** immediately before the target's manual `flush_due()`, I run the real `relay.flush_due()` on its original worker loop if still running. No return values are mocked.

- Initial target: both params fail the manual-count assertion after **background count 3 / manual count 0**, worker still live. **2 failed, 2 deselected in 3.09s; exit 1.** This confirms the count race is a test assumption, not lost/duplicate provider writes.
- Repaired target: original worker is closed, **background count 0 / manual count 3** for both params. **2 passed, 2 deselected in 3.41s; exit 0.** Independently observed five real 409 responses, one idempotent replay, and no owner pending ID/text disclosure in any refusal, including the expired one. The original write/replay/refusal assertions also run unchanged.
- Complete scoped-service module: **29 passed in 8.21s; exit 0**.

The split deliberately removes accidental concurrent/manual-flush competition from a privacy/migration count assertion. Forced real cross-loop coverage remains in the dedicated committed handoff/FIFO/cancellation tests; it is not erased to make the target green. This is the bounded neighboring-level correction (`belsky-doctrine`: reliable cross-loop relay test operations, not another test framework).

## Acceptance criteria

| Criterion | Final verdict | Evidence |
| --- | --- | --- |
| AC1: reproduce cross-loop hang and fix wrong code/test | **PASS** | Unchanged production fix retains original independent red/green proof; repaired committed regressions independently fail on real base and pass final candidate. Newly observed manual-flush count race independently reproduced and correctly isolated without assertion weakening. |
| AC2: 20 consecutive targeted + 3 full suites without hang | **PASS** | Verified every final raw log / receipt / executable-byte binding. 20 non-overlapping sequential target processes each exit 0 with 2 passes (40 executions); three complete suites each exit 0 with 1712 passed / 7 expected skipped. Failed earlier series is not blended in. |
| AC3: pytest timeout/faulthandler fail fast | **PASS** | Final config unchanged: timeout 300s, thread method, faulthandler 120s, locked pytest-timeout 2.4.0. Independently reran real base lost-wakeup fixture under final config shortened to 2s/1s: actual selector stack dump, pytest timer-thread dump and exit **1 in 2.268s**, not outer timeout 124. |

## Check results and evidence

### Final submitted acceptance sequence — audited, not rerun wholesale

All paths here are under `$E/logs/` with paired `.txt` and `.json`:

| Gate | Actual raw result | Exit |
| --- | --- | --- |
| `targeted-01` … `targeted-20` | Every log reaches 100% with **2 passed**, no warnings/errors/timeouts; 40 total parameter executions | 0 each |
| `full-1` | **1712 passed, 7 skipped in 207.67s** | 0 |
| `full-2` | **1712 passed, 7 skipped in 274.33s** | 0 |
| `full-3` | **1712 passed, 7 skipped in 351.63s** | 0 |
| `openapi` | Actual `scripts/gen_openapi.py --check` under guard, empty output | 0 |
| `base-failfast` | Real base selector deadlock, stacks at 1s / timeout at 2s, process 2.268s | 1, expected |
| `baseline-controlled` | 2 failed / 10 deselected, 4.09s | 1, expected |
| `injected-worker-errors` | 4 failed, 4.12s, all fixture threads joined | 1, expected |

Full log SHA-256s:

- `full-1`: `4048839bd8c4380e600bf01909af9b99ad763ae5ca07ba83f069577e8d82e362`.
- `full-2`: `970e5a183c2287569ada61c8ac6e17b48b8640cbf59e5f9cab92f5a4a926279c`.
- `full-3`: `2cc47b7a067c6078776d80c166abd5384cc89b056b13af4d03c02b9d50c53844`.

1712 is the unchanged 1700 base-suite passes plus 12 committed concurrency cases. Each full-suite command selects `tests` with no file exclusion or extra deselection. The seven expected skips are six opt-in SeaweedFS/Garage Docker provider cases and one private-network-namespace Hermes-hook case. These are **unexecuted, not passed**.

I read the earlier failed `repair-Jn0dpSVX/logs/targeted-20.txt`: actual `F.` and **2 != 3**, not a hang. The final docs preserve that failed series, stopped/incomplete earlier full run, and initial controlled-harness setup errors. None counts as a successful final gate. The final 20 target receipts all have identical repaired test hashes and monotonic, non-overlapping process times.

### Independent reruns of invalidated boundaries

All paths below are under `$R/logs/`, paired `.txt` / `.json`:

| Name | Actual result | Meaning |
| --- | --- | --- |
| `committed-locks` | **12 passed in 0.20s; exit 0** | All final committed concurrency cases |
| `independent-locks` | **12 passed, 1 deselected in 0.36s; exit 0** | Unchanged reviewer adversarial lock probes; base-only wrong-outcome check deselected |
| `base-controlled` | **2 failed, 10 deselected in 4.11s; exit 1** | Original real lock fails repaired oracles |
| `injected-errors` | **4 failed in 4.12s; exit 1** | R1 negative controls fail with collected failures and joined teardown |
| `delayed-workers` | **2 failed in 0.14s; exit 1** | R2 no-participation schedule fails readiness instead of passing |
| `initial-flush-order` | **2 failed, 2 deselected in 3.09s; exit 1** | Real background flush proves old target's count assumption wrong |
| `final-flush-order` | **2 passed, 2 deselected in 3.41s; exit 0** | Final target has exclusive flush phase, privacy/replay preserved |
| `scoped-service` | **29 passed in 8.21s; exit 0** | Entire changed target module |
| `failfast` | **exit 1 in 2.268s**, actual stacks | Real base hang cannot wedge final configured pytest |

Expected-red results are oracle/root-cause proof, not additional product passes. Separate overlapping runs are not added to full-suite totals. There were no unexpected reviewer harness failures in this rerun.

## Isolation, reproduction and limits

All reviewer fixtures run under private active-profile mode-0700 scratch HOME/TMPDIR/cache, empty inherited application environment, explicit dummy S3 credentials and metadata disabled; no system `/tmp`. Existing dependency environment is used read-only, with Python `-I -B`, frozen imports and guards installed before application/pytest import.

Strict lock/error/schedule probes use the unchanged committed `scripts/test_agent_kit_guarded.py`. Its network/process self-checks pass; each completed strict probe reports **zero denied boundary attempts after self-checks**. Target/legacy-DB probes use the previously inspected full guard inherited by Python children; only fixture-owned dynamically bound loopback listeners and exact inspected subprocess shapes are allowed. The historical `git archive 4206b81 src tests` reads objects fetched locally into this new scratch `objects.git`; no shared checkout writes. Target probes record only the four expected denial self-checks, with no subsequent operational destination attempts. No live external service was used.

Submitted 20 targets and all three full suites likewise have unique run roots/HOME/TMPDIR/cache/port registries; audit recomputed their boundary logs. External IP/DNS/process denials are explicit self-checks; other denials are fixture unreachable/closed localhost cases. Registries are not reused. These guards are Python instrumentation, not an OS sandbox; inspected shell/curl examples remain separately constrained in the complete-suite evidence.

Actual independent launcher commands (all setup/child argv/environments/exits/file hashes are retained in the corresponding receipts):

```sh
R=/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears-87/final-independent-evy72ghj
P=/home/delorenj/code/earshot-relay/.worktrees/ears-87-relay-test-hang/.venv/bin/python
"$P" -I -B "$R/harness/run_review.py" oracles
"$P" -I -B "$R/harness/run_review.py" target
"$P" -I -B "$R/harness/run_review.py" failfast
```

The launcher creates unique `run-NAME` roots; do not reuse those existing roots for another invocation. It checks every frozen tracked hash before and after each child. Strict child commands select final `pyproject.toml`, explicit new `--basetemp`, and either final or frozen original-base imports. Ordinary checks have 45-second outer bounds, legacy-target checks 90 seconds, failfast 15 seconds; internal thread bounds are 4 seconds.

I did **not** rerun all 20+3 acceptance processes redundantly: exact source/config are unchanged from the first review, complete final receipts bind the changed test bytes, and I reran the newly invalidated test/oracle/flush boundaries directly. Full acceptance counts here are independently audited submitted executions, not misrepresented as my own new matrix execution.

Remaining verification limits are unchanged and nonblocking for this ticket: only Python 3.12.10 executed locally (CI declares 3.11/3.12/3.13); no Docker build/smoke, paid provider/IAM, live MinIO, phone/audio/playback, remote CI, release or deployment claim. Abrupt loop abandonment after accepted handoff remains outside the supported recovery proof.

Final repository checks: review worktree still clean at `8218fe0...`; shared main checkout still clean at `0558603...`; all own frozen bytes unchanged; `git diff --check` passes. Reviewer outputs exist only in active-profile scratch; a generalized evidence-binding lesson was appended to the active profile's relay-review skill, not repository source or another profile.

**Final recommendation:** accept this exact candidate's SPEC and QUALITY gates. No actionable finding remains from this independent review. Parent may make its ticket/landing decision; this reviewer has not landed anything.
