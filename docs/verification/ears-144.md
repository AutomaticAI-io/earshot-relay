# EARS-144 candidate verification

- Base: `f6d65047900deee2d31e7a8c30509d3786eaa067`. Source-only candidate, no live bucket, seat, network audio, deployment, release or runtime entrance.
- `uv sync --locked --extra discovery`: passed.
- `uv run --extra discovery pytest -q tests/notify/test_catalog.py tests/notify/test_catalog_resolver.py tests/notify/test_catalog_failures.py`: 6 passed.
- Full development gate `heavy uv run --extra discovery pytest -q`: 1872 passed, 7 skipped, 6 warnings in 211.24s on candidate `5d13d014e906f5b3949bc111fed6034dede47e10`, before the RIFF padding repair below. The skips require the private-network harness or opt-in Docker provider tests; warnings are existing fork deprecation warnings. The ordinary tests cover upload/message/drop/compat/alarm regressions.
- `uv build --wheel -o "$TMPDIR/ears144-wheel"`; install wheel `--no-deps` into an isolated venv, run outside checkout: all three list `available`, preview returns WAV bytes and Python's `wave` reads frames: chime 32044 bytes, deploy-whoosh 24044 bytes, school-bell 38444 bytes. No external runtime dependency in the catalog.
- Resolver port exercised against actual `earshot_notify.resolve`; EARS-143 store validation port absent from the base, so store integration remains unproved (EARS-149). EARS-148 owns delivery recheck; no seat playback or human hearing evidence.
- `audio-ear describe` not run because its model calls are metered and spending was not authorized. No perceptual evidence is claimed and no taste hold is implied.

## Independent review repair: RIFF alignment

Independent reviewer reported one blocker against `5d13d014e906f5b3949bc111fed6034dede47e10`: real `Catalog.upload` accepted a 45-byte WAV with one 8-bit PCM frame but no RIFF alignment byte, while rejecting the correctly padded 46-byte version. The reviewer also reported otherwise passing focused notify (93 passed, 1 harness deselected), validation (69 passed), wheel-install and concurrent ID/collision/restart/isolation/corruption probes. These are reviewer-reported findings, not new runs by this worker.

The repair requires exactly one alignment byte for odd data chunk sizes, outside the declared data size but included in the full RIFF size; the pad value is not constrained. Even-sized data requires no pad. The bounded input limit still includes every byte. `tests/notify/test_catalog.py::test_riff_odd_pcm_padding_upload_and_preview` exercises actual catalog upload, preview, bool availability, restart and WAV frame consumption: missing pad with either RIFF size, RIFF size excluding pad, an extra byte and an inconsistent data length are rejected before publication; correctly padded data is accepted and its full bytes and digest are preserved. Before the repair the new test failed (`DID NOT RAISE MediaError`, exit 1); after repair:

- `uv run --extra discovery pytest -q tests/notify/test_catalog.py tests/notify/test_catalog_resolver.py tests/notify/test_catalog_failures.py`: **7 passed**, exit 0.
- `uv run --extra discovery pytest -q tests/notify`: **95 passed**, exit 0.

The prior full gate and wheel evidence above are not asserted as rerun on the repaired revision. Parent owns the merged full gate and arranges independent rereview of the repaired exact SHA.
