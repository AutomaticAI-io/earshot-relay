# EARS-91 independent QUALITY re-review — integrated exact candidates

## Verdict

**APPROVE producer/source** for relay **`297559750802594ff9a20b8c7f482d0f3537131b`** and matching Earshot contract **`60ca54a59faf4811493cb640338bdac38a202de5`**. **No remaining actionable quality finding established. Q1 and Q2 are resolved.** This is an independent re-review, not the implementer's rerun.

This is **not whole-ticket completion**: AC5 actual EARS-73 CLI/outbox recovery and stalled-endpoint playback proof remain pending. Parent must identify the separate Android beta adoption follow-up. No client adoption, deployment or audibility claim.

## Review boundary and integration

- Compared full repair/integration delta from reviewed relay `15d52cb9f1fd422a9d204d87ee42107d04dd157c` and Earshot `5e6d0ff62d432c1c5a2035b9a7983e8a36fbd9b0`.
- Archived final relay, integrated main **`784c99c727f57a5382104280923df74e3ddee035`**, and final Earshot into this private root. Verified every Git blob, including symlink target bytes: **233 / 225 / 631** respectively.
- Confirmed main ancestry; imported EARS-86 `pairing.py`, `pairing_api.py`, `test_pairing_validation.py`, and evidence match main exactly. EARS-91 source/tests/runners/OpenAPI match repaired pre-integration `d41c6ca…`; final executable/test/contract bytes match tested merge checkpoint `f1cb7fa…`. No unrelated runtime/dependency/CI change was introduced by the integration.
- Reviewed EARS-86 admission/validation integration: runtime and published request schemas remain linked; prechecks grant no authority; transaction-local revocation/key/live-binding checks remain. Both old one-shot tests and protected receipt tests ran on the combined tree.
- Shared marked wire contracts are byte-identical, SHA256 **`1395b2ac26636d6fa5ac01fdc8c0fca1b2766e1703560e894c2d8a4044810156`**. Generated OpenAPI matches the real app. Six verification shell fences pass `bash -n`.

## Findings resolved

### Q1 — legacy startup compatibility: resolved

`service.py:355–365` validates the strict pairing origin only for optional component activation. Unsupported legacy public URLs leave `device_beacons=None` rather than crash startup; canonical-origin journal failures are not swallowed. Strict signed origin semantics are unchanged.

**Unchanged original reviewer probes now pass** for path, uppercase hostname and explicit `:443`: actual `main(['serve'])` (only listen loop suppressed), health, legacy beacon and `finished` receipt reads. Separate original control-only startup probes pass. Committed regressions additionally cover both pristine control-only and existing pairing DBs, generic/no-store **403** for both protected routes, unchanged DB schema, and continued strict Pairing refusal. No downgrade or origin rewriting.

### Q2 — decompression before acknowledgment cap: resolved

`device_beacon_client.py:73–88` sends `Accept-Encoding: identity`, rejects unexpected/empty/repeated/combined content encodings on headers before body consumption, and reads bounded raw chunks without the HTTPX decoder.

**Unchanged original real-TLS reviewer probe:** same **8176-byte gzip / 8,388,608-byte expansion** now reaches only **93,820 peak traced Python bytes**, versus the prior **22,460,382**. Committed real-TLS regressions cover report/disconnect, header-only stalled encoded responses, exact-cap/over-cap length-delimited and chunked responses, identity case variants, and no authorization fallback. Raw mock fixture streams were corrected to remain unread, not to suppress acknowledgment validation.

## Independently executed checks on final frozen source

| Check | Actual result | Evidence |
|---|---|---|
| Full documented suite, explicit `tests`, no selectors | **exit 0; 1700 passed, 7 skipped; 253.44s; zero deselected** | `full-suite.txt:26–31`, `full-suite.exit` |
| Strict six-file combined `-vv` | **exit 0; 745 passed; 112.75s; zero deselected** | `strict.txt:756–757`, `strict.exit` |
| Second strict six-file combined, original quiet form, fresh root | **exit 0; 745 passed; 98.06s; zero deselected** | `strict-quiet.txt:14–15`, `strict-quiet.exit` |
| Unchanged original quality/adversarial + actual CLI/legacy probes | **exit 0; 29 passed; 7.47s** | `probes.txt:3–5,31–32`, `probes.exit` |
| Unchanged control-only startup probes | **exit 0; 2 passed; 1.87s** | `startup.txt`, `startup.exit` |
| Exact integrated-main SQLite/enrollment/one-shot seed | **exit 0; 1 passed; 1.42s** | `upgrade-base.txt`, `upgrade-base.exit` |
| Final candidate reopens that actual main-produced DB | **exit 0; 1 passed; 1.33s** | `upgrade-candidate.txt`, `upgrade-candidate.exit` |
| Real-app generated OpenAPI equality | **exit 0** | `openapi.txt`, `openapi.exit` |
| AST syntax | **exit 0; 75 Python files** | `syntax.txt`, `syntax.exit` |
| Archive/probe identity, ancestry/import invariants, contract equality, candidate-relative whitespace | **exit 0** | `provenance.txt`, `archive-manifest.json` |

