# EARS-91 protected device receipts — candidate verification

Status: source candidate for independent spec/security and quality review, **not
landed, released, deployed or accepted as all-client delivery**. Parent owns
landing and all ticket writes. AC5 remains open pending EARS-73's real CLI proof.

## Scope and provenance

- Relay base: `30e6ed6eccd3565defc442b4baa6dfea07d2dbff` (`origin/main`, freshly fetched).
- Relay branch/worktree: `ears-91-protected-receipts`,
  `/home/delorenj/code/earshot-relay/.worktrees/ears-91-protected-receipts`.
- Earshot base: `dba9ecb81238d4d5f7a62c7daf9c60e45a48b48e` (`origin/main`, freshly fetched).
- Earshot branch/worktree: `ears-91-receipt-contract`,
  `/home/delorenj/code/earshot/.worktrees/ears-91-receipt-contract`.
- Both are worker-owned `wt` worktrees; shared mains and EARS-73 files untouched.
  Latest relay main already contains pairing validation/full-suite repairs via
  EARS-84; this work does not duplicate or modify those pairing implementations.

Implementation: separate closed, 8192-byte `device-beacon.v1` report/disconnect
routes; exact enrolled identity, workspace, origin/route and channel proof;
SQLite-transactional durable event identity/progress/tombstones; all five phases;
additive generation-explicit `paired_reports` on authorized message reads; real
HTTPS `DeviceBeaconClient.prepare/post/report/disconnect` API. Legacy aggregate
receipt and one-shot test semantics stay separate. Exact wire details live in
`docs/device-pairing.md`; the marked block is byte-identical in Earshot `SPEC.md`.

## Executed development checks (not frozen final-candidate claims)

- First focused run: exit 1; one test used an incomplete `Control.issue` fixture
  call. Fixed its explicit alarm/expiry parameters; not a product regression.
- Focused strict run: **exit 0, 331 passed in 56.86s**, including ordinary receipts,
  recovery, existing pairing and pairing regressions. One guard denial was the
  deliberate offline post-teardown attempt. Run root:
  `/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears91-targets2-qY6cYXQ5`.
- Expanded TLS/validation/scoped probe: exit 1, 3 failed / 11 passed / 265
  deselected. Three newly authored scoped tests called a nonexistent helper;
  corrected to actual asynchronous `Relay.send_text` and tuple `Control.resolve`.
  Corrected scoped-only rerun: **exit 0, 3 passed**, other cases deliberately
  unexecuted in that narrow run. No test failure is presented as acceptance.
- OpenAPI regenerated from the real app. Whitespace check exit 0. Marked contract
  block equality exit 0; content SHA256:
  `31c4384907e886d0dac9527b764b95b77e2a05bae5cab6635c3a8165d33b6a22`.

The frozen-source result table below supersedes these development runs. There is
no standalone configured linter in `pyproject.toml` or CI; AST syntax + Git
whitespace checks are the applicable local static checks, not an invented lint pass.

## Frozen source execution results

Tested source checkpoint: `c1b56bceff2e95ad959b3535eef1b6c6c6aab375`,
from a `git archive` at
`/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears91-frozen-c1b56bc-QRyL8aRl/tree`.
The final evidence-only commit contains no `src`, `tests`, `scripts` or OpenAPI
changes beyond this checkpoint. Reproduce that invariant with
`git diff c1b56bceff2e95ad959b3535eef1b6c6c6aab375 <final> -- src tests scripts openapi.yaml`.
A SHA256 comparison of archived/current `device_beacons.py` agreed:
`4126ea63dfab7473018093c6288713c827b387a675c9cd05145d811461c7e498`.

| Frozen gate | Exit | Observed result |
|---|---|---|
| Full documented default suite, explicit `tests`, no selector | **0** | **1293 passed, 7 skipped in 190.97s**, zero deselected |
| Strict ordinary receipt/recovery + existing pairing/regressions | **0** | **338 passed in 64.21s**, zero deselected |
| Generated OpenAPI `--check` under full guard | **0** | Committed generated contract equals real app |
| AST syntax under full guard | **0** | **73 Python files parsed**; no configured standalone linter |
| Git whitespace, relay base..source checkpoint | **0** | No changed-path whitespace finding |
| Marked relay/Earshot wire-contract equality | **0** | SHA256 `31c4384907e886d0dac9527b764b95b77e2a05bae5cab6635c3a8165d33b6a22` |

The full run used the committed runner exactly as documented above, a **420s**
outer timeout and **240s** diagnostic traceback. It finished normally. The strict
run used a **240s** outer timeout and the existing 45s diagnostic traceback; no
hang or timeout exit occurred. Each gate's actual `.exit` was read along with its
output, not inferred from the shell wrapper/background notification. The focused
338 are included in the full suite, not additional distinct passing tests.

Built-in skips are exactly six opt-in Docker SeaweedFS/Garage provider cases
(`tests/test_providers.py` lines 167/185/196, two each) and one private-network
namespace hook (`tests/test_hermes_hook.py:192`). No exclusions were added. The
strict guard reports three denied attempts after its five self-checks: the three
TLS terminal variants deliberately attempt a post after their owned fixture
listener is torn down; they assert that refusal, not live fallback. All five full
runner self-checks passed before application import.

Raw per-run outputs remain privately in that run root (`full-suite.txt/.exit`,
`strict.txt/.exit`, `openapi.txt/.exit`, `syntax.txt/.exit`, `boundaries.jsonl`).
They are **not committed**. The retained in-repo report and exact commands/counts
are the durable verification evidence; no raw token, handoff, TLS key, outbox or
SQLite file is copied into Git. Final source/state verification also checks both
pushed branch heads against remote and preserves shared main unchanged.

