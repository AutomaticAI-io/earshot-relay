# EARS-86 pairing validation candidate

**Ready for parent independent review; not pushed, landed, deployed, or board-mutated.**

- Repository/worktree: `/home/delorenj/code/earshot-relay/.worktrees/ears-86-pairing-validation`.
- Branch: `ears-86-pairing-validation`.
- Base: `30e6ed6eccd3565defc442b4baa6dfea07d2dbff`.
- **Tested code commit: `08bc20562000a70561d2942fe92d139d839f699d`.**
- The later evidence checkpoint adds only this directory. The final handoff pins
  that commit separately; executable source, tests, scripts, dependencies and
  generated OpenAPI must remain identical to the code commit above.
- Parent supplied the completed live Plane read: In Progress, triaged, no holds,
  review labels or restrictions. This worker did not read or write the board.

## Change and acceptance coverage

The neighboring level is **every public pairing request**, not a special-case
`OverflowError` catch (pillar `belsky-doctrine`). `pairing_api.validate_request`
uses `request_schema(action)` for all six endpoints, enforcing closed object
shape, required fields, `const`, string `type`, full-string `pattern` and `enum`
before dispatch can construct a Pairing object or open SQLite. No new dependency,
general schema platform or protocol field was added. Wrong field types, including
positive/negative out-of-range integers and booleans, receive the existing generic
403 `pairing_refused`, with no ERROR record.

Speaker send/result/report now use `Pairing.require_device(device, enrollment)`
in the existing worker dispatch. It performs only read queries against the exact
active device/enrollment pair and revocation tombstone. Unknown device, unknown
enrollment, mismatched pair and absent pairing schema refuse before
`BEGIN IMMEDIATE`; no schema initialization or write SQL occurs. The shared
`_device_row` lookup is repeated inside each operation's existing transaction.
Signature, request ID, live Control binding and other operation checks remain
transaction-authoritative. Send's final permission check and provider PUT still
serialize with revoke; its durable at-most-one attempt behavior is unchanged.

`tests/test_pairing_validation.py` adds **369 cases**:

- Every required field of all six endpoints: huge positive/negative integers,
  ordinary integer, boolean, float, null, array and object; patched DB connection
  is never called and no ERROR log is emitted.
- Every pattern-constrained field: empty, wrong alphabet, leading space and
  trailing newline; constants/enums, missing/extra fields and non-object roots.
- Runtime schema-source linkage by changing the published version constraint.
- All three speaker endpoints: unknown/unenrolled device, unknown enrollment,
  mismatched pair, and normalized SQLite precheck failure.
- All six endpoints on an uninitialized pairing schema: no write lock or DDL.
- Every speaker endpoint after a successful precheck: revoke, enrollment change
  and signing-key change; the transaction refuses without another provider write
  or report insert. Tests use the actual API and existing crypto, not mocked
  authorization outcomes.

Owned application/test/documentation paths:

1. `src/earshot_relay/pairing_api.py`
2. `src/earshot_relay/pairing.py`
3. `tests/test_pairing_validation.py`
4. `docs/device-pairing.md`
5. `docs/verification/ears-86/` (durable evidence only)

No existing test, guard, dependency, generated OpenAPI, discovery, EARS-91,
provisioner, plugin, other branch or other worktree was modified.

## Actual results

All exact-candidate checks ran against `git archive 08bc205...` at `$RUN/tree`.
Post-run comparison of **every tracked file** with the commit found no mismatches.
Raw output is unedited; the corresponding `.exit` file records each command's
exit status. Counts overlap and must not be added.

| Check | Actual result | Evidence |
| --- | --- | --- |
| README development install, private venv: `uv sync --locked --extra discovery` | **0**; discovery extra installed, zeroconf 0.154.0 | `uv-sync.txt`, `.exit` |
| Full README development suite: `uv run --extra discovery pytest -q` with private basetemp, cache disabled, explicit `tests`; run through `heavy` with 600-second outer bound | **0; 1,383 passed, 7 skipped in 199.84s; zero deselected** | `full-first.txt`, `.exit` |
| Strict unchanged guard, pairing plus new validation and EARS-84 regression files | **0; 444 passed in 64.96s; zero denials after guard self-check** | `targets-exact.txt`, `.exit` |
| Unchanged requested EARS-84 spec/security probe, full file | **0; 49 passed in 6.35s; zero denials after self-check** | `specsec-exact.txt`, `.exit` |
| Documented `scripts/verify_pairing.py`, both original pairing files plus new validation file | **0; 428 passed in 63.21s; zero deselected** | `pairing-exact.txt`, `.exit` |
| `scripts/gen_openapi.py --check` | **0**; no output, committed schema unchanged | `openapi-exact.txt`, `.exit` |
| Exact imports, versions and fixture guard provenance | **0**; candidate modules imported from frozen `tree/src`, guard from `$RUN/guard` | `environment-exact.txt`, `.exit`, `provenance-exact.txt`, `.exit` |

