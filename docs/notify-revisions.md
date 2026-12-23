# Notification revision repository (unwired library)

`earshot_notify.store.RevisionStore` is a standard-library SQLite repository,
not an HTTP, CLI, MCP, catalog, device or delivery implementation. Each
installation must configure exactly one private local database path and a stable
installation identifier; use a local filesystem with working SQLite WAL locks,
protect the database and its WAL/SHM and backups, and never replace a live file.
The owner is responsible for directory permissions, backups, disk capacity and
exclusive path assignment. Sharing a file between installations is refused by the
metadata check. The API is not a security sandbox against a process that can
read arbitrary files or bypass the repository.

## Create/open and ports

`RevisionStore.create(path, installation, bootstrap_submission_id, author,
reason, **ports)` exclusively creates an empty revision 1. A pre-existing path
is never overwritten. A bootstrap error after file creation is reported unknown;
do not delete it or create another store blindly. Open the exact path with
`RevisionStore(path, installation, **ports)` and inspect/repair it. Connections
use WAL, `synchronous=FULL`, and writer transactions use `BEGIN IMMEDIATE`.
`history()` and `active()` audit a consistent read snapshot before returning JSON;
`active()` additionally calls `load_approved`. All reads and writes replay
history and fail with `Corrupt` and a repair diagnostic on inconsistency. Restore
only a verified complete backup including relevant WAL state; the repository
cannot detect an internally consistent rollback to an older backup.

Pass these trusted in-process keyword callbacks; the default for each is denial:

- `verify_consent(installation, binding, proof)`: return the singleton `True`
  only for explicit verified operator consent to the **entire** supplied binding.
  Approval binding contains operation, submission ID, current base, proposal and
  the sorted exact selected-ID set. Undo binding contains operation, submission
  ID, current base and restore revision. The caller must not use request origin,
  authentication alone, preview, silence or an agent's assertion as consent.
  Proof is not stored; the future EARS-147 transport and consent owner define
  how proof is obtained and verified. Consent callbacks must not mutate the
  binding or re-enter this store and should be bounded, as they run under its
  writer transaction.
- `sound_available(installation, sound_id)` and
  `device_available(installation, device_id)`: return singleton `True` only
  for known eligible entries. Anything else, including exceptions, refuses
  activation. These are checks on the **full** resulting snapshot, not just
  selected changes. They are fixture ports here, not real catalog/device
  integration. The future delivery path must recheck availability.

## One submission, one intent

Allocate an unpredictable unique submission ID per attempted mutation and store
it at the caller before execution. `reserve(id, intent_json)` binds it durably to
the complete operation and arguments excluding proof. Reservation is **not**
consent. Each JSON intent has the following exact keys:

```text
propose: operation, base_revision, changes_json, author, reason
approve: operation, base_revision, proposal_revision, approved_change_ids, author, reason
reject:  operation, proposal_revision, author, reason
undo:    operation, base_revision, restores_revision, author, reason
```

`changes_json` is the exact JSON string also passed to `propose`; use the same
string, not a second serialization. Reservation validates the closed operation
shape, positive SQLite-range revision numbers, bounded author/reason, valid
nonempty unique selected IDs and complete base-independent change syntax before
writing any receipt. Invalid input raises `ContractError` or `Refused` and is not
reserved; `reconcile` for an absent ID remains unknown. Execution still checks
base existence, active CAS, deletion existence, snapshot bounds and consent.
Each non-bootstrap intent is revalidated during audit, including pending and
not-applied receipts; invalid stored data raises `Corrupt`.

Submit once by calling respectively
`propose(id, base, changes_json, author, reason)`,
`approve(id, base, proposal, ids, author, reason, proof)`,
`reject(id, proposal, author, reason)`, or
`undo(id, base, target, author, reason, proof)`. Mismatched intent or an already
terminal ID is refused; never reuse an ID, including for an identical undo.
Explicit authorization is still required at each approval/undo and must be fresh
after a confirmed not-applied outcome.

Each successful mutation appends its immutable revision and receipt atomically;
approval/undo also atomically move the active pointer. An ordinary validation
refusal writes a terminal not-applied receipt, not a revision. A mutation with an
ambiguous storage/commit result raises `UnknownOutcome`: do not retry it.
`reconcile(id)` is read-only and returns applied with its revision, not-applied
with a reason, or unknown. Missing IDs and pending reservations are unknown;
absence cannot prove a writer won't still commit. An unavailable store also
returns unknown. Integrity failure raises `Corrupt`, never a definite outcome;
that includes a physically damaged or non-SQLite file (`SQLITE_CORRUPT`,
`SQLITE_NOTADB`), which is never reported as unknown.

If a reserved submission must be abandoned, `fence(id)` explicitly takes the
same immediate writer lock and closes a still-pending reservation as not-applied.
If a writer already holds that lock, fencing waits or reports unknown; if fencing
wins, a later writer cannot commit. `fence` never overwrites an applied receipt.
It is a state-changing administrative decision, not a read or an automatic retry.
Reconcile again after any ambiguous fence. If reservation itself was lost and
there is no durable reservation, reconciliation remains unknown; arrange a new
submission only after the owner has resolved that ambiguity and obtained fresh
consent where required.

The writer transaction provides a common serialization boundary for future
EARS-145 admission/pinning, but admission is not implemented or integrated here.
No Bloodbank events are published.