## Reproduce the final source gate

Use an existing dependency environment read-only. This worker provisioned only
its own scratch venv using `UV_PROJECT_ENVIRONMENT=... uv sync --locked --extra
discovery`; no shared `.venv` was synced. Tested interpreter:
`/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears91-deps/venv/bin/python`
(CPython 3.12.10). Set `CANDIDATE` to the handed-back relay SHA.

```sh
PY=/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears91-deps/venv/bin/python
VENV_BIN=$(dirname "$PY")
SCRATCH=/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch
RUN=$(mktemp -d "$SCRATCH/ears91-reproduce-XXXXXXXX")
mkdir -m 700 "$RUN/tree" "$RUN/home" "$RUN/hermes" "$RUN/tmp" "$RUN/cache"
git archive "$CANDIDATE" | tar -x -C "$RUN/tree"
# Full default suite, zero selectors. Root GIT_DIR allows the inspected legacy
# fixture's read-only `git archive 4206b81 src tests`, nothing is checked out.
heavy env -i PATH="$VENV_BIN:/usr/bin:/bin" LC_CTYPE=C.UTF-8 \
  HOME="$RUN/home" HERMES_HOME="$RUN/hermes" TMPDIR="$RUN/tmp" XDG_CACHE_HOME="$RUN/cache" \
  GIT_DIR=/home/delorenj/code/earshot-relay/.git \
  AWS_ACCESS_KEY_ID=fixture AWS_SECRET_ACCESS_KEY=fixture-secret \
  AWS_EC2_METADATA_DISABLED=true NO_PROXY='*' \
  timeout 420 "$PY" -I -B "$RUN/tree/scripts/verify_device_beacons.py" --run-root "$RUN" --mode full
```

Use the identical environment/runner with `--mode openapi` and `--mode syntax`
for the committed generated OpenAPI equality and AST gates. Each full pytest run
needs a fresh run root/basetemp. The runner explicitly loads the byte-preserved
EARS-84 guard before application imports; it also installs it as `sitecustomize`
for the inspected fixture subprocesses because `-I` ignores `PYTHONPATH` in the
parent. The guard denies external IP/DNS, datagrams, arbitrary processes/shell
and unrelated loopback. Only run-owned dynamically bound listeners, inspected
fixture command shapes and local media tools are permitted. Its five denial
self-checks run before imports. The retained guard is Python-level containment,
not an OS sandbox; the unchanged reviewed curl example's endpoint is verified
against a run-owned listener before launch.

For strict receipt/pairing regression verification (no subprocess allowance):

```sh
env -i PATH=/usr/bin:/bin LC_CTYPE=C.UTF-8 HOME="$RUN/home" HERMES_HOME="$RUN/hermes" \
  TMPDIR="$RUN/tmp" XDG_CACHE_HOME="$RUN/cache" \
  AWS_ACCESS_KEY_ID=fixture AWS_SECRET_ACCESS_KEY=fixture-secret \
  AWS_EC2_METADATA_DISABLED=true NO_PROXY='*' timeout 240 \
  "$PY" -I -B "$RUN/tree/scripts/test_agent_kit_guarded.py" --repo "$RUN/tree" \
  --basetemp "$RUN/tmp/strict-pytest" \
  tests/test_device_beacons.py tests/test_device_beacon_recovery.py \
  tests/test_pairing.py tests/test_pairing_regressions.py
```

No real secrets, live providers, audio, lock/suspend/logout, deployment, live
service restart or IAM work is used. All generated TLS keys, handoffs, SQLite
stores and outboxes stay inside private disposable scratch. Raw fixtures/logs
that can contain credential-like values are not committed.

## Acceptance boundaries and next owner commands

- AC1–4: implemented with regression coverage; final frozen counts below govern
  verification, not this status sentence. TLS fixtures use a generated private CA,
  hostname validation, real HTTPX/uvicorn route and real SQLite; no provider read
  or acoustic claim. Multi-connection concurrency exercises shared SQLite state,
  not a claimed multi-host deployment trial.
- AC5: **NOT PASSED.** EARS-73 owner must wire its actual CLI/outbox to this stable
  API and attach disposable-relay results: accepted phases, exact retry, relay and
  client offline/restart recovery, post-revoke refusal, no shared-token downgrade,
  and playback progressing while receipt endpoint stalls. Do not close EARS-91
  from reference-client fixtures. The Linux worker's files were not edited.
- Android beta adoption: parent PM must identify/create the separately tracked
  follow-up (no board writes by this worker). Scope: protected enrollment-bound
  ordinary receipt outbox, generation-preserving retry/restart/disconnect and
  nonblocking playback; no shared-token downgrade. Not implemented here.
  macOS/Windows remain EARS-85; iOS remains EARS-74.
- AC6: marked contract blocks are identical; parent must obtain independent
  **exact-final-candidate** spec/security and quality reviews in both repos and
  decide landing. No reviews, merge, deployment or ticket closure are asserted.
- Not exercised: Python 3.11/3.13 matrix, Docker smoke/compat client installations,
  optional live provider IAM, Android/device, production ingress or human hearing.
  Built-in suite skips and exclusions must be reported in the actual gate table.

The next executable verification command is the full frozen recipe above after
`CANDIDATE` is the source checkpoint; do not test mutable/shared worker trees.
