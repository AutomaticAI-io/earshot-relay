# EARS-145 candidate verification

Base: `f0d17233a3b7dd6fba57b7889e1993ca6084ab15`; partial checkpoint:
`db1aec68c33a62183dbe834e115ac1c96432277b`; implementation candidate:
`4b721e4d4025989b5416b84cc21620ade7fa2c1f`. Merged current main
`089deb088f89b64d4768f6a1f55561444b57070c` into tested integration checkpoint
`32445078fd69885bb43b065d5de492ccc6c705e8`. The subsequent documentation-only
integration record was `7726bea0a64f5af81c1f27e5cb921f70ad2d97ec`; the repair
below changes code and tests. The independent re-review passed exact source
candidate `4ff15d9522e65ff12a26b5bb0aacc4dcb2363187`; see the durable
[review record](ears-145-review.md). No deployment, real source, provider effect
or sound was performed.

## Independent review and repair (author verification)

Independent review **BLOCK / FAIL** on `7726bea0a64f5af81c1f27e5cb921f70ad2d97ec`
identified three reproducible defects: inflight cancellation falsely reporting
`cancelled`, first-arrival deadline sampled before durable commit, and recursive
canonicalization failing on parser-valid deep extensions. The original report is
`/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears-145-independent-review.md`.
A compact durable record of the original BLOCK and independent PASS is in
[ears-145-review.md](ears-145-review.md). The independent PASS covered exact
`4ff15d9522e65ff12a26b5bb0aacc4dcb2363187`: notify suite 220 passed with four
warnings, OpenAPI check passed, and four independent fixture probes passed.

- `test_inflight_cancel_is_unknown_with_paused_claimant_and_restart` demonstrates
  a fixture effect can still happen after cancel, while the durable result remains
  `unknown` on late completion and restart; ready cancellation is separately tested.
- `test_delayed_commit_and_arming_never_shorten_window` uses separate processes,
  barriers, and 5.2-second pauses at four commit/arm points. Immediate close
  refuses and post-commit detection remains eligible. Restart and three arm-crash
  boundaries exercise unarmed, committed, and ambiguous witness/DB states.
  Clock correctness depends on the trusted time assumption in the runbook.
- `test_deep_parser_valid_extension_admitted_and_replayed` exercises a 700-level
  extension through the actual admission API, numeric equivalent retry, malformed
  and oversized controls. Unexpected commitment failures are content-free.
- `heavy uv run --extra discovery pytest -q tests/notify`: 220 passed, 4 warnings,
  exit 0, 43.98s. `heavy uv run --extra discovery pytest -q`: 1998 passed,
  7 skipped, 10 warnings, exit 0, 257.41s. Skips and warning classes are as below.
  `uv run python scripts/gen_openapi.py --check`: exit 0.

## Acceptance map

1. `admission.py` uses strict `parse_event` over original bytes and returns
   content-free invalid, unsupported and too-large classifications; see
   `test_permanent_classification_is_content_free_and_never_mutates_on_invalid`.
   Authentication, negotiation and streaming are EARS-146.
2. `admission_commitment.py`, `test_admission_commitment.py`: full JSON, including
   time/extensions, UUID normalization, exact numeric equivalents, hard-coded
   canonical bytes/digest, ordering and changed content. `test_pin_restart...`
   exercises durable retry and conflict.
3. `test_approval_admission_cross_process_lock_order` pauses real concurrent
   processes at the SQLite transaction boundary in both commit orders; restart,
   input, provenance, deadline and revision pin are exercised in
   `test_pin_restart_retry_conflict_and_backdated_event`.
4. `test_actual_event_and_occurrence_limits` admits 64 events of 65,536 bytes
   each and refuses both event and occurrence overflow; real installation limits
   of 10,000 occurrences and 256 MiB are tested at and beyond the cap using
   bulk-inserted synthetic validated input fixtures followed by a real admission.
   `test_real_multiprocess_same_id_and_capacity_race` tests competing capacity
   reservations at a reduced test cap. Outbox and tombstone capacity tests use
   reduced limits. No claim of production load/performance measurement.
5. `test_arrival_orders_ranking_late_and_unknown_terminal`,
   `test_missing_origin_quarantine_and_default_policy`, and
   `test_closure_serializes_racing_late_admission`: linked detections, selected
   event speech, post-deadline/pre-closure input, quarantine, missing raw, late
   arrivals and process-serialized closure. Existing resolver tests cover further
   ordering, defaults and ranking.
