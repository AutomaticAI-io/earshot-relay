# EARS-146 unfinished integration checkpoint

**Do not land or deploy.** The two event endpoints and CLI are now wired in source but acceptance is incomplete; this is a continuation checkpoint, not a reviewed candidate.

Base: relay `ecce8d28edc6f986923ec2c6a3eff1580625fe49`; host `395d0e7e06cd1734afa7e8c506254e886b383119`. Both worktrees began from freshly fetched `origin/main`, without importing concurrent shared-root changes.

The host map service exposes `/events` with its existing principal tokens and an explicit `event` operation. Relay exposes `/v1/events` behind its existing bearer principal. Both call one admission adapter, use exact source grants, require v1 media, bound body reads and use a configured per-installation revision database and admission witness. Source/rate decision ports remain the EARS-145 default deny; ingestion and decision are distinct. The CLI requires a trusted manifest path, emits retry identity before send and does not log the event body. No event delivery or scheduler is included. The adapters need further engineering and review before they are fit to land.

Verification executed against isolated worktree source, synthetic data and private stores:

- Guarded focused tests: 10 passed, including dynamic loopback servers, CLI module to host HTTP, owner authentication, relay scoped control authentication (in-process HTTP), durable admission/retry/conflict and streamed overrun, exit 0.
- Guarded EARS-147 map service/review focused tests: 20 passed, exit 0.
- Relay generated OpenAPI `--check`: exit 0.
- Full `tests/notify` strict guard attempt: timed out at 300 seconds with failures. Attribution rerun identified the initial multiprocessing failures as a guard bootstrap bug; after correcting that, 89 passed then one failed because this strict guard deliberately blocks the test's CLI subprocess. This is a harness incompatibility, **not a suite pass**; other cases remain unexecuted. No full relay, host isolated, installed-wheel or device gate completed.
- CLI capture assessment: non-visual; no screenshot.

Known gaps: both real doors need exhaustive framing, exact boundary, ambiguous length, unsupported transfer encoding, disconnect/incomplete and duplicate JSON/UTF-8 cases; host EARS-147 actual configured principal positive tests; scoped relay tests over real socket; restart, UUID aliases, capacity and store failure through each adapter; explicitly allowed resolver policy, separate host/relay independence, seat boundary; actual host entrypoint; installed wheel; full regression and OpenAPI generated/runtime comparison. Reconcile the owner’s ongoing admission and map fixes when they are committed; do not incorporate their uncommitted shared-root changes. The implementation has not received independent review and must not be presented as complete.
