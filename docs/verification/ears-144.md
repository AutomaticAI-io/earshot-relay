# EARS-144 candidate verification

- Base: `f6d65047900deee2d31e7a8c30509d3786eaa067`. Source-only candidate, no live bucket, seat, network audio, deployment, release or runtime entrance.
- `uv sync --locked --extra discovery`: passed.
- `uv run --extra discovery pytest -q tests/notify/test_catalog.py tests/notify/test_catalog_resolver.py tests/notify/test_catalog_failures.py`: 6 passed.
- Full development gate `heavy uv run --extra discovery pytest -q`: 1872 passed, 7 skipped, 6 warnings in 211.24s on candidate `5d13d014e906f5b3949bc111fed6034dede47e10`, before the RIFF padding repair below. The skips require the private-network harness or opt-in Docker provider tests; warnings are existing fork deprecation warnings. The ordinary tests cover upload/message/drop/compat/alarm regressions.
- `uv build --wheel -o "$TMPDIR/ears144-wheel"`; install wheel `--no-deps` into an isolated venv, run outside checkout: all three list `available`, preview returns WAV bytes and Python's `wave` reads frames: chime 32044 bytes, deploy-whoosh 24044 bytes, school-bell 38444 bytes. No external runtime dependency in the catalog.
- Resolver port exercised against actual `earshot_notify.resolve`; EARS-143 store validation port absent from the base, so store integration remains unproved (EARS-149). EARS-148 owns delivery recheck; no seat playback or human hearing evidence.
- `audio-ear describe` was not run before landing. It was run afterwards during the post-landing review; see below.

## Independent review repair: RIFF alignment

Independent reviewer reported one blocker against `5d13d014e906f5b3949bc111fed6034dede47e10`: real `Catalog.upload` accepted a 45-byte WAV with one 8-bit PCM frame but no RIFF alignment byte, while rejecting the correctly padded 46-byte version. The reviewer also reported otherwise passing focused notify (93 passed, 1 harness deselected), validation (69 passed), wheel-install and concurrent ID/collision/restart/isolation/corruption probes. These are reviewer-reported findings, not new runs by this worker.

The repair requires exactly one alignment byte for odd data chunk sizes, outside the declared data size but included in the full RIFF size; the pad value is not constrained. Even-sized data requires no pad. The bounded input limit still includes every byte. `tests/notify/test_catalog.py::test_riff_odd_pcm_padding_upload_and_preview` exercises actual catalog upload, preview, bool availability, restart and WAV frame consumption: missing pad with either RIFF size, RIFF size excluding pad, an extra byte and an inconsistent data length are rejected before publication; correctly padded data is accepted and its full bytes and digest are preserved. Before the repair the new test failed (`DID NOT RAISE MediaError`, exit 1); after repair:

- `uv run --extra discovery pytest -q tests/notify/test_catalog.py tests/notify/test_catalog_resolver.py tests/notify/test_catalog_failures.py`: **7 passed**, exit 0.
- `uv run --extra discovery pytest -q tests/notify`: **95 passed**, exit 0.

## Final candidate review and test gate

The parent reports independent approval of exact source candidate `a1077b21326bfd2e742ad4e8715a5477d7415617`: RIFF blocker resolved, frozen notify checks 94 passed with one harness deselected, 10 padded/even valid upload/restart/frame probes and 24 invalid rejection probes passed. This is the independent reviewer's reported evidence, not a new review by this worker. The parent reports running `heavy uv run --extra discovery pytest -q` in the candidate worktree: exit 0, **1873 passed, 7 skipped, 6 fork warnings in 201.57s**. This documentation-only update does not change the reviewed source. EARS-143 integration remains unproved, EARS-148 owns delivery-time checks, and no listening or seat playback is claimed.

On the reviewed source, `uv build --wheel -o "$TMPDIR/ears144-final-wheel"` and isolated `uv pip install --no-deps` succeeded (exit 0). Wheel SHA-256: `ea4b8868b81d5eff5a3efd2db12712b32c618dc3fc6818ab9b74c5b9e485fc40`. Running outside the checkout in that venv listed all three available and read every WAV frame, verifying SHA-256 and media type: chime 32044 bytes, deploy-whoosh 24044 bytes, school-bell 38444 bytes (exit 0). This is local artifact verification, not publication.

**Landing policy clarification:** The earlier statement that the task prohibited registry publication was incorrect: that was a conservative worker boundary, retracted by the parent for the existing normal main-push image CI. Main-push `image.yml` tests and may publish the GHCR `:edge` image; `ci.yml` tests and uses disposable containers. Neither workflow has a live runtime deployment step; `publish-mcp.yml` is manual only. Ordinary source landing may proceed without disabling workflows. No runtime deployment or manual package publication is performed in this work; CI image completion is a separate outcome, not inferred from a source push.

## Post-landing independent review (2026-12-23)

An independent review after landing checked each EARS-144 acceptance criterion and probed for bugs. It found three problems, all fixed in this commit:

1. **File descriptor leak (blocking).** `with sqlite3.connect(...)` only commits or rolls back; it never closes the connection. Under a 64-FD soft limit, repeated `preview('chime')` returned `unknown` at about call 70, and `gc.collect()` brought it back. `Catalog._connect` is now a context manager that wraps one transaction and always closes the connection. The regression `test_connections_are_closed_without_gc` runs 200 previews plus lists with GC disabled and checks the FD count stays flat. It failed before the fix and passes now.
2. **Lost listing metadata (blocking).** An invalid packaged asset (for example an oversized resource) was listed with an empty description, media type and digest. `MediaError` and storage errors now keep the metadata already read. The regression is `test_invalid_packaged_asset_keeps_listing_metadata`, which failed before the fix and passes now.
3. **Blind description not run (AC 1).** The audio-ear `describe` panel has now been run and recorded in `docs/notification-catalog.md`. `school-bell` does not read as a school bell, so a new-ID replacement is tracked as deferred work.

`uv run --extra discovery pytest -q tests/notify` gives 97 passed.
