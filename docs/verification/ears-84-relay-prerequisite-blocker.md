# EARS-84 relay integration and S1–S3 repair checkpoint

## Status and immutable provenance

**Repaired source is pushed for independent exact-candidate re-review. No approval
or main landing is claimed.** The independent spec/security and quality verdicts
on `584cb5248a2b231a094eba707922135cb1d72f97` were both **FAIL**. That failure is
preserved unchanged in [ears-84-evidence/independent-failed](ears-84-evidence/independent-failed/).
Earlier green prerequisite fixtures did not cover S1–S3 and are not approval.

- Repository: `git@github.com:AutomaticAI-io/earshot-relay.git`.
- Owned branch: `ears-84-relay-integration`.
- Owned worktree: `/home/delorenj/code/earshot-relay/.worktrees/ears-84-relay-integration`.
- Original integration base: `a540df2db811253f3a4ce3e7029fe467baf67918`.
- Original source merges: EARS-66 `85df952`, then EARS-69
  `c196267a7da2c89bca163067cde35f2873301a06`.
- Current main incorporated before repairs:
  `0efd4c04b859b03b843f0060aebea839120bb31b`, by conflict-free
  `git pull --no-rebase origin main` merge
  `5a5e106a1db7ace2900daef0c1c96bd2680365c6`.
- **Repaired code/test commit:** `0ddd9fdc5d2d86c968b7ae348adde34aa2f15dd8`.
- This report and its additional raw evidence are documentation-only over that
  code commit. Pin the final evidence commit from the worker handoff for review;
  do not review a moving branch.

No conflicts occurred or were manually resolved. No other worktree, Plane ticket,
skill, credential, running service, Android code, release or deployment changed.
The earlier missing-EARS-65 blocker was resolved by main, not by relanding EARS-65.

## Prerequisites and preservation

All following `git merge-base --is-ancestor <commit> 0ddd9fd` checks exited **0**:

| Work | Exact commit | Disposition |
| --- | --- | --- |
| EARS-64 | `5e26c7ea1e271f3cfcabb33fdc6ea3a4e4fb5960` | Already in main |
| EARS-65 | `48bd3abf31308cb83d92af70d37f2ce23e6eb624` | Already landed via `a540df2` |
| EARS-66 | `946cc2f8f621ab7c784d2607c05528c31ded2e58` | Merged before EARS-69 |
| EARS-69 | `1af6b5eeee4e3f0084cf6f6eb528fbc82ef4d4df` | Merged after EARS-66 |
| Newer main | `0efd4c04b859b03b843f0060aebea839120bb31b` | Incorporated before repairs |

`git diff --exit-code 0efd4c0 0ddd9fd -- plugins/hermes` exited **0**.
Main's newer EARS-57 plugin identity/version **0.1.2**, including the previous
EARS-55/57 0.1.1 fixes, is retained unchanged; the worker did not roll it back.
`git diff --exit-code 48bd3ab 0ddd9fd -- tools/provision` exited **0**.

## Repairs and neighboring-level coverage

### S1: all public synchronous pairing dispatch runs on a worker

`pairing_api.install.handle` offloads the **whole synchronous dispatch**, including
Pairing construction, session lookup, schema/file checks, authorization,
transactions and writer work, through `run_in_threadpool`. Public dispatch uses
`Pairing(..., initialize=False)` and never initializes schema. Owner-local CLI
operations retain the default schema initialization.

Challenge/claim/redeem first perform a read-only session check, refusing unknown
or uninitialized sessions without DDL or `BEGIN IMMEDIATE`. This preliminary
lookup grants no authority: transactional expiry, revocation, transcript and
signature checks still run inside the operation. SQLite failures normalize to
`ControlError` and the existing generic HTTP 403.

