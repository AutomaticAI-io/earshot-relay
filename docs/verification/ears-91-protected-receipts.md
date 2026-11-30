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

## Initial frozen source execution results (superseded by review repair)

These were the original implementation gates. Independent review subsequently
found F1/Q1 and Q2 despite these passes; they are not acceptance of the repaired
candidate. See the review-repair record below for current provenance/results.

Tested source checkpoint: `c1b56bceff2e95ad959b3535eef1b6c6c6aab375`,
from a `git archive` at
`/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears91-frozen-c1b56bc-QRyL8aRl/tree`.
The original reviewed evidence-only head `15d52cb9f1fd422a9d204d87ee42107d04dd157c`
contained no `src`, `tests`, `scripts` or OpenAPI changes beyond that checkpoint.
Reproduce the historical invariant with
`git diff c1b56bceff2e95ad959b3535eef1b6c6c6aab375 15d52cb9f1fd422a9d204d87ee42107d04dd157c -- src tests scripts openapi.yaml`.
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
  tests/test_device_beacon_review.py tests/test_pairing.py tests/test_pairing_regressions.py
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

## Independent review findings and repair

Reviews requested changes on relay `15d52cb9f1fd422a9d204d87ee42107d04dd157c`
and Earshot `5e6d0ff62d432c1c5a2035b9a7983e8a36fbd9b0`. This section is a
sanitized resolution record, not reviewer reapproval. Both original bases and
worker-owned worktrees above remain unchanged; neither candidate may land until
independent spec/security and quality reviewers reapprove the new exact heads.

### Reproduce the reviewed failures first

Fresh archives of relay base and reviewed candidate were tested under the
inspected strict runner before repairs, with clean private HOME/HERMES_HOME/
TMPDIR/cache, dummy credentials and no operational process/network fallback.
Run: `/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears91-review-repro-osMZA6Ky`.
The unmodified reviewer probes were copied into that run; their SHA256 values:

- `test_startup_regression.py`: `4e2fbc19df8a0eb0f8b475cef4993cc35175e6434ed83e55127dd5b00a53253f`.
- `test_legacy_compat.py`: `28d71641d2432663e3ffad71659355d487c5dab023e42ff12443e6a33b4fbe60`.
- `test_quality_adversarial.py`: `c4e17c42e284423e5fe8465f4832fecdbe64eb507313f1d7f21246e293a5a403`.

| Gate | Actual exit/result |
|---|---|
| Base startup + real CLI/legacy HTTP probes | **0; 5 passed in 2.40s** |
| Reviewed candidate, identical startup + CLI probes | **1; 5 failed in 1.89s**, uncaught canonical-origin error |
| Reviewed candidate, complete quality adversarial probes | **1; 4 failed, 22 passed in 5.98s**; three startup variants and gzip memory bound |

Q2 reproduced an **8176-byte gzip** body expanding to **8,388,608 bytes**;
actual client peak traced Python allocation was **22,460,303 bytes** before
refusal. No decoder/HTTP mocking was used. All three invocations had zero
post-self-check boundary denials. Raw outputs, keys and fixtures remain private.

### F1 / Q1 resolution: isolate optional protected-origin requirements

Previously accepted public URLs with paths, uppercase hosts or explicit `:443`
made eager `DeviceBeacons -> Pairing.origin` raise before unrelated relay startup.
`Relay` now checks the unchanged strict `origin()` before initializing the
optional component. An origin refusal leaves `device_beacons=None`: report and
disconnect return generic no-store `403`, no journal is initialized, no signed
origin is rewritten. Ordinary control initialization and canonical-origin
receipt journal failures are not silently swallowed. Pairing origin validation,
key proof and live authorization are unchanged.

`tests/test_device_beacon_review.py` exercises actual `main(['serve'])` config/
Relay/app creation (only the listening server loop suppressed), health, owner
status, legacy finished beacons/receipts and both protected-route refusals for
all three URL variants, using both a pristine control-only DB and an existing
pairing-schema DB. It checks schema identity and continued strict pairing refusal.

### Q2 resolution: reject encoding before raw acknowledgment reads

The reference client requests `Accept-Encoding: identity` for both report and
disconnect. It accepts only absent `Content-Encoding` or one case-insensitive
`identity` value, refusing other/empty/repeated/combined values on headers before
body iteration. It reads `iter_raw(chunk_size=1024)` with an 8192-byte total cap;
no HTTPX decompressor is entered. Invalid acknowledgments cannot remove outbox
events. Existing in-process transport fixtures now return real unread byte
streams instead of preconsumed responses, preserving raw-stream semantics.

Real private TLS regressions cover the 8 MiB zip bomb on report **and** disconnect,
encoding-only stalled bodies proving refusal before any body read, identity/
absent/case variants, exact 8192-byte acceptance and 8193-byte refusal under
length-delimited **and** chunked framing for both APIs. Request headers are
checked for identity encoding and no Authorization. Shared relay/Earshot contract
blocks and generated OpenAPI describe this wire behavior and optional startup.
Current marked contract SHA256:
`1395b2ac26636d6fa5ac01fdc8c0fca1b2766e1703560e894c2d8a4044810156`.

### Repair development gates (not exact committed-source acceptance)

First new-regression run: **exit 1; 2 failed, 44 passed**. The two additional
trailing-slash fixture variants assumed the config parser retained `/`; the
existing parser strips it. Removed those invalid noncanonical test assumptions;
no product workaround was made. Corrected snapshot gate: **exit 0; 57 passed in
7.73s**, including all new regressions, recovery tests and real-app OpenAPI
regeneration; zero post-self-check guard denials. Zip-bomb peaks were **97,467**
bytes (report) and **95,222** bytes (disconnect). Snapshot:
`/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears91-repair-dev2-ENOwqUTU`.

