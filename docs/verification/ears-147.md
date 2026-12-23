# EARS-147 implementation checkpoint

Status: **partial, unwired, not ready for review or landing**. This is a development checkpoint, not acceptance evidence.

## Verified starting point

- 2026-12-23: `px --workspace 33god --board 9bf57a6a-98cc-47bf-bf8f-093cd09c061d show EARS-147 --json` exited 0. The ticket was In Progress, had only `lifecycle:triaged` and `agent:working`, had no assignee, and showed EARS-143 Done. Its triage comment is the acceptance contract.
- The host worktree `/home/delorenj/code/earshot/.worktrees/ears-147-map-controls` started clean at `ddb0a8ac63bc0c264ac295b7174fb4818147104b`.
- The relay worktree started clean at `f0d17233a3b7dd6fba57b7889e1993ca6084ab15`.
- `docs/notify-revisions.md` and `src/earshot_notify/store.py` define the existing store seam. Each mutation requires a fresh reserved submission; exact read-only reconciliation returns unknown for missing/pending reservations. `approve` and `undo` call the trusted consent verifier with the exact operation binding; activation defaults to denial without injected providers.
- `src/earshot_relay/mcp_server.py` already forwards request-local credentials for HTTP MCP via `current_token`, while stdio uses its configured REST client token. This is existing behavior only, not proof for the new map controls.
- The current seat server is not an authenticated map-control boundary. Do not wire map controls into its unauthenticated routes.

## Partial source and verification

- Added an unwired service around the revision store and Ed25519 consent primitives. The signer is a library primitive only: **there is no operator-only issuing process, custody enforcement, or explicit confirmation interface yet**. An agent able to access the signing key could mint consent. Do not deploy this code.
- `TMPDIR=/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch PYTHONPATH="$PWD/src" /home/delorenj/code/earshot-relay/.venv/bin/python -m pytest -q tests/notify/test_map_service_checkpoint.py` exited 0: **2 passed**. These in-process temporary-store tests are narrow, not the required entrance/operation matrix or independent review.
- Service currently assumes its injected access policy is trustworthy; no real principal policy or transport invokes it. Consent, error classifications and all security boundaries need independent review after completion.

## Remaining work

All EARS-147 acceptance criteria remain open: wire and harden the shared authenticated map service and independently configured installations; build an operator-only separately approved proof issuer; HTTP, CLI and both MCP transports for host and relay; exact submission reconciliation; cross-install isolation; full operation/entrance matrix and negative authorization/consent tests; response-loss and in-flight proofs; full regression suites, OpenAPI check and wheel installation proof. Review applicable repository instructions before implementation. Do not change EARS-143/144/145 internals or claim fixture activation proves catalog/device integration.

No production configuration, sends, playback, deployment or publication was performed. No full suites, OpenAPI check, wheel proof or independent review were run. This checkpoint is not an external dependency or an owner hold.
