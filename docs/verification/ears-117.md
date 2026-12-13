# EARS-117 local candidate verification

> **REVIEW CANDIDATE; NOT LANDED.** Review of `6ce802e` found detached
> cancellation could cause an unindexed object and wake startup could occupy a
> shared PUT worker token. This revision restores the directly awaited PUT and
> moves dispatcher recovery onto a separate bounded bootstrap thread. Independent
> review remains required. A bootstrap creation failure or inherited Relay in a
> forked child drops hints until another Relay is constructed; no claim of
> automatic same-instance bootstrap recovery is made.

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
recovery assertions (exit 1). They pass with the repair. Independent re-review of
the new exact candidate is still required.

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
- Full CI pytest was not run: several inspected suites execute git, Python,
  shell, ffmpeg or other children, and this strict guard denies all children.
  It would require an inspected inherited child allowlist and isolated fixture
  addresses; allowing arbitrary subprocesses would defeat the no-live-fallback
  requirement. `uv sync --locked --extra discovery` was not run because it can
  access package networks and mutate a dependency environment.
- Docker smoke uses host-networked containers and provider tests launch Docker
  containers and can pull images; neither was run against the shared host daemon.
  No separately isolated container environment was established.

Endpoint checking rejects non-global DNS answers, pins the checked address,
avoids proxies and redirects, and checks the TLS hostname. DNS waits and queues
are bounded; a stuck underlying resolver can drop later hints. Coalescing is
process-local. Review the dispatcher and shutdown/fork lifecycle, queue overflow,
cleanup race, TLS/pinning and cross-process behavior before landing.