### Repaired frozen candidate verification

Frozen relay source: `897c8c7725a553daa3c7ed964997fc34fb22dccf`.
Frozen matching Earshot contract: `474453e0ae4f1772ff3dcb71ed9c576d17fb9005`.
Final evidence commits change only verification prose. The following invariant
must hold against the final handback heads:

```sh
git diff --exit-code 897c8c7725a553daa3c7ed964997fc34fb22dccf <relay-final> -- src tests scripts openapi.yaml docs/device-pairing.md
git -C /home/delorenj/code/earshot/.worktrees/ears-91-receipt-contract diff --exit-code 474453e0ae4f1772ff3dcb71ed9c576d17fb9005 <earshot-final> -- SPEC.md
```

| Repaired frozen gate | Actual exit/result |
|---|---|
| Full documented default suite, explicit `tests`, no selector | **0; 1331 passed, 7 built-in skips in 191.39s**, zero deselected |
| Strict receipt/recovery/review + existing pairing/regressions | **0; 376 passed in 67.96s**, zero deselected |
| Unmodified reviewer startup, CLI, complete quality + independent spec/security probes | **0; 45 passed in 20.80s**, zero deselected |
| Actual base-produced SQLite/enrollment/one-shot seed | **0; 1 passed in 2.49s** |
| Repaired candidate reopens that actual base DB | **0; 1 passed in 1.37s**; enrollment/legacy/one-shot preserved, ordinary report accepted, disconnect scoped, integrity `ok` |
| Generated OpenAPI `--check` | **0**; generated real-app contract equals committed document |
| AST syntax | **0; 74 Python files**, no standalone linter configured |
| Frozen archive blob identity and marked contract equality | **0**; symlink target bytes verified, contract hash above |

The independent quality gzip probe now measures **93,916 peak traced bytes**
(previous exact candidate **22,460,303**) for the identical 8176-byte/8 MiB payload.
The 38 new committed regression cases are included in both full and strict gates.
Strict, independent and development totals overlap and are **not additive**.
Seven full-suite skips remain exactly the six opt-in Docker provider cases and
one private-network namespace hook above; no test exclusions were introduced.

Each frozen gate used fresh run-owned private directories and the unchanged
inspected guards, fake credentials, no proxy or live destinations. Full/strict
used `heavy`, 420s/240s outer timeouts and their existing 240s/45s diagnostic
tracebacks. Reviewer probes used 180s, upgrade phases 90s, OpenAPI/syntax 90s.
All completed normally; actual exit files and outputs were read. Strict recorded
three intentional offline-after-listener-teardown denials; independent probes and
both upgrade phases recorded zero denials after five passing guard self-checks.
The full guard/process allowlist was not widened. No source, key or fixture
material from another worker's checkout was modified.

Private evidence roots (raw logs/SQLite/TLS/outboxes are **not committed**):

- Full/OpenAPI/syntax: `/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears91-repair-full-897c8c7-lgoUNocm`.
- Strict: `/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears91-repair-strict-897c8c7-ZIVNTBQw`.
- Unmodified reviewer probes: `/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears91-repair-probes-897c8c7-6ipAJcGl`.
- Base-to-candidate upgrade: `/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears91-repair-upgrade-897c8c7-w337jCLW`.
- Archive identity: `ears91-review-repro-osMZA6Ky/repair-archive-identity.json`.
  All **202** relay blobs verified in each full/strict/probe archive, **201**
  reviewed-candidate blobs, **194** base blobs, **631** Earshot contract blobs.

Reviewer `test_independent_spec_security.py` SHA256:
`3451fed89c48be2e0cd8dfcf34a896e8e4e1f278945b1c7e2e4a0d7de86b567c`.
Reviewer `test_exact_upgrade.py` SHA256:
`5bfeee9f98efc6686bae6a867dee77af40a323cbb4f497dec509581aa0ddff6e`.
The other three unchanged reviewer probe hashes are recorded above. To repeat
that extra gate, copy the inspected original probes into a new private `RUN`
(with a `proof` subdirectory required by the spec probe), archive the final
candidate into `RUN/tree`, and use the same strict environment recipe with:

```sh
# $PROBES is the private directory containing the four inspected reviewer files.
# Use the exact env -i recipe above and a NEW basetemp; do not run them unguarded.
"$PY" -I -B "$RUN/tree/scripts/test_agent_kit_guarded.py" --repo "$RUN/tree" \
  --basetemp "$RUN/tmp/reviewer-pytest" -s \
  "$PROBES/test_startup_regression.py" "$PROBES/test_legacy_compat.py" \
  "$PROBES/test_quality_adversarial.py" "$PROBES/test_independent_spec_security.py"
```

The next executable command is the full/strict frozen recipe above with the
handed-back candidate, or archive both final heads for independent re-review.
Worker-owned reruns of reviewer probes are **not independent reapproval**.
Actual EARS-73 CLI AC5 and parent-named Android adoption remain open independently
of these repairs; no EARS-73 files, ticket state, live services or IAM were changed.

### Concurrent main advance and final integration boundary

Relay `origin/main` advanced during the frozen gates from the recorded base to
`784c99c727f57a5382104280923df74e3ddee035` (EARS-86 pairing validation and its
review evidence). A read-only `git merge-tree --write-tree` check against the
repaired candidate exits **0**, without conflicts; it does not move either
branch or qualify the combined tree. No rebase, merge or landing was performed.
The source/test results above qualify the exact handed-back candidate on its
recorded base, **not** the as-yet untested integration with newer main. Parent
owns integration, invalidated combined-tree checks and independent exact-head
reapproval before landing. Earshot remote main remains at its recorded base.
