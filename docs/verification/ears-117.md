# EARS-117 local candidate verification

## Current status — 2026-12-16

The wake implementation landed on relay `main` in [PR #1](https://github.com/AutomaticAI-io/earshot-relay/pull/1)
(commit `e1694b89799afb6ff9167e8b9eae32583d2e5ff4`). Independent review
approved the fixture-clock repair `238a62d95ae4fe63f8a1e6fda63880cef32ef55d`
with no blocking findings: 28 targeted cases and two independent real-write and
cleanup probes passed. The reviewer confirmed that cleanup can race an already
initiated send after the final registration check; no stronger guarantee is claimed.

The exact repair candidate passed the full suite on Python 3.11, 3.12 and 3.13:
**1778 passed, 7 skipped** on each. Six skips were the separately run provider
cases; one required the EARS-48 private-network harness. Generated OpenAPI
`--check` passed. Docker smoke passed with fixture-container restart persistence,
and all **6** SeaweedFS/Garage provider cases passed. Logs and the independent
verification receipt are in the active profile scratch at
`ears117-verification-238a62d/receipt.md`; the Python 3.12 run is in
`ears117-gates/logs/pytest-net-serial.log`. These are local gate results, not a
claim that the earlier failed GitHub CI run passed. No Android, live distributor,
deployment, physical playback or listening result is claimed.

## Historical candidate snapshot — 2026-12-13

The original checkpoint and its failed or incomplete gates follow unchanged;
its present-tense status and next steps describe that earlier checkpoint, not
the current status above. Git history records subsequent source landing.

> **REVIEW CANDIDATE; NOT LANDED.** Independent acceptance review passed exact
> `5818b876b71e760e544a826c84c7c87ea222f32c`; required CI gates are not green.
> A bootstrap creation failure or inherited Relay in a forked child drops hints
> until another Relay is constructed; no automatic same-instance recovery is claimed.

Fixture-only; no Android, distributor, deployed service, real outbound push,
playback or listening claim is made. The test runner uses private HOME, cache and
storage, synthetic credentials, metadata disabled, denies child processes and
external DNS/connections, and permits loopback connections only to ports bound
by its own process. Wake transports are recording fakes. The existing dependency
environment is read-only.

## Independent review and repair

Independent review of `12dfe9175e9659f967a2b1cf7b02a13f0af718da` returned
**CHANGES REQUIRED**: synchronous scheduler locking/thread startup could delay
committed writes (P1), and a full queue could prevent recovery after transient
worker-start failure (P2). Both findings were reproduced by the independent
reviewer using real `Relay._put` calls and a fake writer.

The repair moves worker startup and its lock to event-triggered dedicated
threads. The directly awaited PUT performs only bounded deque appends and a
nonblocking pipe signal after a successful writer and scoped commit; bootstrap
and sender starts are not executed by the shared PUT pool or event loop. A new
submission signals startup even when the channel queue is saturated.
`test_real_put_returns_while_scheduler_lock_held`,
`test_real_puts_return_while_worker_start_stalled`, and
`test_full_queue_recovers_after_transient_worker_start_failure` exercise real
writes at those boundaries; the last test requires actual fake transport delivery
once startup recovers. With these same three tests applied to a frozen archive of
`12dfe917`, all three failed for the intended lock, stalled startup, and absent
recovery assertions (exit 1). They pass with the repair. Review of `6ce802e`
identified a queued-write cancellation defect and shared worker saturation;
`5818b876` restores directly awaited PUT and isolates wake bootstrap. Independent
acceptance review returned **PASS** for `5818b876`: report at
`~/.hermes/profiles/earshot-pm/cache/scratch/ears117-review-5818/report.md`.
Review is not a CI or deployment approval.

## Acceptance mapping

1. `test_registration_auth_replacement_removal_and_stale_replay` exercises the
   real protected ASGI route, signed registration/update, forged keys and stale
   replay. `test_two_enrollments_cannot_mutate_each_other` enrolls two genuine
   fixture keys and crosses them.
2. `test_cleanup_blocks_queued_old_registration` covers revoke and protected
   disconnect, durable endpoint/subscription clearing and re-registration refusal;
   `test_sender_rechecks_replaced_registration` pauses between selection and
   recheck and replaces the endpoint. Explicit deletion and the old sequence are
   checked by the registration test. A packet after the final recheck cannot be
   recalled; see the public contract.
3. `test_async_postcommit_filter_coalesce_and_failure` covers owner writes,
   filtering, burst coalescing and writer failure; `test_scoped_commit_failure_never_schedules`
   injects a control-connection commit failure after the writer, checks no
   schedule, then checks successful scoped scheduling.
4. The three review regressions above cover a held sender lock, stalled worker
   startup, and full-queue recovery through actual `_put`. The async test also
   injects a failing transport and checks the committed write result.
5. `test_invalid_endpoints_and_wire_payload` checks the canonical payload and
   private DNS refusal. `test_real_sender_constructs_exact_request_without_following_redirect`
   records the real sender's HTTP request at a mocked boundary. No real TLS
   handshake, distributor or DNS transport is claimed.
6. Tests use disposable control SQLite, a fake writer, in-process ASGI and a
   recording transport; Moto binds a process-owned loopback port.

## Actual checks and limits

- Current focused wake suite: **21 passed**, including fork, boot thread/pipe
  failures with recovery, dead-dispatcher read failure recovery and stalled
  dispatcher startup through real registered `_put` calls. It includes actual
  queued `send_text` cancellation with no writer effect or message row, plus
  stalled startup against both a one-token pool and a default 40-token pool with
  39 occupied workers. Python emitted six warnings for controlled multithreaded
  `fork()`; children are timeout-bounded and inherit the network guard.
- Independent reviewer's unmodified acknowledgment, lifecycle and original
  repair probes run against a scratch copy: **9 passed**, three fork warnings.
- Scoped service separately: **27 passed, 2 deselected** (the child fixtures).
- Combined wake, device-beacon, pairing and scoped-service run before the final
  additional bootstrap-failure test: **342 passed, 1 failed, 2 deselected**.
  The failing beacon generation fixture is the known base failure below.
- Previous combined wake, device-beacon, pairing and scoped-service run: **334 passed,
  1 failed, 2 errors** (exit 1). The failing pre-existing
  `test_replacement_generation_separate_from_old_and_legacy_receipts` also failed
  on frozen base `fe553978f3931bf06ca0cf7515bd4fed3f99e1c1`: its fixed November
  fixture message is pruned on the current December clock. The two scoped-service
  cases require `git archive` and a Python child; the strict process guard denied
  the former, so neither case ran. Do not treat this as a passing suite.
- Generated OpenAPI `--check`: exit 0 with network and child processes denied.
- Full CI pytest on draft [PR #1](https://github.com/AutomaticAI-io/earshot-relay/pull/1),
  [run 49126852246](https://github.com/AutomaticAI-io/earshot-relay/actions/runs/49126852246),
  tested exact `5818b876`. Python 3.11, 3.12 and 3.13 each reported **1764
  passed, 7 failed, 14 skipped**. All seven failures reproduce on frozen base
  `fe553978`: six parameterizations of legacy CLI beacon receipt and the beacon
  generation case above. Logs show fixed-date messages pruned before lookup.
  OpenAPI and Docker smoke CI steps were skipped after pytest failed; providers
  are opt-in. This is an actual failed CI run, not a passing gate.
- Local full pytest on exact candidate with a private Bubblewrap filesystem and
  network namespace, localhost-only hosts file, synthetic environment and private
  HOME: **1769 passed, 8 failed, 8 skipped**. Seven failures are the same base
  beacon cases; the eighth is missing `zeroconf` in the existing read-only local
  environment. Discovery extra was installed in the GitHub jobs. Fork emitted six
  warnings. An initial sandbox run lacked a localhost hosts entry and had extra
  name-resolution failures; it was superseded by this corrected run.
- Docker smoke was not run against the shared host daemon; its CI job was skipped.
  No separately isolated daemon and image/network environment was established.
  Provider tests are opt-in and were not run. A main push triggers automatic
  `:edge` image publication; no main push, image publication, or deployment
  occurred in this delivery. The hold is failing required CI and missing Docker
  smoke evidence, not a separate owner-approval requirement.

## Durable checkpoint and next steps

The worktree is `/home/delorenj/code/earshot-relay/.worktrees/ears-117-device-wake`
on branch `ears-117-device-wake`. Retrieve its current pushed checkpoint through
[draft PR #1](https://github.com/AutomaticAI-io/earshot-relay/pull/1). The
reviewed executable and test code is `5818b876b71e760e544a826c84c7c87ea222f32c`;
subsequent commits modify this verification document only. EARS-117 remains an
incomplete, blocked checkpoint, not a landing.

A coding worker should repair the date-dependent baseline test fixtures under a
separately scoped regression fix, then run required full pytest, OpenAPI and
Docker smoke checks. After gates pass, perform integration review and landing;
retain the independent review and base comparison evidence above.

Endpoint checking rejects non-global DNS answers, pins the checked address,
avoids proxies and redirects, and checks the TLS hostname. DNS waits and queues
are bounded; a stuck underlying resolver can drop later hints. Coalescing is
process-local. Review the dispatcher and shutdown/fork lifecycle, queue overflow,
cleanup race, TLS/pinning and cross-process behavior before landing.
