# Notification admission core (EARS-145 candidate)

This is an inert library, not an ingress, scheduler or delivery implementation.
No source is enabled and existing routes, alarms and playback are unchanged.
Before enabling each real source, its owner must verify upstream schemas and
producer payload/numeric bounds against `earshot.event.v1`; EARS-146 owns
transport authentication, media negotiation, streaming and length enforcement.

## Installation, trusted ports and data

Create the existing installation `RevisionStore` first, then explicitly call
`AdmissionStore.initialize(revisions, witness_path, ...)` once. It creates the
admission tables in that same SQLite database and refuses an existing witness or
existing admission tables. Normal reopen is `AdmissionStore(revisions, witness_path,
...)`; it never creates a missing database or witness. `admit` takes original bytes,
a trusted `kind` (`raw` or `detection`), bounded transport provenance and the
out-of-band version. The adapter must authenticate and classify its input and must
not put secrets in provenance. Detection references are validated against
`causationid`; invalid causal links are durably quarantined without sound.

The first admission holds SQLite's write lock also used by approval and pins the
active approved revision. In that same transaction, as its last step under the
lock, it samples the clock and stores an absolute deadline five seconds later, so
the deadline is durable exactly when the first input is (CONTRACTS §1, §5). A
stalled or crashed writer cannot move it later, and a restart needs no extra step:
the occurrence closes at its original deadline. If the commit itself stalls after
the sample, the window shrinks by that stall; it is never lengthened.
`arm(occurrence)` only recovers an occurrence written by an earlier release with no
deadline (`unarmed`); it is idempotent and does not change the pinned revision.
A committed deadline is never reset. Clock injection must be a
trusted, consistent nondecreasing wall clock across processes and restarts; forward
clock jumps can defeat elapsed-time guarantees and require operator clock controls.
`close` may run only after the deadline; all inputs durably received before the
close transaction are eligible, including arrivals after the deadline. The resolver
reads the pinned revision. The policy is disabled by default; injected trusted ports must explicitly
confirm source enablement, sound availability and the rate/coalescing decision.
Port calls happen under the write transaction and must be bounded, local,
side-effect-free and non-reentrant. A failure or non-boolean true fails closed.

`claim` changes a ready outbox item to `inflight` before returning protected
content. Cancelling a ready item records `cancelled`; cancelling an inflight item
records `unknown`, since the claimant may still start or complete an effect. The
first durable terminal outcome wins on retries, including late completion; no
automatic resend occurs. A real external-effect fence or reconciliation belongs to
EARS-148, not this fixture. The future effect owner must record `finish(...,
'unknown')` after an ambiguous effect. Terminal transitions remove protected
payload. A process lost after claim has an
uncertain outcome: explicitly reconcile it as unknown or cancel, not re-claim.
One commit records the decision and outbox together and deletes pending copies.
Nothing here sends audio or implements reconciliation with external providers.

## Error codes

`AdmissionError.code` is content-free:

- `invalid`, `unsupported`, `too_large`, `conflict`: definite input refusals.
- `backpressure`, `capacity_repair_required`: limits; do not acknowledge.
- `temporarily_unavailable`: transient storage or clock failure; retry the same bytes later.
- `continuity_unavailable`: witness or ledger mismatch; stop and repair, never retry blindly.
- `store_corrupt`: the SQLite file is physically damaged (header or any page, including admission tables) or fails the revision audit; returned by operations and by reopening, initializing or repairing the store. Stop and restore from a verified backup.
- `not_found`, `not_due`, `unarmed`, `not_ready`: lifecycle state for `close`, `arm` and `claim`.

## Bounds, privacy and retention

Each original event is at most 65,536 bytes; an occurrence retains at most 64
inputs and 4 MiB; each installation has at most 10,000 pending occurrences and
256 MiB pending input. The outbox has independent finite limits of 10,000 items
and 256 MiB; event tombstones have a finite cap of 1,000,000. Limit exhaustion
returns `backpressure` or `capacity_repair_required`; do not acknowledge a
transient failure or evict pending inputs, outbox entries or tombstones. Lifetime
ID commitments are tagged `sha256-normalized-json-v1` and cover the complete
validated original JSON value. Producer timestamps do not expire IDs. A different
content value or kind under an existing ID is a conflict.

Protect the database, WAL, shared-memory file, witness, lock file, filesystem
and backups with installation-level access controls. Pending originals include
transport provenance and are removed logically after decision; outbox payloads
include any speech and are removed logically only on terminal transition. Decisions
and lifetime tombstones retain bounded identifiers and coarse metadata, not speech
text. SQLite pages, WAL, snapshots and backups may retain deleted content: this is
**not secure erasure**. The code deliberately emits no body logs. Consumers must
also avoid logging inputs, callback arguments, exceptions with payload data or
outbox content.

## Continuity trust boundary and repair

The witness is a separately protected durable local file with a stable `.lock`
sidecar, on a filesystem supporting advisory `flock`, atomic rename, fsync and
SQLite WAL. It contains an installation-unique ID, generation and full admission
ledger digest, including pinned revision bodies. Every writer takes that lock and
the SQLite writer lock; the next marker is fsynced before database commit. This
conservative order can leave witness ahead after process death or an ambiguous
commit; restart refuses until verified repair. An older internally valid database
against a current witness, missing tables, tampering or marker corruption is
refused. This depends on all admission writers honoring the protocol, and witness
and DB isolation from unauthorized modification. It is not a MAC, origin proof,
or protection against an adversary who can alter both trusted components. If a
backup restores **both DB and witness to the same older state**, rollback cannot
be detected: retain the current witness separately or use an independently
maintained external continuity system.

Back up SQLite consistently with its WAL using the SQLite backup API, plus an
independently held current witness and external evidence of acknowledged events.
Never substitute an older witness for the current witness to make a restore pass.
On mismatch, stop ingestion and effects. `AdmissionStore.repair` accepts a trusted
`verify_repair(binding, evidence)` callback; it must authenticate explicit operator
approval and verify the exact installation, witness ID, observed generation,
ledger digest and completeness using independently retained evidence before
returning singleton `True`. The database alone cannot prove its own completeness.
The code checks SQLite integrity, foreign keys and revision audit, but cannot
independently validate the verifier's evidence. A refused or failed verifier does
not repair. A new installation is not a repair of the old identity: disable old
producers and explicitly acknowledge permanent loss of old dedup history before
creating a new store and witness; source owners must reconfigure producers.

Process-kill tests show SQLite transaction recovery, not hardware power-loss
proof. Test fixture availability and policy ports do not establish real source,
catalog, target or playback readiness.
