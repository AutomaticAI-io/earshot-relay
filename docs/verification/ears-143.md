# EARS-143 verification — reviewed source and integration

Scope: isolated, unwired `earshot_notify` library and private SQLite fixtures.
No HTTP/CLI/MCP route, runtime import, deployment, catalog, device, Bloodbank
publication or delivery integration is claimed. The consumer/trust contract is
in `docs/notify-revisions.md`.

## Acceptance evidence

1. **Store:** `test_vector_rejection_partial_approval_undo_and_restart` and
   `test_isolation_and_not_earlier_undo`; bootstrap and cross-record invariants
   are replayed on open and reads by `RevisionStore._audit`. SQLite WAL and
   IMMEDIATE transactions are exercised by the process tests below.
2. **Proposals:** `test_changes_checkpoint.py` exercises closed changes,
   uniqueness, replacement, append, absent delete, target matching, selection
   and exact decimal values. `test_unrelated_rules_and_defaults_remain` exercises
   materialization in the transactional store.
3. **Approval:** `test_vector_rejection_partial_approval_undo_and_restart`,
   `test_invalid_selection_is_definite_refusal`, `test_consent_fails_closed`,
   `test_absent_selection_never_means_all`,
   `test_reserved_intent_cannot_be_substituted`, and
   `test_stale_reject_uses_original_base_and_disposition_once`.
4. **Rejection:** vector and stale rejection tests above, plus
   `test_real_process_approve_reject_race`.
5. **Undo:** vector, `test_isolation_and_not_earlier_undo`,
   `test_real_process_approval_undo_cas_race` and
   `test_real_process_two_undo_cas_race`.
6. **Activation:** `test_full_snapshot_activation_fails_closed` and
   `test_undo_checks_full_restored_snapshot`; ports are fixtures only.
7. **Atomicity/restart/isolation:** real spawned-process approve/reject,
   approval/undo and undo/undo races; `test_real_inflight_reader_and_fence`;
   `test_process_crash_before_and_after_commit`; restart in vector and crash
   tests; `test_cross_record_corruption_fails_closed`; separate-installation
   test. EARS-145 pinning is not implemented: only a common SQLite transaction
   boundary is available for future integration.
8. **Reconciliation:** `test_fencing_never_reexecutes_and_exact_attribution`,
   `test_reserved_intent_cannot_be_substituted`,
   `test_unavailable_store_reconcile_is_unknown`, `test_fence_refuses_while_writer_inflight`,
   `test_real_inflight_reader_and_fence`, `test_lost_commit_response_reconciles_exact_revision`
   and both crash points. Read-only lookup never treats absence or pending as
   not-applied; explicit `fence` serializes against writers.
9. **Vectors/regressions:** closed revision sequence in the vector test uses the
   documented build rule and compares the approved result to `vectors.json`;
   rejected 3, partial 5 and undo 6 are checked. No sample event is used here;
   existing event tests explicitly account for its missing required subject and
   correlation ID. Corrupt pointer, snapshot, variant, version, receipt and
   intent are tested. `test_subprocess_runtime_import_isolation` checks all
   `earshot_notify` submodules remain absent after runtime imports.

## Commands and results

CWD for all commands unless noted:
`/home/delorenj/code/earshot-relay/.worktrees/ears-143-revision-store`.
The shared root virtualenv was used with `PYTHONPATH="$PWD/src"`; an earlier
import-path probe confirmed the package came from this worktree.

- `PYTHONPATH="$PWD/src" /home/delorenj/code/earshot-relay/.venv/bin/python -m pytest -q tests/notify`: exit 0, 138 passed.
- `heavy env PYTHONPATH="$PWD/src" /home/delorenj/code/earshot-relay/.venv/bin/python -m pytest -q`: exit 0, 1916 passed, 7 skipped, 6 fork deprecation warnings, 206.09s. One private-network namespace harness test and six opt-in Docker provider tests skipped; Docker/service changes were out of scope.
- `PYTHONPATH="$PWD/src" /home/delorenj/code/earshot-relay/.venv/bin/python scripts/gen_openapi.py --check`: exit 0.
- `uv build --wheel --out-dir "$TMPDIR/ears-143-final-wheel"`, `uv venv "$TMPDIR/ears-143-final-venv"`, `uv pip install --python "$TMPDIR/ears-143-final-venv/bin/python" --no-deps "$TMPDIR"/ears-143-final-wheel/*.whl`, then from `$TMPDIR` import `earshot_notify.store`: exit 0; import resolved to the scratch venv installed wheel.
- `git diff --check`: exit 0.

## Independent-review repair

Review of `d072e18` found malformed/incomplete/extra-field commands could be
reserved. Shared closed intent validation now runs before reservation writes and
on audit of every non-bootstrap receipt. `test_reserve_rejects_malformed_intent_without_receipt`
checks missing and extra fields, booleans, revision bounds, empty/duplicate/bad
IDs, malformed nested JSON, mismatched/duplicate changes, invalid variants and
more than 1000 rule puts; it queries SQLite for receipt absence and reopens the
store. `test_reserve_accepts_closed_intent_without_dynamic_base_checks` verifies
valid pending intents including unknown bases and absent deletions are accepted;
those checks remain at execution. `test_invalid_stored_intent_fails_audit_for_every_receipt_status`
covers corrupt pending, not-applied and applied intents on read and reopen.
`test_callback_cannot_change_caller_selection_after_consent` covers a separate
mutable caller-list issue fixed during repair.

From the worktree CWD above, on the repaired source:

- `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/src" /home/delorenj/code/earshot-relay/.venv/bin/python -m pytest -p no:cacheprovider -q tests/notify`: exit 0, 165 passed.
- `heavy env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/src" /home/delorenj/code/earshot-relay/.venv/bin/python -m pytest -p no:cacheprovider -q`: exit 0, 1943 passed, 7 skipped, 6 fork deprecation warnings, 208.47s. Skips are the same private-network harness and opt-in Docker provider tests described above.
- `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/src" /home/delorenj/code/earshot-relay/.venv/bin/python scripts/gen_openapi.py --check && git diff --check`: exit 0.
- Built with `uv build --wheel --out-dir "$TMPDIR/ears-143-repair-wheel"`, installed without dependencies into `$TMPDIR/ears-143-repair-venv`, and imported `earshot_notify.store` from `$TMPDIR`: exit 0; the import came from the installed scratch wheel.

## Independent verdict and integrated candidate

Independent review of exact `4d3b012174b5102e3c7da72225452d0346cf5080`
returned **PASS, no blocking findings**; the verbatim report is
`docs/verification/ears-143-independent-review.md`. The parent separately
reported its full relay run on that exact candidate: exit 0, 1943 passed,
7 skipped, 6 warnings in 206.17s. That is parent-reported evidence, not the
independent reviewer's own full-suite run.

Fetched `origin/main` at `5d6f8fcf04a27ec8981feba0039fe453b8071634` and
merged it without conflicts in the isolated worktree, producing merge commit
`7079187c7bd48912cff3bc9abc0f76deafd765b0`. Its delta from `4d3b012` is
EARS-144 catalog, media, assets, generator, tests and documentation only. The
reviewed EARS-143 executable and test paths have zero diff from `4d3b012`.
The combined tree was checked in the worktree CWD above:

- `heavy env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/src" /home/delorenj/code/earshot-relay/.venv/bin/python -m pytest -p no:cacheprovider -q`: exit 0, **1950 passed, 7 skipped, 6 fork warnings in 214.43s**. Skips: one private-network harness and six opt-in Docker provider tests.
- `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/src" /home/delorenj/code/earshot-relay/.venv/bin/python scripts/gen_openapi.py --check` and `git diff --check 4d3b012174b5102e3c7da72225452d0346cf5080 HEAD`: exit 0.
- Worktree Python imported `earshot_notify.store`, `.catalog` and `.media` from this worktree's `src` paths: exit 0.
- `uv build --wheel --out-dir "$TMPDIR/ears-143-integrated-wheel"`, `uv venv "$TMPDIR/ears-143-integrated-venv"`, and `uv pip install --python "$TMPDIR/ears-143-integrated-venv/bin/python" --no-deps "$TMPDIR"/ears-143-integrated-wheel/*.whl` followed by importing all three modules from `$TMPDIR`: exit 0; all imported from the scratch installed wheel.

## Final integration confirmation

The parent merged latest EARS-144 `e9c81ef7926a664c185a10b296575f86a2e8acde`
into the ticket worktree, yielding `f2ad52f811849e5e77161fa8754587e0d5cd9da1`.
Independent narrow integration review returned **PASS** on that exact combined
commit; the verbatim report is `docs/verification/ears-143-integration-review.md`.
The parent reports notify suite **174 passed** and OpenAPI check exit 0 for the
same source. The reviewer independently ran 64 focused tests successfully.

Worker verification at that exact combined source, from the worktree CWD above:

- `heavy env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/src" /home/delorenj/code/earshot-relay/.venv/bin/python -m pytest -p no:cacheprovider -q`: exit 0, **1952 passed, 7 skipped, 6 fork warnings, 206.17s**. Skips remain one private-network harness test and six opt-in Docker provider tests.
- `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/src" /home/delorenj/code/earshot-relay/.venv/bin/python scripts/gen_openapi.py --check`: exit 0.
- `git diff --check 4d3b012174b5102e3c7da72225452d0346cf5080 HEAD`: exit 0. Explicit EARS-143 executable/test paths match `4d3b012`; EARS-144 catalog paths match `e9c81ef`.

Catalog and store imports together do not prove live catalog/device integration,
deployment, provider Docker behavior, physical power-loss behavior, or
private-network behavior.

## Post-landing independent review (2026-12-23)

An independent review of `f0d1723` against the nine triage criteria (acceptance
lens plus adversarial probes) found no acceptance gaps. It confirmed no
file-descriptor growth over 1000 history/reconcile calls with gc disabled. It
did confirm three defects, fixed in the follow-up commit:

1. A physically damaged or non-SQLite file failed in connection setup, before
   `_audit` could translate the error. So `history()` and reopening raised a raw
   `sqlite3.DatabaseError`, and `reconcile()` returned `unknown` instead of
   `Corrupt` (AC 7/8). `_connection` now maps `SQLITE_CORRUPT`/`SQLITE_NOTADB`
   to `Corrupt`.
2. A `bytes` path was accepted, durably bootstrapped, then failed with
   `TypeError` on the post-commit reopen. Paths are now normalised with
   `os.fsdecode`.
3. Reusing the bootstrap submission ID for a mutation raised `TypeError` while
   parsing its null intent, instead of `Refused('submission_already_terminal')`.

Regression tests `test_physically_damaged_file_is_corrupt_not_unknown`,
`test_bytes_path_creates_and_reopens` and
`test_bootstrap_submission_id_reuse_is_definite_refusal` fail on `f0d1723` and
pass on the fix. The notify suite passed with 177 tests.