6. `test_process_death_atomic_decision_outbox` kills separate processes before
   witness, before DB commit and after commit, checks pending/decision/outbox as
   a unit, and refuses ambiguous witness/DB state. Unknown and cancellation tests
   show deletion and no repeat claim after reopening. Process termination does not
   prove physical power-loss durability.
7. `test_missing_origin_quarantine_and_default_policy` exercises default-deny;
   `test_policy_rate_refusal_no_outbox_and_missing_speech` covers injected rate
   refusal and no speech fallback. Ports are fixtures, not real policy/catalog.
8. Restart retry, changed-content conflict, late and old producer-time cases are
   in `test_admission_store.py`; tombstone capacity refuses a new input without
   mutation. Entries are not pruned by time.
9. `test_rollback_corruption_and_explicit_verified_repair` restores an older
   internally consistent SQLite backup against the current witness, tests marker
   corruption and positive/negative repair callbacks. The external verification
   callback is trusted: actual independent evidence and operator authorization
   remain installation responsibilities. `docs/notify-admission.md` documents
   simultaneous DB+witness rollback blindness, backup and reset boundaries.
10. Independent fixture installations are tested; content-free error checks and
    retention/security documentation exist. No runtime wiring or existing core
    file was changed. Real producer compatibility is an owner gate before enablement.

## Executed checks

Integration checkpoint `32445078fd69885bb43b065d5de492ccc6c705e8`:
`heavy uv run --extra discovery pytest -q tests/notify` returned 208 passed,
4 fork-deprecation warnings, exit 0 in 19.69s; `uv run python
scripts/gen_openapi.py --check` returned exit 0. The integration tree matches
`git merge-tree --write-tree` of the prior candidate and main; imported revision
store files equal main and owned admission code/tests equal the prior candidate.
The full suite below predates this merge and is not a combined-tree full gate.

- `uv sync --locked --extra discovery`: exit 0 (Python 3.12.10).
- `heavy uv run --extra discovery pytest -q`: 1982 passed, 7 skipped, 10 warnings,
  exit 0, 238.90s. One later test-only policy/speech case was added and its owning
  file rerun; unused imports were removed from admission.py afterward. The rerun
  `uv run --extra discovery pytest -q tests/notify/test_admission_store.py`
  returned 7 passed. Skips: private-network harness (1), optional Docker provider
  checks (6). Warnings are fork deprecations (4 from admission fixture, 6 from
  existing wake tests).
- `uv run python scripts/gen_openapi.py --check`: exit 0.
- CI-style wheel: `uv build --wheel`, create Python 3.12 venv, `uv pip install
  --no-deps`, outside-tree import/version assertion and `import
  earshot_notify.admission`: exit 0.
- Test suite's existing `tests/conftest.py` replaces `TMPDIR` with its private
  user-cache test root by default, rather than the parent shell's scratch root.
  Fixtures were disposable, but this is not a claim they ran under original
  `$TMPDIR`.

The witness hashes all retained admission rows on each write: bounded storage does
not imply throughput. No NFR-02 production performance, source compatibility,
physical storage fault, real policy, live catalog, dispatch or hearing claim.

## Post-landing independent review (2026-12-23)

An independent review of `d51d0cf` (acceptance lens plus adversarial probes,
each finding independently re-verified) confirmed two blocking defects. Both are
fixed in the follow-up commit:

1. **The deadline was not stored with the first admission.** The first
   transaction committed `deadline=0` and a second transaction armed it. A
   stalled writer moved the deadline later (committed at 100, armed at 200,
   deadline 205). A crash before arming left the occurrence unable to close until
   someone called `arm` explicitly. This violated CONTRACTS §1/§5 and AC 3/5. The
   deadline is now sampled last under the write lock and committed with the first
   admission. `arm` only recovers legacy unarmed rows.
2. **Physical database corruption was reported as `temporarily_unavailable`.**
   It is now `store_corrupt` (AC 4/8/9). The error codes are documented in
   `docs/notify-admission.md`.

Regression tests in `tests/notify/test_admission_review_repairs.py` fail on
`d51d0cf` and pass on the fix. Notify suite: 250 passed. Full relay suite:
2046 passed, 7 skipped.

### Fix re-review, round two

An independent re-review of the fix found two places where corruption was
still not classified as `store_corrupt`:

- A damaged admission-table page surfaced inside the `_verify` audit as
  `continuity_unavailable`.
- Reopening a damaged store leaked a raw `Corrupt`.

Both are fixed, along with the `initialize` and `repair` boundaries. Tests:
`test_damaged_admission_table_page_is_store_corrupt` and
`test_reopening_a_damaged_store_is_store_corrupt`. Full relay suite: 2059
passed, 7 skipped.