### Red/green discrimination

The **unchanged** requested probe is copied from:

`/home/delorenj/code/earshot/docs/verification/ears-84-relay-rereview/test_specsec_probes.py`

The source and preserved copy have SHA-256:

`491d5daa0718bdbedc956718108c258b03177fc9de5716a508bc2032bee92870`.

Its entire file ran on a frozen base archive as well: **exit 1; 6 failed, 43
passed in 6.55s** (`specsec-base.txt`). All six device/enrollment huge-integer
cases returned 500 and emitted `OverflowError` crash logs. On the repaired commit
all nine integer cases return 403; all 49 probes pass. That original file's
unknown-identity tests only require no write SQL, but print its lock behavior:
base send/result/report show `begin_immediate=True`; repaired output shows False.
The new tests assert the stronger no-lock condition explicitly.

Before implementation the new schema guard sentinel reproduced **3 failures**:
malformed speaker enrollments reached `connect`, returning 500 instead of 403
(`red-schema.txt`). Separate traced requests reproduced **3 failures** because
unknown devices acquired `BEGIN IMMEDIATE` (`red-identity.txt`). Each pre-repair
run was deliberately bounded with `--maxfail=3`; these are defect witnesses, not
passing product checks. Their deselections do not describe the final full suite.

Raw failure traces contain pytest-emitted trailing whitespace. They are kept
byte-for-byte and hashed rather than reformatted. Consequently a whole-evidence
`git diff --check` can flag those archived transcripts; the application/tests,
report, and other evidence are whitespace-clean.

## Isolation, environment and limitations

Run root `$RUN` (ephemeral scratch; durable results are copied here):

`/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears86-pairing-m9wr9h8f`

The shared relay venv lacked zeroconf. It was **not synced or modified**. The
README's locked install instead created `$RUN/venv` with Python 3.12.10 and the
unchanged repository lock. Package downloads occurred only for dependency setup;
fixture execution used an empty environment, private mode-0700 HOME/TMPDIR/cache,
explicit fake AWS values, disabled cloud metadata, no inherited credentials,
proxies or TLS key logging, and a fresh pytest basetemp for every run.

Strict execution uses the unchanged `scripts/test_agent_kit_guarded.py` with
Python `-I -B`: it installs connection/DNS/datagram/process/shell guards before
imports and permits only dynamically created fixture loopback listeners. Its
self-check and zero post-check denials are in the logs. The separate documented
pairing verifier was read and invoked unchanged with its required dummy values.

The full suite uses the previously inspected, unchanged
`docs/verification/ears-84-evidence/full-suite-guard.py` copied as
`$RUN/guard/sitecustomize.py`, including in inspected Python descendants. It
allows only fixture-registered dynamic loopback ports, exact fixture Python/admin
shell/example shapes, read-only legacy `git archive`, and local ffmpeg/ffprobe.
It is a **Python-level boundary, not an OS sandbox**. There were 18 actual
connection refusals: 16 plugin redirect-escape attempts, the unreachable-relay
port-9 test, and a closed fixture listener. No external DNS or operational process
refusal occurred. `full-boundary-summary.json` is a static aggregate; the raw
runtime registry remains only at `$RUN/boundaries.jsonl`, not in the repository.

The full suite finished on its first bounded invocation; no retry, skip or test
repair was needed. An earlier combined strict target run emitted its existing
45-second faulthandler diagnostic while closing a Store, then completed normally
with 444 passes in 49.83 seconds. The archived exact run is green. The historically
reported cross-event-loop legacy crash test hang did not block this run, and no
unrelated test was changed.

Seven built-in skips remain unverified: six opt-in Docker SeaweedFS/Garage cases
and one private-network namespace hook. No Docker smoke, external provider/IAM,
production TLS, Android/device/acoustic playback, human hearing, deployment,
release or paid service proof is claimed. No configured standalone lint/type
command exists in pyproject; syntax checks and owned source `git diff --check`
passed. Independent approval and landing remain the parent's responsibility.

