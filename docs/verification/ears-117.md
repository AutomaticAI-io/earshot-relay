# EARS-117 implementation checkpoint — not a delivery

Status: **not implemented, not ready for review or integration**. This document is a
handoff of source inspection, not evidence that any acceptance criterion passed.
No wake API, persistence, sender, tests, or OpenAPI changes are present at this
checkpoint. The existing relay behavior is unchanged.

Base inspected: `fe553978f3931bf06ca0cf7515bd4fed3f99e1c1`.

## Existing seams

- `device_beacon_api.py` enforces the configured direct HTTPS origin, workspace,
  capped closed JSON, generic refusal, and enrolled Ed25519 proof. The bearer
  exemption in `api.py` is path-specific; a new route must be added explicitly.
- `device_beacons.py` checks the full transcript binding, signature, revocation,
  and disconnection. Its existing proof domain and schema are receipt-specific;
  a wake route needs its own signed domain and closed schema, not a forged receipt.
- `Pairing.transaction()` in `pairing.py` serializes protected state against the
  owner revoke operation. Disconnect records a durable enrollment tombstone in
  `device_beacon_disconnected`. Wake cleanup must cover both entry points and
  existing databases without silently permitting disconnected enrollments.
- `Relay._put` calls `writer.put` under a control transaction for scoped callers;
  its `db.commit()` occurs before the worker returns. An enqueue after that
  return must not run on write or commit failure and must never change the write
  outcome if enqueue fails. Owner and scoped writes both need the same hook.
- `Pairing.test` separately calls `writer.put` inside its own transaction. Its
  intended wake behavior needs a deliberate contract decision and verification;
  don't assume an `_put` hook covers it.

## Safety and proof still required

Implement and test a closed key-bound API for existing enrolled devices, optional
registration at pairing, explicit per-enrollment deletion, revoke and disconnect
cleanup, live-bound transactional reauthorization, public-channel filtering, and
missing-list versus empty-list semantics. Do not leak bearer-secret destinations
through responses, logs, redirects, or exceptions. Define replay/replacement
semantics and test crossed device keys and in-flight revocation/cleanup/replacement.

The network sender must resolve and pin safe public addresses for each connection,
reject mixed/unsafe results and redirects, preserve TLS hostname verification,
ignore proxy environment, use bounded queue, threads and timeouts, and ensure
DNS rebinding cannot bypass the destination check. Do not test a live distributor.
A 500 ms per-device coalescing window must use bounded event-triggered work, not a
recurring scheduler. The exact payload is `{"v":1,"w":<counter>}`; hints are not
message delivery or playback proof. Establish what cleanup guarantees for an
already-started send and prove the chosen synchronization under concurrent revoke,
replacement and multiple processes rather than assuming an in-memory cancellation
is sufficient.

All six acceptance criteria remain **unverified**. Required checks include actual
protected API proof and ownership, cleanup/races, public-channel filtering,
writer failure and scoped-commit failure, nonblocking/failing sender isolation,
payload privacy/coalescing/bounds, and fixture-only execution without real outbound
connections. Generate and verify `openapi.yaml`, document the wire contract for
consumers, and run the relevant suite with private HOME/storage and an inspected
network guard. No Android or production-service proof is implied.

## Baseline observation

A clean-environment, network-denied invocation of `scripts/gen_openapi.py --check`
against the unchanged base exited 0 using the existing read-only dependency
interpreter. The first harness attempt exited 1 because its subprocess sentinel
was not subscriptable; the corrected sentinel subclasses `subprocess.Popen`. This
is a baseline check only, not a test of EARS-117.
