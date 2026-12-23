# EARS-143 implementation checkpoint — incomplete

This is **not** an acceptance report. The only implementation in this checkpoint
is `earshot_notify.changes.materialize`, a pure proposal materialization helper.
It has no persistence, activation or authorization and must not be treated as a
revision store. No runtime imports or routes were added.

## What was verified

All commands ran from the isolated relay worktree at
`/home/delorenj/code/earshot-relay/.worktrees/ears-143-revision-store`.

- `PYTHONPATH="$PWD/src" /home/delorenj/code/earshot-relay/.venv/bin/python -m pytest -q tests/notify/test_changes_checkpoint.py`: exit 0, 15 passed. Covers ordered selected materialization, unrelated defaults, replacement, append, delete, malformed/duplicate changes and selections, and exact numeric preservation. This is part of AC 2 and 9, not the complete criteria.
- `heavy env PYTHONPATH="$PWD/src" /home/delorenj/code/earshot-relay/.venv/bin/python -m pytest -q`: exit 0, 1881 passed, 7 skipped, 6 fork deprecation warnings. One test requires the private-network namespace harness; six provider compatibility tests require opt-in Docker. Neither was run.
- `PYTHONPATH="$PWD/src" /home/delorenj/code/earshot-relay/.venv/bin/python scripts/gen_openapi.py --check`: exit 0.
- `uv build --wheel --out-dir "$TMPDIR/ears-143-wheel"`, `uv venv "$TMPDIR/ears-143-wheel-venv"`, and `uv pip install --python "$TMPDIR/ears-143-wheel-venv/bin/python" --no-deps "$TMPDIR"/ears-143-wheel/*.whl`: exit 0; from scratch the installed interpreter imported `earshot_notify.changes` from the scratch wheel venv.
- Worktree import verified `earshot_notify.__file__` resolved to this worktree's `src/earshot_notify/__init__.py`, not the main checkout.

## Remaining work — all blocking

AC 1 and 3–8 are unimplemented: canonical installation-scoped SQLite store,
closed cross-record validation, immutable history, explicit trusted consent,
transactional CAS dispositions, activation checks, crash-safe exact-submission
reconciliation and process concurrency/isolation. AC 2 still needs a store
transaction and validation across proposal/base records; AC 9 still needs the
full closed vector, corruption, race, crash, restart and runtime-isolation tests.
No catalog or device adapters are provided or claimed.

The reconciliation protocol must fence a submission before declaring it
not-applied: the mere absence of a committed revision under a normal read does
not prove an in-flight writer cannot subsequently commit. Design and test that
protocol before exposing any mutation API. Independent review remains required.
