# EARS-145 — partial checkpoint, not an admission implementation

Status: **incomplete; not review-ready and not safe to wire to a source**. This
checkpoint implements only a full-event equality commitment helper and focused
vectors. There is no durable admission API or ledger. Nothing imports this helper
from a runtime route or enables an event source.

The helper parses the entire original byte input with the existing strict event
parser and canonicalizes all fields, including time and unknown extensions. The
caller must establish a trusted raw/detection classification; when marked as a
detection, the helper normalizes `data.source_event_id` but does **not** validate
causal consistency. It returns `sha256-normalized-json-v1` and a digest for
functional equality, not origin authentication. Do not acknowledge, deduplicate,
or dispatch using the helper alone.

Remaining mandatory work includes canonical-store atomic admission versus revision
approval, durable capacity accounting and backpressure, valid causal linkage and
quarantine, deadline and resolver closure, atomic decision and protected outbox,
default-deny policy, lifetime tombstones, and external continuity witness with
verified repair and rollback tests. No deployment, source compatibility or live
playback is established. See `docs/verification/ears-145.md` for the checkpoint.
