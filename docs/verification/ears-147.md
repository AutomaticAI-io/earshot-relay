# EARS-147 source candidate verification

Status: implemented source candidates in the isolated host and relay worktrees. **Independent review and landing are pending.** No deploy, playback, notification delivery enablement, service restart, credential provisioning, production permission change, push or merge was performed.

`belsky-doctrine`: the host is the first installation, and the same adapter package serves any independently configured installation. Host and standalone relay each use their own EARS-143 revision store, explicit configuration, map identity, bearer policy and operator public key. No map route was added to the unauthenticated seat server. The `earshot_notify` core is unchanged. See [map-controls.md](../map-controls.md) and the host checkout's `host/MAP-CONTROLS.md` for startup, principal policy, consent and the process-boundary limitation.

## Acceptance matrix

| AC | Source and fixture evidence | Limit |
| --- | --- | --- |
| 1. Operations × entrances | `test_operation_matrix` runs host and relay × HTTP, HTTP MCP, CLI: rule/default puts and deletes, active/history, selective approval, exact reconcile, reject and undo; it compares revision state and meaningful fields. Unselected defaults remain inactive. | No live map activated. |
| 2. Independence | `test_host_cli_and_stdio_without_relay` starts only the host map app on a fixture-owned dynamic loopback port, using the host source when `EARSHOT_HOST_SOURCE` is set. Relay tests construct a standalone relay. `test_config_and_missing_store_fail_closed` checks absent config, credential and database. Built wheel installs and imports from host cwd. Seat routes are untouched. | No installation into a real profile. |
| 3. Auth | `test_http_and_http_mcp_credentials_do_not_cross_scope`, `test_stdio_process_credentials` and CLI checks cover missing, invalid, read-only and other-installation tokens on HTTP and both MCP transports. Per-principal read/mutate permissions are explicit; refusals leave stores unchanged and reveal no foreign history. | Fixture credentials only. |
| 4. Consent | `test_approval_evidence_refusal_through_http` covers absent, forged, altered, self-issued, stale and cross-install signatures. `test_operator_issuer_requires_separate_confirmation` checks interactive confirmation and verification. The matrix covers valid operator-signed agent approval/undo. | Real operator key custody and ceremony are not provisioned. |
| 5. Unknown outcomes | `test_unknown_reconciliation_and_intervening_revision` injects lost responses before/after commit, a pending reservation, exact read-only reconciliation, a later revision and explicit fence. `test_unavailable_reconciliation_is_unknown` checks unavailable receipt reads. | No blind replay or automatic fence. |
| 6. Two stores/activation | Tests open two real SQLite WAL stores under separate installations and adapters, including isolation, proposal materialization, subset exclusion, disposed proposal, stale approval CAS, rejection and undo. Injected sound providers pass and fail. | Real catalog/device providers and nonempty live activation are EARS-149 work. |
| 7. Regressions | Host core, host Hermes, relay suite, OpenAPI check and installed-wheel import checks are recorded below. Without config, existing relay routes and MCP tools are unchanged. | Physical device acceptance is outside this source-only task. |

## Commands and results

All private test roots and logs are under `/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch`. Test commands set `TMPDIR` and an explicit candidate `PYTHONPATH`; fixture HTTP servers use port 0 and discover their assigned loopback port. They have no live service fallback or ambient credentials.

| Check | Observed result | Scratch evidence |
| --- | --- | --- |
| `python -m pytest -q tests/notify/test_map_entrances.py tests/notify/test_map_service_checkpoint.py tests/notify/test_matrix.py tests/test_cli.py tests/test_contract.py` plus targeted device-beacon and compatibility OpenAPI tests, with `EARSHOT_HOST_SOURCE` set to this host worktree | 79 passed, exit 0 | `ears-147-focused.log`, `ears-147-focused.exit` |
| `heavy ... python3 host/run_tests_isolated.py` | 259 tests, one skip, exit 0 | `ears-147-host-core.log`, `.exit` |
| `heavy ... python3 -m unittest host/hermes/test_earshot_say.py` | 21 tests, exit 0 | `ears-147-host-hermes.log`, `.exit` |
| `python scripts/gen_openapi.py --check` | exit 0; optional map routes included in distributable spec | `ears-147-openapi.log` |
| `uv build --wheel`; `uv pip install --target --no-deps`; installed import from host cwd | exit 0 each | `ears-147-wheel-build.log`, `ears-147-wheel-install.log`, `ears-147-wheel-import.log` |
| `open-capture assess-pr` | non_visual, no capture suggested | coding report |
| Full relay regression before OpenAPI source/schema adjustment | 1,977 passed, 7 skipped, exit 0 | `ears-147-relay-full-clean.log` |
| Full relay regression on final source via `heavy ... python -m pytest -q` | 1,977 passed, 7 skipped, 6 warnings, exit 0 | `ears-147-relay-full-final.log`, `.exit` |

An earlier full relay run found three legacy stdio mock failures because the optional map argument was passed in the unconfigured path. The old call shape was restored and a focused 25-test rerun passed. A second full run had two other failures after control characters were mistakenly written to its stdin; both passed alone. The two clean full runs above passed. Independent review must inspect these candidates; this record is implementation evidence, not self-approval.
