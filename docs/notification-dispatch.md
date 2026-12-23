# Notification policy and dispatch core (EARS-148 shared candidate)

This is an explicit library, not an enabled worker, event source, host seat adapter,
or proof of playback. EARS-145 still pins the revision and stores the decision and
intent; never resolve the latest map at dispatch.

## Policy

An event service may add `"policy":"/private/policy.json"` and
`"catalog":"/private/catalog-directory"` together to its existing event config.
The catalog must already exist. Omission preserves the deny-all default. Invalid
config prevents startup, and unreadable/invalid policy at closure leaves the
occurrence pending (`temporarily_unavailable`), with no effect or silent enablement.
The paths and directory are installation-owned and access-controlled. Atomic file
replacement is recommended. Policy is read at closure, not pinned at admission.
Example (synthetic; no source is enabled by default):

```json
{"version":"notification-policy.v1","installation":"example","sources":{"urn:example:build":{"enabled":true,"burst":3,"window_seconds":60,"coalesce_seconds":5}}}
```

Each source URI is exact. Maximum 256 sources; policy file <=65536 bytes; each
entry requires all four fields. `burst` is an integer 1–1000, `window_seconds`
1–86400, `coalesce_seconds` 0–3600 (0 disables coalescing). Unknown sources are
disabled. The sliding burst window counts admitted matched/default **decisions**,
not successful playback; failed dispatch still consumes capacity. Coalescing uses
exact source, winning rule/default and action, not speech/body. The first decision
wins immediately; subsequent matching occurrences within its non-sliding window
are silent `coalesced` decisions. A suppression count is persisted on each
suppressed decision, and rate-limit decisions are `burst_limited`. Coalescing is
checked before burst limiting. The scan is linear in retained occurrence history;
this implementation has not established production throughput at the million-ID
limit. Source and group digests, timestamps and coarse counts are journal metadata,
not private message content.

The check runs inside EARS-145's SQLite writer transaction: the witnessed decision
is the policy history, so restarts and concurrent processes cannot reset the window
or race it. Clock must be consistent and nondecreasing across processes and restarts;
backwards time fails closure, and forward jumps affect the window. No timer is added.

## Dispatch boundary

`Dispatcher(store, catalog, seat_adapter=...)` accepts the existing `AdmissionStore`
and its installation's existing `Catalog`. It calls `claim` on the persisted outbox,
never re-resolves the revision, and reopens and validates the catalog bytes after
seat selection and immediately before invoking the adapter. Catalog missing,
corrupt or indeterminate states have distinct durable failure evidence. The adapter
gets the validated bytes, not a catalog path or latest ID. Public targets refuse
private speech unless `allow_public_speech=True` is explicitly configured by the
trusted installer; the same gate applies to explicit previews.

The trusted seat adapter's `prepare(action)` must be side-effect-free and return a
`Target(exclusive=True, public=<bool>, alarm_safe=<bool>)` only on actual current
owner-proven selection, eligibility, privacy and exclusive sink evidence. The
adapter owns its target reference, and `send(target, bytes, media_type, speech,
urgency)` must recheck mutable authorization/mute and address exactly that target.
It may return `refused` only when no effect occurred, `accepted` for transport
acceptance (not playback), or any other value for unknown. Any exception after
entering send is unknown. The core defaults to `seat_unavailable`; broadcast and
explicit devices are refused (no N4 identity/eligibility adapter is implemented).
Alarm is refused unless the adapter establishes existing siren, preemption, beta
limit and call semantics; setting a flag is not evidence that it does so.

Every dispatcher process for an installation must use the **same stable dispatch
lock path** and never call `AdmissionStore.claim` directly for live effects. The
lock covers recovery, claim, and send; after process death a fresh dispatcher records
all inflight intents `unknown` and deletes protected payload before a new claim.
A live claimant cannot be reclaimed by another conforming dispatcher. Recovery is
explicit `recover()` and also runs before each dispatch. First terminal result wins.
A transport acceptance is recorded as `completed` with `transport_accepted`
evidence only; it is neither client assertion, playback nor hearing. An interrupted
send is never replayed. If a witness/DB commit becomes ambiguous or loses
continuity, EARS-145 stops processing for independently verified repair.

Previews are explicitly requested, not durable notification intents: an interrupted
preview has an unknown outcome and is not retried automatically. No real local,
SSH, bucket or physical device adapter is supplied here; those remain separate
host integration and hardware evidence gates.
