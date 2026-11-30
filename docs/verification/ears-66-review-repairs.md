# EARS-66 independent-review repairs — local candidate, not approval

## Identity and preserved reports

- Worktree: `/home/delorenj/code/earshot-relay/.worktrees/ears-66-device-pairing`
- Branch: `ears-66-device-pairing`
- Original rejected candidate: `bb1ee13a7e7b068a7389221ecc507bd6e6d13dee`
- Base: `7aeb625cd32ede2fc22fb4b697e15d1a884849ec`
- Repaired candidate: the commit containing this document; resolve with
  `git -C /home/delorenj/code/earshot-relay/.worktrees/ears-66-device-pairing rev-parse HEAD`.
- **New independent security/spec and quality reviews are pending, parent-owned.**
  Fixes and green execution below are implementation evidence, not self-approval.
  No board state was changed or ticket closed.

Both original independent reports were copied unchanged into version control,
not rewritten to imply approval. SHA-256 of each copy matches its scratch source:

```text
ac5213a06c71ba23dee9d43c0e01e079edcd84eb51b0ef80cdf9dd81111c3a8a  ears-66-security-review-bb1ee13.md
7827bb59f642485cb1a80ec1cf95261c195dfc863e08d5e5c46990e0e4f19704  ears-66-quality-review-bb1ee13.md
```

These reports preserve the exact rejected commit, original reproduction steps,
actual observed failures, all-six-AC assessments, exclusions and limitations even
when scratch is pruned. Their old positional CLI examples describe the rejected
candidate; new commands below deliberately use `--session=VALUE`.

## Confirmed failures and narrow fixes

### R1: exact EARS-65 producer handoffs and canonical bindings

EARS-65 keeps explicit HTTPS `:443` / loopback HTTP `:80`; Control removes default
ports. Raw endpoint equality rejected the same origin. Before the repair, the
independent R1 probe was rerun against the original implementation with this
actual output (the passing probe **asserts the wrong behavior**, not acceptance):

```text
CONFIRMED CLI pair-approve exit=1; EARS65 endpoint=https://storage.example.invalid:443 versus control transcript=https://storage.example.invalid
.
1 passed in 1.85s
```

`Pairing.approve` now uses existing `Control.canonical_endpoint` validation and
comparison. It additionally enforces EARS-65's origin-only and explicit-loopback
HTTP constraints. No protected artifact or encrypted reader value is rewritten.
Schemes/hosts/nondefault ports, credentials, non-root paths, queries, fragments,
malformed ports, control characters and backslashes cannot bypass binding.

The committed fixture `tests/fixtures/ears65_handoff_contract.py` contains **only**
byte-identical `endpoint_url` and `expected_handoffs` functions from EARS-65 commit
`48bd3abf31308cb83d92af70d37f2ce23e6eb624`,
`tools/provision/minio_setup.py`. No provider administration code or commit is
integrated. AST source-segment comparison against the read-only producer returned:

```text
Pinned EARS65 producer functions: 2/2 byte-identical
endpoint_url a87731628bce2aa144cfb83d4bb1a9db7ebd301710466cfc49e4aac2205e662b
expected_handoffs ca25e71dbb310656a10b109f44974544d956c5a95c4679177a72c042f1badcb1
```

Four real owner-CLI approval/decryption tests execute these exact producer
functions for HTTPS `:443`, IPv4 HTTP `:80`, IPv6 HTTP `:80`, and HTTPS `:9443`.
Twelve hostile endpoint variants must still refuse and leave the session claimed.
The handoff bytes are checked unchanged and the decrypted reader equals the
producer's entire original JSON object. No connection to those example endpoints
occurs; the normal rig's disposable Moto fixture is the only storage server.

### Q1: generated leading-dash references and actual owner CLI

The reviewer observed the unmodified suite fail **1 failed, 34 passed**, with a
valid random reference starting `-`; a subsequent green run did not invalidate
that failure. The full original finding and deterministic reproduction are in the
preserved quality report.

`pair-inspect` and `pair-approve` now require a named `--session` argument. All
executable docs and the existing CLI regression use the single argument
`--session="$SESSION"`, **including the equals sign**. Production generation is
unchanged (`secrets.token_urlsafe(32)` for both session and challenge): no reduced
alphabet, discarded reference, prefix restriction or entropy reduction. The
unpublished positional pairing interface is intentionally replaced; other owner
commands and credential-FD behavior are unchanged.

Five deterministic tests replace only token randomness with valid `-`, `--`, `_`,
`A` and `0` prefixes, assert both requests still ask for 32 random bytes, then drive
actual `main` start/inspect/approve via pipe-supplied owner credential, real key
claim and signed possession redemption. No parser implementation is mocked.

### Q2: shared limiter across pairing worker and normal ASGI send

Before the repair the new API regression failed at `normal.status_code == 429`:
actual normal response was **202** while the pairing stamp was paused, matching
the independent two-writes/one-budget finding. A pairing-only lock would not fix
normal `/v1/messages`, compat/header reads or refunds.

