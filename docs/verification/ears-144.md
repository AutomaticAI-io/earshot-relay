# EARS-144 candidate verification

- Base: `f6d65047900deee2d31e7a8c30509d3786eaa067`. Source-only candidate, no live bucket, seat, network audio, deployment, release or runtime entrance.
- `uv sync --locked --extra discovery`: passed.
- `uv run --extra discovery pytest -q tests/notify/test_catalog.py tests/notify/test_catalog_resolver.py tests/notify/test_catalog_failures.py`: 6 passed.
- Full development gate `heavy uv run --extra discovery pytest -q`: 1872 passed, 7 skipped, 6 warnings in 211.24s on the final test files. The skips require the private-network harness or opt-in Docker provider tests; warnings are existing fork deprecation warnings. The ordinary tests cover upload/message/drop/compat/alarm regressions.
- `uv build --wheel -o "$TMPDIR/ears144-wheel"`; install wheel `--no-deps` into an isolated venv, run outside checkout: all three list `available`, preview returns WAV bytes and Python's `wave` reads frames: chime 32044 bytes, deploy-whoosh 24044 bytes, school-bell 38444 bytes. No external runtime dependency in the catalog.
- Resolver port exercised against actual `earshot_notify.resolve`; EARS-143 store validation port absent from the base, so store integration remains unproved (EARS-149). EARS-148 owns delivery recheck; no seat playback or human hearing evidence.
- `audio-ear describe` not run because its model calls are metered and spending was not authorized. No perceptual evidence is claimed and no taste hold is implied.