## Reproduce from a pinned checkpoint

Read the guards before executing. Substitute the final evidence SHA from the
handoff for `CANDIDATE`. Use a new private scratch root, never the system temp
folder. `uv` below is the mise-resolved native binary used for this run; a normal
shell may use its existing mise-backed `uv` launcher.

```sh
CANDIDATE=<final-evidence-SHA>
SCRATCH=/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch
RUN=$(mktemp -d "$SCRATCH/ears86-review-XXXXXXXX")
chmod 700 "$RUN"
mkdir -m 700 "$RUN/tree" "$RUN/home" "$RUN/tmp" "$RUN/cache" "$RUN/guard"
git archive "$CANDIDATE" | tar -x -C "$RUN/tree"
UV=/home/delorenj/.local/share/mise/installs/uv/latest/.mise-bins/uv
PY_BASE=/home/delorenj/code/earshot-relay/.venv/bin/python
cd "$RUN/tree"
(cd docs/verification/ears-86 && sha256sum -c SHA256SUMS)

env -i PATH=/usr/bin:/bin LC_CTYPE=C.UTF-8 HOME="$RUN/home" TMPDIR="$RUN/tmp" \
  XDG_CACHE_HOME="$RUN/cache" UV_PROJECT_ENVIRONMENT="$RUN/venv" UV_PYTHON="$PY_BASE" \
  "$UV" sync --locked --extra discovery
PY="$RUN/venv/bin/python"
cp -- docs/verification/ears-84-evidence/full-suite-guard.py "$RUN/guard/sitecustomize.py"

heavy timeout --signal=TERM --kill-after=15s 600s env -i \
  PATH="$RUN/venv/bin:/usr/bin:/bin" LC_CTYPE=C.UTF-8 \
  HOME="$RUN/home" TMPDIR="$RUN/tmp" XDG_CACHE_HOME="$RUN/cache" \
  GIT_DIR=/home/delorenj/code/earshot-relay/.git \
  PYTHONPATH="$RUN/guard:$RUN/tree/src:$RUN/tree" \
  PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
  UV_PROJECT_ENVIRONMENT="$RUN/venv" UV_NO_SYNC=1 UV_OFFLINE=true \
  AWS_ACCESS_KEY_ID=fixture AWS_SECRET_ACCESS_KEY=fixture-secret \
  AWS_DEFAULT_REGION=us-east-1 AWS_EC2_METADATA_DISABLED=true NO_PROXY='*' \
  "$UV" run --extra discovery pytest -q -p no:cacheprovider \
  --basetemp "$RUN/tmp/full" tests
```

Strict target command (read-only guards; no subprocess permissions):

```sh
env -i PATH=/usr/bin:/bin LC_CTYPE=C.UTF-8 HOME="$RUN/home" TMPDIR="$RUN/tmp" \
  XDG_CACHE_HOME="$RUN/cache" AWS_ACCESS_KEY_ID=fixture \
  AWS_SECRET_ACCESS_KEY=fixture-secret AWS_EC2_METADATA_DISABLED=true NO_PROXY='*' \
  "$PY" -I -B scripts/test_agent_kit_guarded.py --basetemp "$RUN/tmp/targets" \
  tests/test_pairing_validation.py tests/test_pairing.py \
  tests/test_pairing_regressions.py tests/test_ears84_review_regressions.py
```

Under the identical strict environment, replace the test arguments and use a new
basetemp for the unchanged probe:

```sh
"$PY" -I -B scripts/test_agent_kit_guarded.py --basetemp "$RUN/tmp/specsec" \
  --confcutdir docs/verification/ears-86 -p tests.conftest -s \
  docs/verification/ears-86/test_specsec_probes.py
```

For `scripts/verify_pairing.py` use the same empty/private environment with fake
AWS values `ears66-fixture` / `ears66-fixture-secret`, and:

```sh
"$PY" -I -B scripts/verify_pairing.py -q -p no:cacheprovider \
  --basetemp "$RUN/tmp/pairing" tests/test_pairing.py \
  tests/test_pairing_regressions.py tests/test_pairing_validation.py
```

For OpenAPI use the full-suite guard environment with
`"$PY" -B scripts/gen_openapi.py --check` instead of the `uv run` command. Preserve
real exits; green source checks do not replace independent exact-SHA review.