Only the limiter helper/import in `service.py` is changed. One reentrant lock is
shared by the `RateLimiter` and its global/alarm `SlidingWindow`s. It covers the
complete multi-window check-and-reserve, refund, and direct sliding/remaining
reads. Standalone windows retain their own lock. All existing send paths use
these shared helpers unchanged. No lock is held across provider I/O or `await`.
No unrelated service behavior, rate policy, provider tool or Android code changed.

The real API regression uses the reviewer's injected monotonic clock preemption
at the pairing worker's third clock call, after checks and before stamp append.
It starts a normal HTTP send while that stamp is paused, asserts the contender
cannot finish during the held critical section, then releases pairing. Exactly
one write/event is accepted and normal receives 429; exact retry never PUTs again.
An additional eight-thread global/alarm admission and cross-thread-refund test
checks both budgets, direct remaining reads and no partial reservation on refusal.
Five two-test concurrency repeats passed, with actual summaries:

```text
2 passed in 1.22s
2 passed in 1.19s
2 passed in 1.16s
2 passed in 1.14s
2 passed in 1.19s
```

The API regression was then strengthened with its explicit waiting assertion and
rerun with the full final pairing and broad suites below.

### Nonblocking schema-lock normalization

The bounded real `BEGIN EXCLUSIVE` DB probe initially failed because the challenge
API returned **500**, versus expected 403. `Pairing.__init__` now normalizes only
`sqlite3.Error` around connection/schema initialization into the existing safe
`ControlError("pairing unavailable")`, just as pairing transactions already do.
The API returns uniform generic 403 and recovers to 200 after unlock. No retry
framework, database migration or unrelated error policy was added.

The first repair regression run (before source changes) returned:

```text
11 failed, 12 passed in 14.00s
```

Nine failures were expected because the proposed safe named CLI did not exist
(four producer exchanges and five alphabet cases); Q2 failed with actual 202 and
the DB probe with actual 500. This run alone does not isolate R1: its independent
standalone wrong-outcome assertion above establishes that original defect.

## Fresh actual execution

Run root (private `0700`):
`/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears66-repair-PaJzoLMY`.
Shared existing uv environment was used read-only with Python `-I -B`, clean
HOME/TMPDIR/cache, explicit dummy AWS credentials, metadata disabled and the
unchanged verifier's DNS/connect/datagram/subprocess/shell guards. No live fallback
or guard allowance was added. Loopback fixtures stopped when the tests finished.

| Check | Actual result, exit 0 | Saved raw stdout/stderr in run root |
|---|---|---|
| Final broad guarded `tests` | **668 passed, 119 deselected in 69.79s (0:01:09)** | `candidate-all.txt` |
| Final original pairing + 24 repair regressions | **59 passed in 11.95s** | `candidate-pairing.txt` |
| Earlier broad repeat, same production code | **668 passed, 119 deselected in 91.17s (0:01:31)** | `final-all.txt` |
| Five inspected no-ffmpeg TTS cases, unchanged safety preamble | **5 passed in 4.90s** | `final-tts.txt` |
| Offline lock check | **Using CPython 3.12.10; Resolved 87 packages in 1ms** | `uv-lock.txt` |
| Implementation `git diff --cached --check` excluding the two exact archived reports | No output, exit 0 | terminal |

The complete staged whitespace check flags seven original Markdown hard-break
lines (two trailing spaces) in the **unchanged independent reports**. Those bytes
are intentionally preserved to meet the exact-report requirement; their hashes
above are authoritative. Implementation/tests/new evidence have no whitespace
errors when those two archival paths alone are excluded.

The final pairing output included these exact observations:

```text
producer endpoint=https://storage.example.invalid:443; binding=https://storage.example.invalid; CLI=0; exact reader decrypted
producer endpoint=http://127.0.0.1:80; binding=http://127.0.0.1; CLI=0; exact reader decrypted
producer endpoint=http://[::1]:80; binding=http://[::1]; CLI=0; exact reader decrypted
producer endpoint=https://storage.example.invalid:9443; binding=https://storage.example.invalid:9443; CLI=0; exact reader decrypted
generated prefix='-'; actual CLI start/inspect/approve=0; possession redemption succeeds
generated prefix='--'; actual CLI start/inspect/approve=0; possession redemption succeeds
generated prefix='_'; actual CLI start/inspect/approve=0; possession redemption succeeds
generated prefix='A'; actual CLI start/inspect/approve=0; possession redemption succeeds
generated prefix='0'; actual CLI start/inspect/approve=0; possession redemption succeeds
global 1/min: preempted pairing=200 stored; concurrent normal=429; writes=1; events=1; retry does not PUT
shared threaded global/alarm admission bounded; cross-thread refunds restore both budgets; denied alarm reserves nothing
exclusive schema lock: generic HTTP 403 pairing_refused; after unlock HTTP 200
```

