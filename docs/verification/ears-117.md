# EARS-117 local candidate verification

These results are fixture-only; no Android, distributor, deployed service, real
outbound push, playback or listening claim is made. The controlled runner uses
private HOME/cache/storage, synthetic credentials, metadata disabled, denies
child processes and external DNS/connections, and permits only loopback ports
bound by its own process. The transport in wake delivery tests is an injected
recording fake. Tests use the existing dependency environment without modifying
it.

## Acceptance mapping

1. `test_registration_auth_replacement_removal_and_stale_replay` exercises the
   real protected ASGI route, signed registration/update, forged keys and stale
   replay. `test_two_enrollments_cannot_mutate_each_other` enrolls two genuine
   fixture keys and crosses them.
2. `test_cleanup_blocks_queued_old_registration` covers revoke and protected
   disconnect, durable endpoint/subscription clearing and re-registration refusal;
   `test_sender_rechecks_replaced_registration` pauses between selection and
   recheck and replaces the endpoint. The explicit deletion and old sequence are
   checked by the registration test. The small gap after final recheck cannot
   retract a packet already being initiated; see the public contract.
3. `test_async_postcommit_filter_coalesce_and_failure` covers owner writes,
   filtering, burst coalescing and writer failure; `test_scoped_commit_failure_never_schedules`
   injects a real control-connection commit failure after the writer and checks
   no schedule, then checks a successful scoped write schedules.
4. The async test measures completion before the 500ms sender window and injects
   a failing transport; the committed write completes and no sender exception
   propagates.
5. `test_invalid_endpoints_and_wire_payload` checks exact canonical payload and
   rejects private DNS before a socket is opened. The sender supplies only the
   counter and endpoint to its transport; no content, channel or key is passed.
6. All the above use disposable control SQLite, fake writer, in-process ASGI and
   a recording transport; the existing fixture starts only a process-owned Moto
   loopback endpoint.

## Actual checks

- `tests/test_device_wake.py`: 9 passed under the network/process guard.
- Guarded combined wake, beacon and pairing run before the last three wake tests:
  301 passed, 1 failed. The failing existing
  `test_replacement_generation_separate_from_old_and_legacy_receipts` fails
  identically against frozen base `fe553978f3931bf06ca0cf7515bd4fed3f99e1c1`;
  its fixed November fixture message is absent after application lifecycle
  pruning on the current December clock. The baseline reproduction exited 1;
  it is not a green suite.
- `scripts/gen_openapi.py` and `--check`: both exited 0 under network/process
  denial after regeneration.
- Docker smoke and provider tests were not run: Docker smoke builds/runs
  containers with host networking and provider tests are opt-in; neither was
  adapted into a verified no-live-fallback fixture for this candidate.

## Review boundaries

Endpoint checking rejects malformed URLs and non-global DNS answers; sender pins
the checked address, avoids HTTP proxies and redirects, validates TLS hostname,
and bounds socket operations and DNS waits. A stuck underlying DNS resolver
occupies the sole bounded resolver thread and can drop later hints. No real distributor or DNS transport was contacted in tests. Coalescing
is process-local, and already-started sends can race cleanup. Review race timing,
multihost address handling, TLS/proxy guarantees, replay recovery, queue pressure,
public-channel semantics, generated API schema and the exact candidate before any
landing.
