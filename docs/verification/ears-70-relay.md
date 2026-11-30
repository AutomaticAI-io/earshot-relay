# EARS-70 relay candidate verification

Base: `48540efafed6e93997908bc2957a9c8bf8b113ee` (`EARS-84: land independently reviewed relay pairing and agent kit`)
Candidate branch: `ears-70-nearby-adapter`
Scope: additive relay adapter and public docs only; Android UI is the separate worker's lane.

## Owned files

- `src/earshot_relay/discovery.py` — opt-in DNS-SD advertisement adapter and closed v1 candidate parser.
- `src/earshot_relay/cli.py` — additive `advertise` parser registration and non-reflecting invalid-argument message.
- `pyproject.toml`, `uv.lock` — optional `discovery = ["zeroconf>=0.148,<1"]` extra and lock entries.
- `tests/test_discovery.py`, `tests/test_discovery_trust.py` — wire, CLI, fake registrar, real serializer, and pairing-boundary fixtures.
- `scripts/test_relay_guarded.py` — reuses the existing strict guard and names the operational cases excluded from the broad fixture run.
- `docs/nearby-relays.md`, `docs/nearby-relays-v1-vectors.json`, `README.md` — public contract, hostile vectors, security boundary, and manual fallback.

## Contract evidence

`docs/nearby-relays-v1-vectors.json` was parsed with the extra-enabled scratch interpreter:

```text
vectors: earshot.discovery.v1.vectors _earshot._tcp.local. _earshot._tcp. cases 29
```

CLI smoke in the isolated environment confirmed `--help`, additive `agent-kit --help`, default off, `--no-enable`, and bounded exit 1 for an enabled invocation missing the explicit interface. No advertisement was opened during smoke.

## Guarded checks

Environment: clean `HOME`/`TMPDIR`, fixture AWS keys, `AWS_EC2_METADATA_DISABLED=true`, `NO_PROXY=*`, Python `-I -B`; the strict guard refuses external IP, unrelated loopback, DNS, subprocess and shell boundaries.

```text
extra-enabled target:
GUARD self-check: PASS
113 passed in 1.85s
GUARD denied attempts after self-check: 0; pytest exit: 0

pairing/control/agent-kit integration target:
GUARD self-check: PASS
312 passed in 21.15s
GUARD denied attempts after self-check: 0; pytest exit: 0

broad fixture-safe suite:
SAFE SUITE: operational cases explicitly deselected (not run); strict guard unchanged
GUARD self-check: PASS
915 passed, 100 deselected in 71.38s
GUARD denied attempts after self-check: 16; pytest exit: 0

repository environment without optional extra:
repo environment without extra: ModuleNotFoundError
GUARD self-check: PASS
101 passed, 1 skipped in 0.18s
SKIPPED: optional discovery extra not installed; fake registrar tests still run
GUARD denied attempts after self-check: 0; pytest exit: 0

py_compile: exit 0
git diff --check: exit 0
uv lock --check --offline (direct uv binary, isolated HOME, UV_NO_CONFIG=1): exit 0
```

The broad suite's 16 post-self-check guard refusals were expected negative-control attempts by unrelated fixture safety tests; pytest and the guard both exited 0. The 100 deselected operational/subprocess/media/closed-port cases are explicitly **not run** and are listed by exact test ID in `scripts/test_relay_guarded.py`; they are not counted as passes.

A separate `uv sync --locked --extra discovery --offline` proof into a fresh scratch environment failed only because the local cache lacked the unrelated `cfn-lint` wheel; the already provisioned scratch extra environment still reports `zeroconf 0.154.0`, and `uv lock --check` passed. Lint tools (`ruff`, `black`, `pyright`, `mypy`) are not installed in the scratch environment; no lint/typecheck result is claimed.

## Boundaries exercised

- Optional advertisement is default-off; `serve`, agent-kit and ordinary CLI do not import `zeroconf` or open sockets.
- Explicit `--enable`, endpoint, display name and local unicast interface are required for registration.
- TXT is exactly `v=1`, `endpoint=<canonical HTTPS origin>`, `caps=pairing.v1`; extra trust/private fields, malformed origins, control characters, wrong types and unknown versions are rejected.
- Registration fake proves exact SRV/TXT/address serialization, `allow_name_change=False`, unregister/close on normal exit, cancellation and backend faults.
- Real `zeroconf.ServiceInfo` serialization runs without opening sockets; the fixture prevents ifaddr's import-time `ldconfig` subprocess rather than relaxing the guard.
- Pairing fixtures prove a parsed candidate is not a locator, a forged origin is refused before a request, redirects are refused after only the independently trusted origin request, and workspace/device/channel/endpoint mismatches leave no enrollment.

Not claimed: live LAN multicast, Android selection UI, emulator/device playback, firewall/service changes, deployment, release, account behavior, or provider proof.