Generated/committed OpenAPI equality and normal-message/compat/service regressions
are in the broad suite. The guard still deselects **119** cases, not passes. The
five TTS cases additionally executed under the identical safety preamble are:
`test_voice_override_and_no_leadin`,
`test_device_speech_still_default_with_tts_configured`, and all three
`test_tts_failures_never_fall_back` variants. They use local fixtures/Moto and no
subprocess. Therefore **114 distinct repository cases remain unexecuted** in this
repair verification, including subprocess CLI/stdio/crash, ffmpeg and operational
integration tests; see the exact exclusion inventory in the quality report.

## Executable reproduction

Only run in this authorized worktree or its private active-profile scratch
snapshot. A new pytest basetemp is required because pytest deletes it. Do not
sync/install into the shared `.venv` or modify the read-only producer worktree.

```sh
cd /home/delorenj/code/earshot-relay/.worktrees/ears-66-device-pairing
export TMPDIR=/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch
RUN=$(mktemp -d "$TMPDIR/ears66-repair-recheck-XXXXXXXX")
chmod 700 "$RUN"
mkdir -m 700 "$RUN/home" "$RUN/tmp" "$RUN/cache"
PY=/home/delorenj/code/earshot-relay/.venv/bin/python
run_guarded() {
  env -i PATH=/usr/bin:/bin HOME="$RUN/home" TMPDIR="$RUN/tmp" \
    XDG_CACHE_HOME="$RUN/cache" AWS_ACCESS_KEY_ID=ears66-fixture \
    AWS_SECRET_ACCESS_KEY=ears66-fixture-secret AWS_EC2_METADATA_DISABLED=true \
    NO_PROXY='*' "$PY" -I -B scripts/verify_pairing.py "$@"
}
run_guarded -q -s -p no:cacheprovider --basetemp "$RUN/pairing" \
  tests/test_pairing.py tests/test_pairing_regressions.py
run_guarded -q -p no:cacheprovider --basetemp "$RUN/all" tests
for N in 1 2 3 4 5; do
  run_guarded -q -s -p no:cacheprovider --basetemp "$RUN/race-$N" \
    tests/test_pairing_regressions.py::test_pairing_and_normal_api_share_atomic_one_send_budget \
    tests/test_pairing_regressions.py::test_shared_global_alarm_admission_and_refunds_across_threads || break
done
unset PYTHONPATH PYTHONHOME
uv lock --check --offline --cache-dir "$RUN/uv-cache"
sha256sum docs/verification/ears-66-security-review-bb1ee13.md \
  docs/verification/ears-66-quality-review-bb1ee13.md
git diff --check
```

To run only the five inspected TTS cases without the verifier's coarse whole-file
selection, keep its **entire unmodified safety preamble**, but invoke pytest with
only these known safe cases. This does not permit processes or new destinations:

```sh
env -i PATH=/usr/bin:/bin HOME="$RUN/home" TMPDIR="$RUN/tmp" \
  XDG_CACHE_HOME="$RUN/cache" AWS_ACCESS_KEY_ID=ears66-fixture \
  AWS_SECRET_ACCESS_KEY=ears66-fixture-secret AWS_EC2_METADATA_DISABLED=true \
  NO_PROXY='*' "$PY" -I -B -c '
from pathlib import Path
import sys
verifier = Path.cwd() / "scripts/verify_pairing.py"
preamble = verifier.read_text().split("if sys.argv[1:] == [\"--generate-openapi\"]:", 1)[0]
exec(compile(preamble, str(verifier), "exec"), {"__file__": str(verifier)})
import pytest
raise SystemExit(pytest.main(["-q", "-p", "no:cacheprovider", "--basetemp", sys.argv[1],
    "tests/test_tts.py::test_voice_override_and_no_leadin",
    "tests/test_tts.py::test_device_speech_still_default_with_tts_configured",
    "tests/test_tts.py::test_tts_failures_never_fall_back"]))
' "$RUN/tts"
```

## Owned repair paths and remaining boundaries

Modified: `src/earshot_relay/pairing.py`, `admin.py`, only the limiter helper in
`service.py`, `tests/test_pairing.py`, `docs/device-pairing.md`,
`docs/verification/ears-66-local-checkpoint.md`.

Added: `tests/test_pairing_regressions.py`,
`tests/fixtures/ears65_handoff_contract.py`, this repair evidence document and
both original independent reports. No provider tool or Android source edited.

All changes and tests are local-only. No push, main merge, other-worktree edits,
board writes, deployment, artifact upload/publication, phone installation,
provider/IAM/real credential change, existing-service restart or paid service was
performed. The inherited original checkpoint remains present. Static S3 bearer
and cache-revocation limits, lost redemption/uncertain-send reconciliation, no
phone/audibility proof and EARS-59 separation remain unchanged. Parent must
obtain new independent approval on the exact repaired commit before acceptance.
