# EARS-147 source candidate verification

Status: the final independent source review [PASS](ears-147-final-review.md) covers exact host candidate `395a1ded3c96cadee687282e7b492dcd59bf00de` and relay candidate `180357caabc1c8861516780cb50b2b5b921305d1`. The original independent review remains [BLOCKED](ears-147-independent-review.md) as historical evidence of the corrected AC2 documentation defect. The final reviewer confirmed the corrected startup path with a private relay process and authenticated map reads. Reviewed application source and tests were unchanged when this final report was copied and this status was updated. Source landing is tracked separately; this page does not claim deployment, playback, notification delivery enablement, service restart, credential provisioning or production permission change.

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

## Integrated repair checks (2026-12-23)

The earlier table records the original candidate checks. After the independent review, the repair changed the relay startup instruction to put the desired credential value in `EARSHOT_MAP_TOKEN_OWNER` and name that variable in the principal's `token_env`. The `EARSHOT_MAP_TOKEN_*` loader restriction remains in force. The reviewer's full host and relay stdio operation matrix is now `tests/notify/test_map_stdio_matrix.py`, with a repo-relative subprocess import path. The original BLOCKED review is preserved at the link above; these checks do not change its verdict.

The host worktree merged `6587ec42941f487e4b9634c66b41e548a964ee96` (its unrelated `deferred-work.md` edit). The relay worktree first merged `089deb088f89b64d4768f6a1f55561444b57070c` and retained its EARS-143 store hardening. While its suite ran, relay main advanced; the worktree also merged `d51d0cf811f654dcb4495665c01d95d250cdb9b7`, which added EARS-145 admission files without touching map controls. Neither merge conflicted. Commands below used `TMPDIR=/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch`; relay Python commands used `/home/delorenj/code/earshot-relay/.venv/bin/python` and an explicit candidate `PYTHONPATH`.

| Check after integration | Observed result | Scratch evidence |
| --- | --- | --- |
| Private fixture `python .../ears-147-repair-relay-startup-probe.py`, launching `python -m earshot_relay serve` with `EARSHOT_MAP_CONFIG` and `EARSHOT_MAP_TOKEN_OWNER` | Exit 0. Real loopback process returned active revision 1 and authenticated history 200; anonymous history 403. Child terminated. | `ears-147-repair-startup.log` and child `relay.log` |
| `python scripts/gen_openapi.py --check` | Exit 0. | Command output was empty. |
| `heavy python3 host/run_tests_isolated.py` | Exit 0, 259 run, 1 skipped. | `ears-147-repair-host-core.log` |
| `heavy python3 -m unittest host/hermes/test_earshot_say.py` | Exit 0, 21 passed. | `ears-147-repair-host-hermes.log` |
| `heavy python -m pytest -q --basetemp=<scratch>/ears-147-repair-full-pytest` with candidate `PYTHONPATH`, after EARS-143 integration | Exit 0, 1,984 passed, 7 skipped, 6 warnings. Includes the durable host and relay stdio matrix. | `ears-147-repair-full.log` |
| `heavy uv build --wheel --out-dir <scratch>/ears-147-repair-dist`; `uv pip install --target <scratch>/ears-147-repair-wheel --no-deps <wheel>`; import from host cwd | Exit 0 for each; installed wheel imports `earshot_maps`, `earshot_notify` and `earshot_relay`. Rebuilt because integrated main changed package bytes in the EARS-143 store. | Wheel and target under scratch. |
| `heavy python -m pytest -q --basetemp=<scratch>/ears-147-repair-latest-full-pytest` with candidate `PYTHONPATH`, after EARS-145 integration | Exit 0, 2,027 passed, 7 skipped, 10 warnings. Includes both stdio matrix cases. | `ears-147-repair-latest-full.log` |
| `python scripts/gen_openapi.py --check` after EARS-145 integration | Exit 0. | `ears-147-repair-latest-openapi.log` (empty on success) |
| Rebuild wheel into `<scratch>/ears-147-repair-latest-dist`, install into `<scratch>/ears-147-repair-latest-wheel`, import from host cwd | Exit 0 for build, install and import; latest wheel includes the EARS-145 admission package. | Wheel and target under scratch. |

All fixture credentials and databases were private; no real service was contacted or changed. The final independent review confirmed the repair with a PASS on the exact candidates above. Its report is preserved at [ears-147-final-review.md](ears-147-final-review.md).

An earlier full relay run found three legacy stdio mock failures because the optional map argument was passed in the unconfigured path. The old call shape was restored and a focused 25-test rerun passed. A second full run had two other failures after control characters were mistakenly written to its stdin; both passed alone. The two clean full runs above passed. Independent review inspected these candidates and returned PASS; the original test record remains implementation evidence, not self-approval.

## Post-landing independent review (2026-12-23)

An independent review of `52e044d` (acceptance and auth-boundary lens plus
adversarial probes, each finding independently re-verified) confirmed five
defects. All are fixed in the follow-up commit, with regression tests in
`tests/notify/test_map_review_repairs.py`; every test fails on `52e044d`:

1. **A lost submit response was reported as a plain failure.** The CLI printed
   only a `RemoteProtocolError` and exited 1, although reconcile showed the
   submission applied. Stdio and host MCP returned a generic `ToolError`. A
   possibly-sent submit, or a 5xx reply to one, is now `unknown`, with the
   submission ID and reconcile guidance; the CLI exits 3. A connection that never
   opened stays a definite error.
2. **The submit route buffered unbounded bodies before authenticating.** It read
   the whole body before the 1 MiB check and before authorization; 4 MiB was
   consumed under an invalid bearer. Scope authorization now runs before any
   body byte is read, `Content-Length` is checked, and the body is streamed with
   a hard cap.
3. **A malformed retry of an applied ID returned `refused`.** It now returns the
   ID's durable receipt, or `unknown` while pending. `refused` is reserved for
   IDs that no receipt holds; this uses the new read-only `RevisionStore.known`.
4. **A blank explicit stdio token fell back to the relay owner token.** A blank
   `EARSHOT_API_TOKEN` or empty `EARSHOT_API_TOKEN_FILE` with map config set fell
   back to `EARSHOT_RELAY_TOKEN`. It is now refused.
5. **Unroutable installation and map names were accepted.** Names such as
   `one/two` and `..` are now refused at config load; the grammar is documented.

Full relay suite: 2046 passed, 7 skipped. OpenAPI check and `git diff --check`
pass.

### Fix re-review, round two

An independent re-review of the first fix found four more gaps. All are fixed:

- **Relay MCP still reported errors for ambiguous submits.** Relay HTTP and stdio
  map tools now use the same ambiguity-aware transport as the host.
- **A receipt was attributed to the new request's operation.** The receipt is now
  reported without `operation`, and this request's operation is reported as
  `request_operation`.
- **Receipt disclosure bypassed the reconcile permission.** Without that
  permission the answer is now `unknown`.
- **Success responses without a valid receipt were trusted.** A success code
  with no valid receipt for the submission ID (`{}`, `[]` or a missing ID)
  printed success or crashed the CLI and MCP. Both now report `unknown`.

Tests are in `tests/notify/test_map_review_repairs.py` under round two. Full
relay suite: 2059 passed, 7 skipped.
