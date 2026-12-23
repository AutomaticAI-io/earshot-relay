# EARS-147 implementation checkpoint

Status: **not implemented; not ready for review or landing**. This is a planning checkpoint, not a candidate implementation or acceptance evidence.

## Verified starting point

- 2026-12-23: `px --workspace 33god --board 9bf57a6a-98cc-47bf-bf8f-093cd09c061d show EARS-147 --json` exited 0. The ticket was In Progress, had only `lifecycle:triaged` and `agent:working`, had no assignee, and showed EARS-143 Done. Its triage comment is the acceptance contract.
- The host worktree `/home/delorenj/code/earshot/.worktrees/ears-147-map-controls` started clean at `ddb0a8ac63bc0c264ac295b7174fb4818147104b`.
- The relay worktree started clean at `f0d17233a3b7dd6fba57b7889e1993ca6084ab15`.
- `docs/notify-revisions.md` and `src/earshot_notify/store.py` define the existing store seam. Each mutation requires a fresh reserved submission; exact read-only reconciliation returns unknown for missing/pending reservations. `approve` and `undo` call the trusted consent verifier with the exact operation binding; activation defaults to denial without injected providers.
- `src/earshot_relay/mcp_server.py` already forwards request-local credentials for HTTP MCP via `current_token`, while stdio uses its configured REST client token. This is existing behavior only, not proof for the new map controls.
- The current seat server is not an authenticated map-control boundary. Do not wire map controls into its unauthenticated routes.

## Remaining work

All EARS-147 implementation and acceptance criteria remain open: shared authenticated map service and independently configured installations; concrete separately issued operator proof; HTTP, CLI and both MCP transports for host and relay; exact submission reconciliation; cross-install isolation; full operation/entrance matrix and negative authorization/consent tests; response-loss and in-flight proofs; full regression suites, OpenAPI check and wheel installation proof. Review the full linked baselines and any repository instructions before implementation. Do not change EARS-143/144/145 internals or claim fixture activation proves catalog/device integration.

No source implementation, production configuration, sends, playback, deployment or publication was performed. No tests, OpenAPI check, wheel proof or independent review were run. This checkpoint exists because the required implementation and verification could not be completed in this worker turn; it is not an external dependency or an owner hold.
