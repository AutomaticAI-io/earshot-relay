# EARS-146 event ingress verification

Source candidate only; independent review is required before landing. No service, source or delivery was enabled.

Both endpoints use an installation-local AdmissionStore and exact authenticated-principal/source grants. Real uvicorn loopback fixtures exercised host map principals and relay owner and scoped control credentials, authenticated admission/retry, UUID case aliases, conflict, unavailable witness, capacity, unsupported version/media, malformed UTF-8 and duplicate keys, exact and over-limit bodies, chunked overrun, ambiguous and unsupported framing, and disconnected incomplete bodies. Each adapter reopened the persisted store for retry. A separate isolated fixture admitted the same ID independently in host and relay stores while the other app was stopped. The real host `main` notify dispatch was invoked against the HTTP fixture and reused the printed identity for retry. The policy port was tested both as default-deny and with an explicit fixture-only allowed policy; an outbox record is not delivery. Generated host OpenAPI was compared with the running host endpoint and relay generation checked.

## Execution evidence

Commands used clean synthetic environment, private scratch, loopback fixture listeners and network/process guards. Logs under the active profile scratch:

- Focused integration/map/matrix: `ears146-finalgate-0baWb1hC/result.log`: 81 passed, 1 subprocess case deselected, exit 0.
- Relay complete suite with inherited full-suite network/process fixture guard: `ears146-full-YFmolsih/result.log`: 2074 passed, 7 skipped, exit 0. Skips: 1 Hermes private-network case and 6 Docker provider-compatibility cases. The run began before the final test-only assertions were added; those assertions passed in the focused gate above. Guard: `ears146-full-YFmolsih/guard/sitecustomize.py` (adapted from committed EARS-84 guard for isolated worktree and map fixture children); boundary audit: `ears146-full-YFmolsih/boundaries.jsonl`.
- Strict-safe broad relay run: `ears146-broad2-dF9ryRV4/result.log`: 1952 passed, 101 deselected, exit 0; additionally ignored map entrance and stdio files and a subprocess isolation case. Counts overlap with the full run.
- Host service-free suite: `ears146-host2-McWN266M/result.log`: 270 run, 11 skipped (Redis/statekit), exit 0. This is source-only, not phone or playback proof.
- Relay OpenAPI generation check: `ears146-openapi2-FTaw6Ty1/result.log`, exit 0.
- Offline wheel build: `ears146-wheel5-wlEPr3cy/build.log`, exit 0; isolated no-dependency wheel installation and imports, with existing dependency site-packages appended: `ears146-install3-3uCDi57V/smoke.log`, exit 0. This is an import smoke, not a fully self-contained dependency installation. The later upstream EARS-164 installed-wheel starter check passed all four fresh/upgraded: `ears146-starters-xJLDGmXl/result.log`, exit 0.

Earlier attempts: strict subprocess-banning whole-suite harness failed at its blocked map CLI fixture (`ears146-broadattr-rFLg6nNQ/result.log`); full inherited guard was used instead. Initial packaging attempts lacked build/pip; offline `uv` build succeeded. Initial host `-I` invocation omitted the host path; rerun with explicit bootstrap passed.

No real provider, mobile device, audio playback, enabling or deployment was exercised. The independently protected admission DB, witness, WAL and backups retain sensitive content under the existing admission contract. Seat selection is not invoked by ingress or this inert admission core; no live seat adapter has been implemented or proven here. Independent review must verify seat boundary disposition and all remaining acceptance details, including packaging and skipped gates, before landing.
