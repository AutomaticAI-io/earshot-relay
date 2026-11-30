# EARS-86 independent quality review

**Verdict: PASS for exact candidate `fe45a4ff2eed9b47c6fe37d5cae331fe9c4d32ad`.**

No actionable correctness, maintainability, or regression finding was established in the reviewed change. All requested acceptance gates passed independently, including the full documented relay suite and the unchanged EARS-84 spec/security probes. One unsuccessful supplemental invocation is retained and disclosed below; it is not counted as a pass.

- Reviewer: independent quality subagent `sa-1-3a1278f9`; not the implementer.
- Review date: 2026-11-30.
- Base: `30e6ed6eccd3565defc442b4baa6dfea07d2dbff`.
- Implementer's tested source commit: `08bc20562000a70561d2942fe92d139d839f699d`.
- Candidate worktree: `/home/delorenj/code/earshot-relay/.worktrees/ears-86-pairing-validation`.
- Independent frozen execution tree: `/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears86-quality-0gn_oedl/tree`.

This report reviews the pinned candidate, not any later evidence commit containing this report. No production source, tests, dependency environment, board, service, device, provider, release, branch, push, or merge was modified by the reviewer. The only repository file authored is this report; the parent owns its commit and subsequent integration.

## Findings, in importance order

**No actionable candidate findings.** No repair is requested.

### Verification observation: one abnormal supplemental strict-run exit

The first combined strict invocation returned **139** after partial progress, without a pytest result, assertion failure, diagnostic stack, or final guard summary (`results/strict-targets.txt`, `.exit`). Its cause is **unresolved**; the numeric status alone does not establish an application defect, interpreter cause, or pre-existing defect. That invocation is not green evidence.

Without changing source, tests, dependencies, or guards:

- All four files passed as separate strict invocations: **369 + 35 + 24 + 16** cases.
- A verbose combined strict rerun passed **444 cases in 43.49s**.
- The documented pairing verifier passed **428 cases in 40.67s**.
- The independently run full suite had already passed on its first invocation: **1,383 passed, 7 expected skips**, no deselections.

These successful checks support the PASS verdict, but do not explain the earlier abnormal process exit. Preserve this observation if investigating future runner instability; do not claim every reviewer invocation passed.

## Source and regression assessment

### Schema validation before SQLite: satisfied for all six endpoints

`src/earshot_relay/pairing_api.py:17-55,84-101` uses the same `request_schema(action)` for runtime validation and OpenAPI. The closed-object/required checks reject missing and extra fields; existing constraints are `const`, string `type`, full-string `pattern`, and `enum`. All invalid paths raise `ControlError` before `run_in_threadpool(dispatch, ...)`, hence before constructing `Pairing` or opening SQLite. Current schemas use only those constraints; this is deliberately not a general JSON Schema engine or a new dependency.

The added **369-case** validation file tests every required field, all six actions, both integer overflow signs, booleans/other JSON types, pattern boundaries including trailing newlines, const/enum failures, schema linkage, generic refusal/no ERROR logging, and database connection sentinels. Tests exercise the real API rather than an independent reimplementation of validation.

Additional reviewer-owned raw-wire probes issued **243 malformed requests** across the six actions and every field. They included signed-64-bit boundaries and overflows, exponent overflow (`1e999`/`-1e999`), JSON booleans, a 5,000-digit integer below the body cap, and an escaped lone surrogate. Actual outcome: generic 403 for every request, **zero Pairing construction calls, zero DB calls, zero ERROR records**. This also covers parser-level refusals beyond the implementer's ordinary `json=` requests.

### Read-only speaker admission: satisfied without weakening transaction authority

`pairing_api.py:64-82` dispatches send/result/report through `Pairing.require_device`. `pairing.py:181-187,338-352,393-419` shares the exact active `(device, enrollment)` lookup and revocation tombstone check between read-only admission and the existing transaction-local authorization. Connections close on refusal and SQLite errors normalize to `ControlError`. Public dispatch uses `initialize=False`; no pairing DDL is introduced.

All three speaker endpoints were independently probed while another private SQLite connection held `BEGIN IMMEDIATE`. Unknown devices, unknown enrollment, and **both directions of a cross-pair between two genuinely enrolled devices** returned generic 403. Trace output contained SELECTs but **no `BEGIN IMMEDIATE`, DDL, or write SQL**. The control DB hash, inode, mode, mtime/ctime, and parent directory entries were unchanged. Maximum observed request latency across these checks was **0.0022s**, rather than waiting for the five-second writer timeout.

