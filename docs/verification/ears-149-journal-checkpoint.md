# EARS-149 relay journal checkpoint (incomplete; not N1 acceptance)

Base: `1ae4275ce0cd4e2b18399fef57e641e416f3377d`. This checkpoint adds an inert, installation-local read-only `earshot_notify.journal.occurrence(store, occurrence_id)` projection over the actual witnessed EARS-145/EARS-148 ledger, not another database. It changes no producer, authorization boundary, effect, routing or activation gate. It is **not** the requested complete EARS-149 implementation; do not land as the completed ticket without the work below and independent review.

## Record classes, provenance and retention

| Class | Location / allowed fields | Provenance, transitions, access and retention |
|---|---|---|
| Journal projection | UUID occurrence, pinned revision, pending/closed, allowlisted decision disposition, late count, coarse outbox/terminal state, coarse allowlisted evidence, unknown device identity and device outcome | Derived under the existing admission lock and verified witness from the canonical per-installation SQLite store. `occurrence` is an in-process API, **not** an authorization boundary: a future transport must authenticate and authorize that exact installation, and never accept an arbitrary DB path. No event, speech, provenance, policy internals, rule or target is projected. No projection record is separately stored. |
| Pending protected inputs | Original validated event bytes and bounded caller-supplied transport provenance in `admission_inputs` | Admission creates records; close atomically records a decision and deletes inputs. Access to DB/WAL/backups and in-process code must be restricted to the installation owner. Provenance can contain sensitive caller data; it is not projected. |
| Outbox | Protected action and optional speech, pinned revision, occurrence, ready/inflight state | EARS-145 close creates; EARS-148 claim transitions ready to inflight; terminal finish deletes, cancellation after claim is unknown. EARS-148 recovery records unknown rather than resend. Protected like pending input. |
| Occurrence and event tombstones | Admission's UUIDs, revision, deadline, state, coarse decision, late count; event UUID, digest algorithm/digest, kind and disposition | Written by existing admission/decision and dispatch transactions; lifetime of installation with finite capacity and backpressure. Decision includes policy and selected identifiers and is **not** a default projection. Existing policy history depends on it; do not prune it as part of this checkpoint. Tombstones are pseudonymous metadata, not anonymous. Protect them and witness under installation access controls. |
| Device diagnostics | No durable device record introduced | Current Target supplies exclusivity/public/alarm booleans but no authoritative device identity or per-device receipt. The projection explicitly returns `unknown` for both, including on transport acceptance. Unknown is not a device, outcome, playback or hearing claim. Implement actual privacy-bounded device records only after an authenticated identity/receipt owner supplies a trustworthy join and transition semantics. |

SQLite logical deletes are not secure erasure. WAL, database pages, snapshots and backups can retain prior protected content. Protect and limit all copies; back up SQLite consistently and retain the current witness independently. A rollback of both DB and witness cannot be detected. Existing witness-first crash ambiguity refuses operation until independently verified repair; this checkpoint does not change or bypass that protocol. Existing `docs/notify-admission.md` describes its limits.

## Real checks in this isolated worktree

- `heavy /home/delorenj/code/earshot-relay/.venv/bin/python -m pytest -q tests/notify/test_occurrence_journal.py tests/notify/test_admission_store.py tests/notify/test_dispatch_policy.py tests/notify/test_catalog.py tests/notify/test_revision_store.py -o cache_dir=<unique-private-scratch>/cache --basetemp=<unique-private-scratch>/tmp`: **94 passed, 9 warnings**, exit 0. Existing parent environment used without installing. The five new projection tests cover restart, late count, explicit unknown, protected input/outbox deletion, real admission/dispatcher fake seat and catalog, tamper refusal, unknown recovery, no resend, identity isolation, and cancellation. Existing tests additionally exercise pinned map changes, missing/corrupt catalog, retry/conflict and process-death recovery. FakeSeat is inert; no real playback, device or host was used.
- `/home/delorenj/code/earshot-relay/.venv/bin/python scripts/gen_openapi.py --check`: exit 0. The interface is not exposed by OpenAPI.
- Tests use active-profile scratch as TMPDIR and an isolated pytest cache/root. No live sends, audio generation, deployments, installation or production access.
- CI `uv sync --locked --extra discovery`, full pytest, wheel/import/starter proof, Docker smoke and provider tests **not run**. They are not implied by focused checks; installs and unexamined live/provider paths are outside this worker's authority.

## AC / CONTRACTS §7 status (pass, fail, unknown)

| Criterion | Status and bounded evidence |
|---|---|
| 1 occurrence metadata, per-device diagnostics, privacy and retention | **Incomplete.** Canonical witnessed projection implemented and fixture-tested; per-device records, authoritative identity joins, external authorized access and retention policy/controls for such records do not exist. |
| 2 durable admission / outbox / recovery | **Partial fixture pass.** Existing real admission, revision DB, outbox and dispatcher exercised. Unknown terminal is not resent in tested paths. No claim on all crash windows or production. |
| 3 real revision/catalog/map | **Partial fixture pass.** Existing approval, admission pin, real catalog and dispatcher used by selected existing tests; future checkpoint must exercise actual map control service and journal together, including after-admission map change and asset failures on the journal projection. |
| 4 deploy and attention, approved sounds and local/SSH/bucket matrix | **Unknown.** No live effects; refusal is not positive exclusivity proof. Local activation remains refused; EARS-167/168 own positive SSH/alarm. |
| 5 host-absent relay actual delivery | **Unknown.** FakeSeat is not actual delivery; no adapter reports `seat_unavailable`; shared target refusals are not proof of delivery. |
| 6 legacy + real S26 | **Unknown.** No legacy route or hardware tests in this run. No inference of hearing. |
| 7 costs, rate, LIST, wakes, battery | **Unknown.** No baseline, workload, price basis, device or measurements. Preserve EARS-23/116 holds and coordinate EARS-81. |
| 8 CONTRACTS §7 N1 | **Unknown / not passed.** No independent host/relay runtime proof, compatibility matrix, real mapped alarm or authorized positive effect. Fixture-only evidence does not prove N1. |

## Next steps for the owner

1. Review this checkpoint's interface and integrate a real authenticated installation-scoped reader; add explicit per-device identity/outcome records only against an owner-supplied authoritative adapter/receipt join. Cover unknown/missing IDs, replay, privacy, isolation, restart and explicit retention/failure semantics without treating transport ACK as playback.
2. Add journal assertions over the actual map-control approval service, configured catalog, admission and EARS-148 dispatcher with inert, isolated adapters; cover map changed after admission, missing/invalid/unavailable media and restart. Preserve witness protocol and guard all paths.
3. Run the authorized hermetic full CI equivalents in a private environment after reviewing all tests for live sends/audio/provider access. Record skips and real exit codes. Coordinate positive host/relay, SSH/alarm, physical and cost evidence with the named owners; retain the two production activation refusals.
4. Parent must obtain independent review of the exact candidate before any merge; this checkpoint is not a full acceptance handback.
