# Map controls (EARS-147)

`earshot_maps` is the adapter package for the canonical `earshot_notify` revision store. It changes no notification delivery or playback path. Each independently configured installation has one private database, one stable installation ID and one map name. The host is the first installation; it does not run or contact the standalone relay. A relay installation uses its own config and database. The existing unauthenticated seat server never carries map controls.

## Install and configure

Build and install the wheel from this checkout into a dedicated environment (`uv build --wheel`; `uv pip install --python <environment-python> dist/earshot_relay-*.whl`). The wheel contains both `earshot_notify` and `earshot_maps`. On the host, the installed package must be importable by the interpreter running `host/earshot.py`; `earshot map` fails closed if it is missing. Its package dependencies include FastAPI, MCP, cryptography and uvicorn. No standalone relay process is required. The relay uses the same installed package from its own environment.

Write an installation-local JSON config outside the repository:

```json
{
  "installation": "my-host",
  "map": "main",
  "database": "/private/earshot/maps/main.db",
  "public_key": "/private/earshot/maps/operator.pub",
  "principals": [
    {"name": "reader", "token_env": "EARSHOT_MAP_TOKEN_READER", "operations": ["active", "history", "reconcile"]},
    {"name": "agent", "token_env": "EARSHOT_MAP_TOKEN_AGENT", "operations": ["active", "history", "reconcile", "propose", "reject", "approve", "undo"]}
  ]
}
```

`installation` and `map` are URL path segments on every transport, so each must be 1–128 characters of `A-Z a-z 0-9 . _ -` starting with a letter or digit (no `/`, `%` or dot segments); anything else is refused at startup.

The listed environment variables must be provided at service startup as distinct, unpredictable bearer credentials of at least 32 characters. Config contains names, never token values. The Ed25519 **public** key is read at startup; the signer private key must be absent from the service and agent environments. For human credential management, store it in Bitwarden, folder DeLoSecrets; machine launchers can resolve `op://DeLoSecrets/...` through op-router. Protect the database, WAL/SHM, public key, config and backup paths as described in [revision-store contract](notify-revisions.md). This is process separation and access policy, not a sandbox against the same user arbitrarily reading another process's files or environment. A missing config, database, dependency, public key or token variable fails startup; no store is silently created or migrated.

For a new installation, run `earshot-map init --config <config> --submission-id <fresh-id> --author <operator> --reason <reason>` once from a protected setup environment. It exclusively creates revision 1 and refuses an existing database; an uncertain bootstrap outcome requires inspection of that exact path. This setup does not enable delivery. Subsequent service startups open and audit the existing store.

Host startup: `earshot map serve --config <config>` binds **127.0.0.1:8766** by default; change `--host` and `--port` only behind an appropriate authenticated transport. Host HTTP and streamable MCP are at that port. Relay startup: set `EARSHOT_MAP_CONFIG=<config>` in the standalone relay's process and run its normal `earshot-relay serve`. Map HTTP routes and four map MCP tools appear only with that config. Its existing relay bind and authentication settings are unchanged when this optional config is absent. The map route applies its own bearer policy; a relay owner token is not automatically a map token. To grant that credential map operations, put the desired credential value in a separate `EARSHOT_MAP_TOKEN_OWNER` environment variable in the relay process and set the map config principal's `token_env` to `EARSHOT_MAP_TOKEN_OWNER` with the desired operations. `token_env` must name an `EARSHOT_MAP_TOKEN_*` variable; naming `EARSHOT_RELAY_TOKEN` there is rejected at startup. Map-only credentials cannot use message/playback routes.

## Operations and entrances