`tests/test_ears84_review_regressions.py` tests all six actual ASGI endpoints with
EXCLUSIVE and IMMEDIATE locks and the actual 5-second SQLite busy timeout. Health
must complete within 200 ms while the lock is held; DB calls must originate only
on AnyIO workers. It also proves unknown challenge does not create pairing schema.
The unchanged independent probe keeps its lock through its bounded 1.2-second
SQLite refusal; both health checks completed in **0.001s / 0.003s** after repair.

### S2: one normalized JSON boundary for every accepted kit artifact

`_package_json` catches parser recursion/type/value errors and uses an iterative
maximum-depth-32 traversal. Both accepted package JSON files, `agent-kit.json`
and `examples.json`, pass that boundary on inspect/install/upgrade/uninstall.
Generation validates both serialized artifacts before any output directory is
created. Canonical rendering and provenance checks remain mandatory.

`tests/test_agent_kit_depth.py` exercises real CLI inspect/install/upgrade/uninstall
with dictionary-wrapped depths **64** and **16000**, under **40 KB**, including
matching manifest hashes for damaged examples. It verifies unchanged file bytes,
no installation or staging on refusal, serializer-fault generation, oversized
JSON-shaped CLI arguments, and normal refusal text without content leakage.
`agents.json` is not a supported artifact in this implementation: adding it is
refused by the exact-file allowlist before parsing. Its depth probes prove that
refusal and side-effect safety, not support for a new artifact or execution path.
The unchanged reviewer probe separately covers the original 32,001-byte top-level
array manifest that previously escaped as `RecursionError`.

### S3: approved non-alarm names, not arbitrary IDs

The speaker test chooses `min(approved_non_alarm, key=(name, id))`. The documentation
now explicitly says **name**, with ID only as deterministic tie-breaker. Tests
oppose `aa=phone` and `zz=other`, vary approved-ID order, include an earlier-sorting
alarm, and cover an unapproved normal channel. The signed actual endpoint writes
exactly once to `other/` when approved or `phone/` when only that normal channel is
approved. It does not select alarm, create principals/grants, or enlarge approval.

## Real execution results

Run root `$RUN`:

`/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears84-relay-repairs-wJAWeday`

Execution used a frozen `git archive 0ddd9fd` at `$RUN/tree`, not mutable owner
worktrees. Python is the existing
`/home/delorenj/code/earshot-relay/.venv/bin/python` (3.12.10, pytest 9.2.0).
No dependency sync or shared environment modification occurred.

| Check | Actual exit and result | Raw evidence in this directory |
| --- | --- | --- |
| Pre-repair unchanged review probes on `5a5e106` | **1; 3 failed, 9 passed** — defect reproduction, NOT green product | `ears-84-evidence/repro-before.txt` |
| Complete documented default relay suite, explicit `tests`, no selection plugin or `-k` | **0; 895 passed, 7 skipped in 134.05s; zero deselected** | `ears-84-evidence/full-suite.txt` |
| Pairing/kit plus new S1–S3 regression files, strict guard | **0; 154 passed in 18.67s; zero guard denials after self-check** | `ears-84-evidence/guarded-targets.txt` |
| Unmodified independent adversarial/reliability probes | **0; 12 passed in 4.25s; zero guard denials after self-check** | `ears-84-evidence/unchanged-review-probes.txt` |
| Documented pairing runner, both pairing files | **0; 59 passed in 8.82s; zero deselected** | `ears-84-evidence/pairing-documented.txt` |
| Documented kit runner default target | **0; 46 passed in 6.35s; zero guard denials after self-check** | `ears-84-evidence/agent-kit-documented.txt` |
| Generated OpenAPI check | **0** | `ears-84-evidence/openapi.txt` |
| Repair-owned whitespace diff, `5a5e106..0ddd9fd` | **0** | Reproducible with Git |
| Complete integration whitespace, excluding inherited `ears-66-*.md` archival reports | **0** | Reproducible with Git |

