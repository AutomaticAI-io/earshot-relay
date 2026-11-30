# EARS-91 landed producer and remaining AC5 hold

Status as of 2026-11-30: **producer source LANDED; final independent spec/security
and quality reviews APPROVE. EARS-91 is not complete and must remain on HOLD for
AC5**, awaiting the EARS-73 owner's real Linux CLI/outbox integration evidence.
This is an evidence-only checkpoint, not a release, deployment or ticket close.
Only the parent owns ticket/board changes; this checkpoint makes none.

## Exact landed source

The parent landed these reviewed revisions and verified their remote main refs.
The evidence worker independently rechecked both clean shared mains and live
remote refs at those exact revisions before this documents-only checkpoint:

| Repository | Reviewed producer/contract revision |
|---|---|
| Relay | [`297559750802594ff9a20b8c7f482d0f3537131b`](https://github.com/AutomaticAI-io/earshot-relay/commit/297559750802594ff9a20b8c7f482d0f3537131b) |
| Earshot | [`60ca54a59faf4811493cb640338bdac38a202de5`](https://github.com/delorenj/earshot/commit/60ca54a59faf4811493cb640338bdac38a202de5) |

These pins name the reviewed producer, not a later documents-only commit.
Relay executable/tests/runners/OpenAPI/contract match tested integrated source
`f1cb7fab72dbd86b259522845f3e8eea8baae5aa`. EARS-86's imported pairing source,
validation tests and evidence remain unmodified. The marked relay/Earshot
`device-beacon.v1` contract SHA256 remains
`1395b2ac26636d6fa5ac01fdc8c0fca1b2766e1703560e894c2d8a4044810156`.
No source, `SPEC.md`, test script, dependency, release or EARS-73 file is changed
by this checkpoint. A path allowlist, complete non-evidence Git-blob comparison,
review-report hashes, local links, shell-fence syntax and Git whitespace checks
qualify the documentation delta; unchanged runtime tests are not claimed as new
execution by the evidence worker.

## Independent final approvals, preserved verbatim

The two sanitized reports below are byte-identical copies of the independent
reviewers' final reports, not rewritten implementer verdicts:

| Review | Verdict for both exact pins | Archived report SHA256 |
|---|---|---|
| [Final spec/security](final-spec-security-review.md) | **APPROVE PRODUCER SOURCE**; F1 and Q2 resolved; no new actionable spec/security finding established | `b79d0ff5986ce5b2f9ab352869165be17f5ae69eddf5376b9e087680c739f653` |
| [Final quality](final-quality-review.md) | **APPROVE producer/source**; Q1 and Q2 resolved; no remaining actionable quality finding established | `ce3c0b2b71eab919a26ee8cfff8f060cbfdf3ce4e7d42634547527611e3aee5a` |

Report provenance under active-profile scratch:
`ears91-final-specsec-C4mXYuly/report.md` and
`ears91-quality-2975597-21b7/quality-rereview.md`.
Relative proof/log references in each preserved report refer to its private
review root, not additional files shipped in this directory. Raw fixture keys,
enrollment tokens, signatures, TLS material, outboxes, databases and unsanitized
logs are not published. References to then-current main, pending complementary
review and an unnamed Android follow-up describe review-time knowledge; the
landed disposition and EARS-92 confirmation here supersede those status limits.
The original [worker verification record](../ears-91-protected-receipts.md)
retains the repair, integration, failures, commands and historical results.

## Final gates, attributed rather than combined

| Executor and frozen source | Actual result |
|---|---|
| Parent, exact relay `2975597…`, own guarded frozen root `ears91-parent-rn07EpE1` | **Full default suite exit 0; 1700 passed, 7 skipped, zero deselected; 256.70s**. **Generated OpenAPI check exit 0**. |
| Independent quality, exact final source | **Full suite exit 0; 1700 passed, 7 skipped; 253.44s**. Strict six-file `-vv`: **745 passed; 112.75s; exit 0**; fresh original-quiet run: **745 passed; 98.06s; exit 0**. OpenAPI and AST (75 Python files): **exit 0**. |
| Independent quality, unchanged probes and actual relay CLI compatibility | **29 passed; 7.47s; exit 0**, plus control-only startup **2 passed; 1.87s; exit 0**. Current-main DB seed/reopen **1 + 1 passed**, both exit 0. |
| Independent spec/security, exact final source | Unchanged adversarial/startup **16 passed; 13.50s; exit 0**; fixes/integration **72 passed; 10.31s; exit 0**; headers-only/OpenAPI/contracts **7 passed; 3.36s; exit 0**; actual main DB seed/reopen **1 + 1 passed**, both exit 0. |
| Worker, earlier frozen integrated source `f1cb7fa…` | Historical full suite **1700 passed, 7 skipped; 228.56s; exit 0** and strict retry **745 passed; 115.80s; exit 0**. Original results remain in the worker record; they are not replaced by the parent/reviewer runs. |

The parent command archived `297559750802594ff9a20b8c7f482d0f3537131b` into its
own 0700 root, then used the existing read-only CPython 3.12.10 environment,
`-I -B`, clean `env -i`, private HOME/HERMES_HOME/TMPDIR/cache, synthetic AWS
values, metadata disabled, no proxies, and the inspected fixture guard. Full
suite timeout was 420s; the subsequent OpenAPI timeout was 60s. The guard's
external-IP, unrelated-loopback, DNS, arbitrary-process and shell self-checks
passed. Full-suite guarded subprocess allowances are not the strict no-process
guard and neither is an OS sandbox. Parent result and elapsed time are recorded
as parent execution, not a new evidence-worker runtime run. Its output is retained
in parent execution history; the private run root retains frozen inputs and guard
records, not separate `full-suite.txt/.exit` or `openapi.txt/.exit` files.

Counts across these runs overlap and are **not additive**. The seven existing
skips remain six opt-in Docker provider cases and one private-network hook; no
skip or reference-client test is a substitute for actual CLI AC5.

### Unexplained exit 139 remains unresolved

The worker's first integrated strict invocation actually exited **139**, after
267 progress dots with no traceback or pytest summary. Its cause remains
**unclassified**: no product, interpreter, harness or environment cause was
established. It is not a pass and has not been erased by passing splits/retries,
the parent's full gate or both independent approvals. Quality independently
completed both original-quiet and verbose combined strict runs without reproducing
it, but did not explain it. Preserve the original private root
`ears91-integrated-strict-f1cb7fa-174qiyLo` for future diagnostic correlation.
The two later diagnostic exits 4 were zero-test zsh argument errors, corrected
only in invocation; they likewise remain in the historical worker record.

## AC5: owner resumption action and close gate

**Required ticket disposition: HOLD, not Done.** Producer/reference-client
fixtures do not establish the actual EARS-73 CLI's protected outbox, offline
recovery or nonblocking playback during stalled receipt transport.

The EARS-73 owner resumes its own existing lane:

- Worktree: `/home/delorenj/code/earshot/.worktrees/ears-73-linux-listener`.
- Branch: `ears-73-linux-listener`.
- Recorded resumption HEAD: `5519835ce7b991a6bbcd9d4cf1479c29e3bc0842`.
- Only that owner, in its **authorized clean lane**, checks current branch/HEAD
  and cleanliness, then runs `git -c merge.autostash=false pull --no-rebase origin main`.
  If the lane has advanced or is dirty, preserve it and reconcile with its owner;
  never reset, stash, switch, overwrite or remove another worker's work. Abort
  conflicting integration rather than resolving another owner's paths here.
- Wire the real protected outbox against the landed relay and stable enrolled
  `device-beacon.v1` contract, with exact signed event/generation binding and no
  reader/shared-token fallback. Playback work remains independent of the receipt
  transport worker; the reference client's timeout is per-I/O, not a total deadline.
- Rerun bounded, guarded **actual CLI** fixtures for accepted receipt delivery,
  identical retry/idempotency, offline then process-restart recovery, revocation
  refusal/no downgrade, and continuing playback work during a stalled receipt
  endpoint. Use disposable services, clean private HOME/HERMES_HOME/TMPDIR and
  only owned fixture ports; no host sound, live services, credentials or devices.
- Obtain independent review of the exact integrated CLI candidate. Feed its AC5
  report, exact SHA, commands, exits and limits back to EARS-91. **Close EARS-91
  only after the required AC5 evidence passes** and the parent verifies its
  remaining acceptance gates. This checkpoint does not perform those steps.

No EARS-73 file or branch is edited here and no AC5 pass is claimed.

## Tracked platform follow-ups

Parent confirmed the live board record and dependency during this checkpoint:

| Follow-up | Recorded disposition / boundary |
|---|---|
| **EARS-92 — Android beta protected ordinary-receipt adoption** | **Backlog**, linked as **blocked by EARS-91**, verified live by parent. Existing follow-up, not a duplicate to create. No Android build/device/adoption proof here. |
| **EARS-85 — macOS/Windows** | Existing platform follow-up remains pending; no desktop adoption claim. |
| **EARS-74 — iOS** | Existing platform follow-up remains pending; no iOS adoption claim. |

Naming EARS-92 satisfies identification/tracking, not Android delivery. EARS-91's
AC5 remains open regardless of producer approval and platform ticket tracking.
No board write, ticket close, deployment or claim of physical playback/hearing
is part of this documentation checkpoint.
