# EARS-145 checkpoint verification — INCOMPLETE

Base: `f0d17233a3b7dd6fba57b7889e1993ca6084ab15`. This is a partial
checkpoint, not a completed implementation or independent review. The exact
checkpoint SHA is available from `git log -1 --format=%H` on its branch; this
file intentionally does not claim its own commit hash.

## Acceptance coverage

1. **Partial:** commitment helper reuses strict full-byte parser. No admission
   API, transport/version classification or content-free classification wrapper.
2. **Partial:** canonical bytes and SHA-256 tag/digest cover full JSON, named
   UUIDs, exact Decimal values, keys and extensions. Tests cover representative
   vectors and mutations. Not stored durably and not exhaustively verified.
3. **Not implemented:** transactional pin, persisted inputs and provenance,
   capacity reservation, approval race and recovery.
4. **Not implemented:** atomic per-occurrence/install accounting or limit tests.
5. **Not implemented:** validated classification/causation, closure and races.
6. **Not implemented:** atomic decision/outbox, crash tests and terminal cleanup.
7. **Not implemented:** policy gate; no source is enabled.
8. **Not implemented:** persistent dedup/tombstones and conflict decisions.
9. **Not implemented:** independent continuity witness, rollback, repair/reset.
10. **Partial:** no runtime routes touched; test suite result below. Isolation,
    access-control, retention, repair and source-owner compatibility remain open.

## Checks

- `uv sync --locked --extra discovery`: exit 0, Python 3.12.10.
- `uv run --extra discovery pytest -q tests/notify/test_admission_commitment.py`:
  9 passed (after final focused test assertion update).
- `heavy uv run --extra discovery pytest -q`: exit 0, 1961 passed, 7 skipped,
  6 warnings in 214.20s. Ran before the final added fixed-digest assertion;
  only that assertion and documentation changed afterward. Skips: one private
  namespace harness and six optional Docker provider checks.
- `uv run python scripts/gen_openapi.py --check`: exit 0.
- Wheel: `uv build --wheel`, isolated `uv venv --python 3.12`,
  `uv pip install --no-deps`, and outside-tree import and version assertion:
  exit 0. Also imported `earshot_notify.admission_commitment`.
- No physical power-loss, actual source, deployment, provider or audio proof.

No independent spec or quality review has been performed. Parent must treat this
as a partial handoff, not a reviewed candidate; no push or landing authorized in
this phase. Concurrency with EARS-147 may require integrating disjoint changes
later. No existing core file or public `RevisionStore` API changed here.