The write transactions still recheck identity, revocation, signing proof, and the live Control binding. The new nine race tests cover revoke, changed enrollment, and changed signing key after successful admission for every speaker action. Six additional reviewer cases inserted only a revocation tombstone or changed the private fixture's binding after admission: all refused, with no new provider write, attempt row, or report. Send's second authorization/PUT transaction and durable one-attempt behavior are unchanged (`pairing.py:354-391`).

A reviewer-owned full six-action HTTP/crypto flow successfully challenged, claimed, approved locally, redeemed/decrypted the exact handoff, sent, reported detected/started/finished, and read the terminal result. Send retry remained **one PUT**; revoke then refused send/report/result. Existing actual-loopback TLS, cross-thread limiter, one-winner redemption, uncertain-write, and restart checks also passed.

### Documentation and test scope

`docs/device-pairing.md:116-123` accurately describes structural validation, read-only identifier admission, and transaction-local authority. There is no protocol, credential, schema-generation, dependency, or provider-administration expansion. Existing tests were not weakened or edited. The large evidence addition is separate from the small production change. Archived pre-fix failures are explicitly labeled as red discrimination evidence, not successful tests; their preserved pytest trailing whitespace is not a production-code finding.

## Independently executed checks

All counts overlap and must not be added. Each named log is under the independent scratch root's `results/`; its sibling `.exit` preserves the command status.

| Check | Actual result | Raw log |
| --- | --- | --- |
| Full README development suite, discovery extra, `uv run --extra discovery pytest -q -p no:cacheprovider --basetemp "$RUN/tmp/full" tests` | **exit 0; 1,383 passed, 7 skipped in 173.67s; no deselections** | `full.txt` |
| Unchanged EARS-84 spec/security file, strict guard | **exit 0; 49 passed in 4.23s; zero post-self-check boundary denials** | `specsec.txt` |
| Same unchanged EARS-84 file on frozen base | **expected exit 1; 6 failed, 43 passed in 3.67s**; the six speaker device/enrollment overflows produce 500/OverflowError, and unknown speaker identities seek `BEGIN IMMEDIATE` | `specsec-base.txt` |
| New validation file, strict guard | **exit 0; 369 passed in 37.38s** | `split-test_pairing_validation.txt` |
| Existing pairing file, strict guard | **exit 0; 35 passed in 5.87s** | `split-test_pairing.txt` |
| Existing pairing regressions, strict guard | **exit 0; 24 passed in 4.21s** | `split-test_pairing_regressions.txt` |
| Existing EARS-84 regressions, strict guard | **exit 0; 16 passed in 2.67s** | `split-test_ears84_review_regressions.txt` |
| Combined strict target rerun, all four files | **exit 0; 444 passed in 43.49s; zero post-self-check boundary denials** | `strict-targets-rerun.txt` |
| First combined strict target invocation | **exit 139; incomplete; not a passing result** | `strict-targets.txt` |
| Unchanged documented `scripts/verify_pairing.py`, original pairing/regression plus new file | **exit 0; 428 passed in 40.67s; no deselections** | `pairing-verifier.txt` |
| Reviewer-owned adversarial and positive API probes | **exit 0; 16 passed in 3.72s; zero post-self-check boundary denials** | `quality-probes.txt` |
| `scripts/gen_openapi.py --check` under full-suite guard | **exit 0; no output; committed OpenAPI unchanged** | `openapi.txt` |
| AST parsing of both changed modules, new tests, preserved probe; owned source/test/doc `git diff --check` | **pass** | `syntax.json`; direct Git output |
| Pre/post archive, evidence and source manifests, original probe, import provenance, reusable venv metadata | **pass** | `provenance-before.json`, `provenance-after.json`, `environment.json` |

## Evidence and exact-source provenance

Before execution the exact candidate was captured with `git archive`, not copied from a mutable checkout. Its archive SHA-256 is:

`8e7103fc83b3fd51f4c0ab7e70072f14cf0192ab5021b37b454232dc4c5248a1`.