Counts overlap and are **not additive**. All 745 strict cases are included in the full suite. The seven built-in skips are the one private-network Hermes-hook case and six opt-in Docker SeaweedFS/Garage cases; none was replaced with a fabricated pass.

Unchanged reviewer adversarial tests re-exercised actual SQLite pre/post-commit exceptions, durable uncertain outcomes and exact retry, post-commit disconnect/restart, eight-way HTTP retry idempotency, conflicting terminal races, disconnect serialization, generation/order preservation, real TLS acknowledgment/redirect/refusal/stall behavior and trusted-authority guards. Current-main upgrade preserved enrollment, legacy `finished` and one-shot state; protected ordinary failure did not rewrite aggregate legacy status; ordinary disconnect did not consume speaker-test capability; DB integrity was `ok`.

## Abnormal invocation and other observations

- **Worker's initial integrated strict exit 139 is real and remains unclassified.** Read its retained `strict.exit` (**139**) and partial `strict.txt` (267 progress dots, no summary/diagnostic) from `ears91-integrated-strict-f1cb7fa-174qiyLo`. It is not counted as a pass or attributed to a product, interpreter or harness cause without evidence.
- No abnormal exit reproduced independently: exact final full suite and **both verbose and original-quiet combined strict runs** completed normally under unchanged guards, using fresh private roots. Alongside documented successful worker splits/retry, this supports source approval; it does **not** explain or erase the earlier 139. Preserve it as an unresolved runner-stability observation for future correlation, not a confirmed source defect.
- `git diff --check` from prior review to final exits **2** only for preserved pytest trailing whitespace in imported `docs/verification/ears-86/red-schema.txt` (12 locations). That file is byte-identical to already-integrated main and its pre-existing quality report explicitly preserves raw red evidence. Candidate relative to main and Earshot relative to original base are whitespace-clean. Not a production or new EARS-91 finding.
- Per-I/O timeout remains explicitly documented, not a total deadline; unchanged slow-body probe confirms ~0.282s elapsed with `.15s` per-I/O configuration. Nonblocking actual Linux playback remains AC5, not inferred from this transport proof.

## Isolation and source preservation

Scratch root: `/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears91-quality-2975597-21b7` (0700).

All runtime invocations used the supplied existing CPython 3.12.10 venv read-only with `-I -B`, clean `env -i`, fresh private HOME/HERMES_HOME/TMPDIR/cache, explicit fake AWS values, metadata disabled and no proxy. Inspected runners/guards are byte-identical to the original review. Five denial self-checks passed before application imports. Full gate permits only inspected fixture process shapes/local media encoders and run-owned dynamically bound loopback; strict/probe/upgrade/startup gates deny subprocesses and unrelated network entirely. These are Python guards, not an OS sandbox.

Both strict runs recorded the same **three deliberate offline-after-owned-listener-teardown denials**; independent probes, startup and both upgrade phases recorded zero subsequent denials. No full-suite registry or run root was reused. The original reviewer scripts were copied byte-for-byte and their hashes verified, not repaired to make the final candidate pass.

No repository source, board, branch, commit, service, dependency environment, other profile, provider, device or deployment was modified by this re-review. Only private scratch archives, unchanged probe copies, logs, manifests and this report were created. Reviewed worktrees remain clean at the exact requested SHAs. This sanitized report omits fixture keys, raw enrollment tokens, signatures, outbox contents and TLS private material; do not publish private raw fixtures wholesale.

## Limits

No Python 3.11/3.13 matrix, optional Docker/provider installations, live provider/MinIO or production ingress, actual EARS-73 CLI/outbox, Android build/device, acoustic output or hearing proof. Approval is independent producer quality acceptance for these exact pins only; separate spec/security review and AC5/client coordination gates remain with the parent.