Guarded targets overlap the full suite; counts are not additive. The full suite
includes core/control/API/scoped/plugin tests and the new regressions. The 12
review probes additionally exercise the actual EARS-65 producer's exact pure
functions through real owner-CLI approval and encrypted HTTP redemption for four
endpoint variants; no provider administration runtime is executed. They preserve
wrong signer/owner/beacon/reader/session-bearer refusal, exact-reader decryption,
no plaintext keys in the control DB, replay refusal, transactional rollback,
post-PUT uncertainty without redispatch, expiry and durable revocation.

The original independent failed report, repro sources and original failed logs
are copied **byte-for-byte**, not rewritten into green evidence. Their individual
hashes and every captured result's hash are in `ears-84-evidence/SHA256SUMS`.
Important originals:

- Report: `8a2faeb31fdeacac73cd6bfacdb1ef91c292339835d2701f43825ea2b01cab56`.
- `test_independent.py`: `54218d8c638899b075e9f7714baadf6f994a2905fc1d331df88842ae1c604c97`.
- `test_responsiveness.py`: `6af26775f188743a305ec98206147727baf9cd0995dcf7a2f46c3dc872ba196c`.

The original independent log's inline comment says 4,001 bytes; the preserved
source now says 32,001 bytes. Those historical bytes are intentionally not
reconciled. The executable body is the same 16,000-level witness.

### Isolation and omissions

All executions scrubbed inherited credentials with `env -i`, used mode-0700 private
HOME/TMPDIR/cache and explicit fake AWS keys, disabled cloud metadata, and omitted
ambient proxies/TLS logging. Strict pairing/kit guards permit only fixture-bound
dynamic loopback listeners and deny DNS, subprocess and shell fallbacks. Their
self-check is visible in logs. No live provider, IAM, bucket or paid model was used.

The full default suite needs inspected Python subprocesses, legacy `git archive`,
local ffmpeg/ffprobe, exact admin-FD shell commands and fixture-only example hooks.
It uses the retained `ears-84-evidence/full-suite-guard.py` as `sitecustomize.py`,
including in inspected Python descendants. It permits only run-owned dynamically
bound loopback listeners; unavailable destinations are actual refusal errors, not
fabricated API results. This is a **Python-level guard, not OS containment**.
The full suite was run through `heavy`. Per-boundary records remain at
`$RUN/boundaries.jsonl`; they are not daemon runtime files in the repository.

Seven built-in skips: six opt-in SeaweedFS/Garage Docker compatibility cases and
one private-network namespace hook case. No tests were deselected. Docker image
smoke, live MinIO IAM/revocation, external client installation, Python 3.11/3.13
matrix, production TLS/ingress, Android/emulator, acoustic playback and human
hearing were **not verified**. The provider's standalone `tools/provision` tests
are outside default discovery and not newly claimed. No configured linter exists
in pyproject/CI; standalone lint/type tools were not run. The inherited ten
Markdown hard-break whitespace lines in three EARS-66 archival reports still make
raw `git diff --check a540df2 HEAD` exit **2**. They are not source findings or
silently repaired review evidence. In addition, the byte-preserved raw pytest
failure transcripts `ears-84-evidence/independent-failed/independent-final.txt`
and `ears-84-evidence/repro-before.txt` contain ten trailing-whitespace lines
emitted by pytest. Thus `git diff --cached --check` while staging this evidence
exits **2** as well. These transcripts must not be normalized: their hashes and
original failure output are evidence. Excluding those two raw transcripts and
the inherited EARS-66 archival reports gives a clean source/report check.

## Independently reproduce exact-candidate review

Use the final pushed evidence SHA from the worker handoff for BOTH spec/security
and quality review. Check that `git diff 0ddd9fd <final> -- src tests scripts
plugins tools` is empty. Inspect the three repaired source files and two new
regression files yourself; passing the unchanged probes is not independent review
approval. Check ancestry and plugin/provisioner comparisons above at that SHA.

From the owned worktree, create a fresh mode-0700 scratch root (no system `/tmp`),
archive the exact SHA, and copy the preserved guard and repros as follows:

```sh
CANDIDATE=<final-evidence-SHA-from-handoff>
PY=/home/delorenj/code/earshot-relay/.venv/bin/python
SCRATCH=/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch
RUN=$(mktemp -d "$SCRATCH/ears84-re-review-XXXXXXXX")
chmod 700 "$RUN"
mkdir -m 700 "$RUN/tree" "$RUN/home" "$RUN/tmp" "$RUN/cache" "$RUN/guard"
git archive "$CANDIDATE" | tar -x -C "$RUN/tree"
E="$RUN/tree/docs/verification/ears-84-evidence"
(cd "$E" && sha256sum -c SHA256SUMS)
cp -- "$E/full-suite-guard.py" "$RUN/guard/sitecustomize.py"
cp -- "$E/independent-failed/test_independent.py" "$RUN/test_independent.py"
cp -- "$E/independent-failed/test_responsiveness.py" "$RUN/test_responsiveness.py"
cd "$RUN/tree"
```

Inspect guards/entrypoints before executing. The copied full-suite guard derives
its new root from its location, not an old scratch path. Full suite command:

```sh
heavy env -i HOME="$RUN/home" TMPDIR="$RUN/tmp" XDG_CACHE_HOME="$RUN/cache" \
  PATH=/home/delorenj/code/earshot-relay/.venv/bin:/usr/bin:/bin \
  GIT_DIR=/home/delorenj/code/earshot-relay/.git \
  PYTHONPATH="$RUN/guard:$RUN/tree/src:$RUN/tree" \
  PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
  AWS_ACCESS_KEY_ID=fixture AWS_SECRET_ACCESS_KEY=fixture-secret \
  AWS_DEFAULT_REGION=us-east-1 AWS_EC2_METADATA_DISABLED=true NO_PROXY='*' \
  "$PY" -B -m pytest -q -p no:cacheprovider --basetemp "$RUN/full-pytest" tests
```

Strict all-target and unchanged independent probes (unused basetemp every time):

```sh
env -i PATH=/usr/bin:/bin HOME="$RUN/home" TMPDIR="$RUN/tmp" \
  XDG_CACHE_HOME="$RUN/cache" AWS_ACCESS_KEY_ID=fixture \
  AWS_SECRET_ACCESS_KEY=fixture-secret AWS_EC2_METADATA_DISABLED=true NO_PROXY='*' \
  "$PY" -I -B scripts/test_agent_kit_guarded.py --basetemp "$RUN/tmp/targets" -s \
  tests/test_pairing.py tests/test_pairing_regressions.py tests/test_agent_kit.py \
  tests/test_agent_kit_depth.py tests/test_ears84_review_regressions.py

env -i PATH=/usr/bin:/bin HOME="$RUN/home" TMPDIR="$RUN/tmp" \
  XDG_CACHE_HOME="$RUN/cache" AWS_ACCESS_KEY_ID=fixture \
  AWS_SECRET_ACCESS_KEY=fixture-secret AWS_EC2_METADATA_DISABLED=true NO_PROXY='*' \
  "$PY" -I -B scripts/test_agent_kit_guarded.py --basetemp "$RUN/tmp/independent" \
  -s --confcutdir "$RUN" -p tests.conftest \
  "$RUN/test_independent.py" "$RUN/test_responsiveness.py"
```

For the documented pairing runner use the same clean environment but fixture
keys `ears66-fixture` / `ears66-fixture-secret`, and
`"$PY" -I -B scripts/verify_pairing.py -q -p no:cacheprovider --basetemp
"$RUN/tmp/pairing" tests/test_pairing.py tests/test_pairing_regressions.py`.
For documented default kit proof use the strict recipe above without target
arguments and a new basetemp. For OpenAPI use the full-suite guard environment
with `"$PY" -B scripts/gen_openapi.py --check` in place of pytest.

Retain raw exit codes and distinguish green repaired behavior from the preserved
red defect witnesses. A new independent reviewer must publish their own exact-SHA
verdict. Parent coordinates review and any later separately authorized landing;
this worker does not approve or land its candidate.