Pre/post comparison verified all **222 archived files**, including executable bits/symlink targets, with **zero mismatches**. Git confirms the later candidate checkpoint changes only **27 files under `docs/verification/ears-86/`** relative to `08bc205...`; source, tests, scripts, `pyproject.toml`, `uv.lock`, `openapi.yaml`, and `docs/device-pairing.md` are identical between the code and evidence commits.

All **26 entries in `SHA256SUMS`** and **10 entries in `CODE_SHA256SUMS`** match frozen bytes. The preserved EARS-84 probe is byte-identical to the actual Earshot source at `docs/verification/ears-84-relay-rereview/test_specsec_probes.py`, SHA-256:

`491d5daa0718bdbedc956718108c258b03177fc9de5716a508bc2032bee92870`.

The archived worker's full-suite result (1,383/7), schema/red-identity failures, environment/import claims, and base discrimination are internally consistent with these hashes and the independent executions above. Hashes attest bytes, not historical execution by themselves; this review independently reproduced the acceptance behavior rather than relying on the worker's PASS assertions.

Selected independent log SHA-256 values (not the implementer's logs):

| File | SHA-256 |
| --- | --- |
| `results/full.txt` | `2d45c8e9ee1a116cfc2a87af32ba73e8f26607ad1adfe1cc527032c8a6b7c49d` |
| `results/specsec.txt` | `5ff82f640f63408b25995991dc12f30e1997cdbcabdbc3b644c2faa5ecdb412b` |
| `results/quality-probes.txt` | `ea27989e78e2cf2dc3b0717d798c4d5e73d47658392e5192baf93a9f990242c3` |
| `results/strict-targets-rerun.txt` | `45a784bf1908142fe689e96facddba21398719340ec5f3ec006e1e0bc5322dd8` |
| `results/strict-targets.txt` (abnormal invocation) | `98bfe45f97c078c56eaa8a7a43a1e7f45f58db1e0b28348c8d80cd86e9ea41a6` |
| Reviewer probe `test_quality_probes.py` | `c5ae63b9cbdce4ef43029274322ad46c3d7eb6b80a0f3fc2c809ed0a6b07df4f` |

The independent scratch root also contains `REVIEW_SHA256SUMS` covering every raw check/exit and the review probe/provenance scripts. Its SHA-256 is `ea45535d3b0b36f0c305be8f9f0d2b61783a0ac1eb1ae5d0e7fd3e862c4b8e61`. Raw scratch files are ephemeral; this versioned report preserves the verdict, exact identity, results, abnormal-run disclosure, and principal evidence hashes durably.

## Isolation and limits

Guard scripts were read before execution and were not modified. The full suite followed the candidate README reproduction using `heavy`, a 600-second outer bound, `env -i`, private mode-0700 HOME/TMPDIR/cache, explicit fake AWS values, metadata disabled, no inherited credentials/proxies/TLS logging, a fresh basetemp, and `UV_NO_SYNC=1 UV_OFFLINE=true`. Dependencies were reused from `/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears86-pairing-m9wr9h8f/venv`; all **14,177 venv entries** retained their pre-run path/mode/size/mtime/symlink metadata. No sync or install was performed.

Actual runtime: Python **3.12.10**, pytest **9.2.0**, zeroconf **0.154.0**, moto **5.2.5**, FastAPI **0.165.0**, cryptography **50.0.2**. Imports resolved to the independently frozen candidate, not the venv's original editable checkout.

The unchanged full-suite guard hash is `735726d4b602cbbf31fa9682fa01669cf247239baee48f7cc459c250d82a9780`. It guards Python and inspected descendants, allowing only fixture-registered dynamic loopback listeners and inspected local command shapes; the legacy Git object directory is exposed only for the exact read-only `git archive 4206b81 src tests` fixture. Runtime records show **73 listeners, 171 inspected allowed subprocesses, and 18 refused connections** (16 redirect escapes, port 9, one closed fixture listener), with **no external DNS or operational-process refusal**. This is a Python-level guard, **not an OS sandbox**. Strict probes used `-I -B` and the unchanged no-subprocess runner with its five-boundary denial self-check.

The seven expected skips are six opt-in Docker SeaweedFS/Garage provider cases and one private-network-namespace hook case. They remain unverified, not passed. No Docker/provider IAM, production TLS/service, Android/device/acoustic playback, human hearing, deployment, release, paid-service, lint/type-matrix, or cross-Python-version proof is claimed. No configured standalone lint/type gate exists in `pyproject.toml`.