All requests name `installation` and `map`; a configured service refuses any other scope without revealing whether it exists. The exact per-principal operations above are checked for **each** read and mutation. `active`, `history` and exact `reconcile` are read-only. `submit` accepts `propose`, `approve`, `reject` or `undo` and a fresh per-submission ID. The returned `applied`, `refused`, `not-applied` or `unknown` status is based on that submission's store evidence. `refused` means the request was invalid **and** no receipt holds that ID. A malformed request that reuses an existing ID never contradicts it: it returns that ID's durable receipt (with `request_error` naming what was wrong with this request and `request_operation` naming this request's operation; the receipt belongs to the original submission), or `unknown` while it is pending. Receipt evidence requires the caller's `reconcile` permission; without it the answer is `unknown`. The submit route checks that the bearer may submit in this scope before reading the body, and streams the body with a 1 MiB cap (413 above it). `unknown` is never a promise of failure or unchanged active rules. Never replay an unknown submission. Reconcile `GET /v1/maps/{installation}/{map}/submissions/{submission_id}`; pending, missing or unavailable outcomes remain unknown. An administrative fence through the store's separate trusted API can establish `not-applied` when it wins the writer lock; any later attempt uses a new submission ID and, for approve/undo, fresh operator approval.

HTTP:

- `GET /v1/maps/{installation}/{map}/active`
- `GET /v1/maps/{installation}/{map}/history`
- `GET /v1/maps/{installation}/{map}/submissions/{submission_id}`
- `POST /v1/maps/{installation}/{map}/submissions` with `{"submission_id":"...","operation":"propose|approve|reject|undo","intent":{...},"proof":null}` (proof is a signature string for approve/undo)

The exact intent fields and `changes_json` syntax are in [the store contract](notify-revisions.md). `changes_json` is a JSON **string**, with `put_rule`, `delete_rule`, `put_default` and `delete_default` changes. The API never generates submission IDs for callers; allocate and retain a unique one before sending. A proposal is not active. Select exactly named change IDs on approval; unselected changes remain inactive and the proposal is disposed. Rejection disposes the whole proposal. Undo writes a new approved revision copying an earlier approved snapshot.

CLI: `earshot map active|history|reconcile|submit --url <host-or-relay-url> --token-env <explicit-env-name> --installation <id> --map <name>`; use `--submission-id` for reconcile/submit, and `--operation`, `--intent-file` and optionally `--proof-file` for submit. The relay equivalent is `earshot-relay map ...`; `earshot-map ...` is the installed direct entrypoint. CLI defaults to the host loopback URL and requires an explicit token variable. Rejected calls print their result and exit 1. An `unknown` submission exits 3; that includes a submit whose response was lost or whose server answered 5xx after the request may have reached it. A success code whose body is not a receipt for this submission ID is also `unknown`. Its JSON carries the submission ID and the exact `earshot map reconcile ...` command to run. A connection that never opened is a definite error (exit 1, nothing sent).

MCP: `map_active`, `map_history`, `map_reconcile`, `map_submit` take installation and map arguments and forward to those same REST routes. Host and relay HTTP MCP forward the **request's bearer token**. `map_submit` on host, relay HTTP and both stdio servers returns `status: "unknown"` with reconcile guidance, not an error, when its response is lost, the service answers 5xx, or the answer is not a receipt for that submission ID. For host stdio use `earshot map mcp --url <url> --token-env <explicit-env-name>`; for relay stdio set `EARSHOT_API_URL`, `EARSHOT_API_TOKEN` and `EARSHOT_MAP_CONFIG`, then run `earshot-relay mcp`. Map-enabled relay stdio refuses an implicit fallback to `EARSHOT_RELAY_TOKEN`, including when `EARSHOT_API_TOKEN` is blank or `EARSHOT_API_TOKEN_FILE` is empty. Neither stdio path substitutes an owner credential. All MCP transports must be pointed at the selected installation's authenticated service; no seat route is involved.

## Operator consent

Authentication lets an agent submit commands but never creates approval. The operator separately inspects `active` and `history`, checks the proposed changes and selected IDs, and decides whether to approve or undo. In an operator-controlled process with the private Ed25519 key exposed only as `EARSHOT_MAP_SIGNING_KEY_PEM`, write the exact binding JSON and run:

`earshot-map issue --installation <id> --map <name> --binding-file <binding.json>`

The issuer displays the canonical payload and requires a terminal confirmation `APPROVE <displayed-digest>` before it prints the signature. It refuses noninteractive input. The agent may carry that signature in `proof` but has no signing endpoint or key in its process. Approval binding is `{"operation":"approve","submission_id":"...","base_revision":1,"proposal_revision":2,"approved_change_ids":["id"]}`; selected IDs are sorted for signing. Undo binding is `{"operation":"undo","submission_id":"...","base_revision":3,"restores_revision":1}`. The signed envelope also binds installation and map. The store checks that exact signature **under its writer transaction**, then performs active-base CAS and full-snapshot activation checks. A changed selection, submission, scope, base or restore target cannot reuse consent. Signature issuance is not the N3 conversational approval UX.

The current activation ports default to denial for every nonempty snapshot. Test fixtures can inject pass/fail providers, but real catalog/device availability remains EARS-149 work. No claim of nonempty live activation or actual playback follows from these controls. The host seat path retains its existing behavior and shared-channel exclusivity has not been bypassed.
