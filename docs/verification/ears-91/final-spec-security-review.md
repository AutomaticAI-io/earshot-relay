# EARS-91 integrated final — independent SPEC/security re-review

## Verdict

**APPROVE PRODUCER SOURCE** for relay `297559750802594ff9a20b8c7f482d0f3537131b` and Earshot docs `60ca54a59faf4811493cb640338bdac38a202de5`. F1 is resolved; Q2's repair is verified. No new actionable spec/security finding in the inspected changes or exercised boundaries. This is not release approval or a claim that every runtime failure is explained.

**Whole ticket remains incomplete:** actual EARS-73 CLI/outbox AC5 evidence and parent-named Android adoption follow-up remain open. Neither is counted as a producer failure or implied by reference-client tests.

## Exact scope and provenance

- Prior independently reviewed relay: `15d52cb9f1fd422a9d204d87ee42107d04dd157c`; prior Earshot docs: `5e6d0ff62d432c1c5a2035b9a7983e8a36fbd9b0`.
- Current relay main: `784c99c727f57a5382104280923df74e3ddee035` (EARS-86); current Earshot main: `dba9ecb81238d4d5f7a62c7daf9c60e45a48b48e`.
- Final relay includes current main by ancestry. Imported pairing.py, pairing_api.py, test_pairing_validation.py and EARS-86 evidence equal main exactly. Final executable/tests/runners/OpenAPI/contract equal worker-tested integrated checkpoint `f1cb7fab72dbd86b259522845f3e8eea8baae5aa`.
- Reviewed changes since the prior review and the final diff against current main; retained diffs in `proof/`. This includes origin initialization, identity-only raw acknowledgments, changed mock response streaming, integration of schema validation/read-only speaker admission, and contract/evidence changes. Receipt SQL/proof/generation producer bytes did not change from the prior review.
- Frozen `git archive` trees in this private root: relay 233 blobs, current main 225, Earshot 631. Every blob compared to exact Git object identity, including symlink-target bytes. Both worktrees still clean at their named heads.

## Resolved findings

**F1 — optional startup (`service.py:355–365`):** strict canonical-origin validation now gates only protected receipt initialization. Invalid pairing origins do not normalize signed authority or instantiate its journal. The original unmodified startup repro now passes for path and explicit default port. Six committed regression vectors also exercise uppercase/path/default-port with control-only and pairing-schema DBs, real CLI/config/Relay/app creation, legacy finished beacon/receipt, generic 403 for both protected routes and unchanged schema. Thus unrelated legacy startup is preserved without weakening protected origin checks.

**Q2 — acknowledgment decoding (`device_beacon_client.py:73–88`):** requests send `Accept-Encoding: identity`; unexpected encoding is refused on headers before the body reader. Raw 1024-byte iteration replaces automatic decompression. Real TLS report/disconnect tests cover exact/over 8192 bytes, length-delimited/chunked responses, absent/mixed-case identity, unexpected/duplicate/combined encoding and headers with no body. The unchanged 8176-byte gzip fixture representing 8 MiB expansion used only **97,419 / 95,222 peak traced bytes** for report/disconnect and refused with the intended encoding error. Additional independent headers-only probes cover both actions, gzip plus mixed repeated headers and combined identity; no body read, bearer fallback or prepared-event mutation.

## Independent execution

All gates ran against frozen exact final source under the inspected unchanged strict guard, clean `env -i`, private 0700 HOME/HERMES_HOME/TMPDIR/cache, fake AWS credentials, metadata disabled and no proxies. Supplied existing interpreter only: `/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears91-deps/venv/bin/python -I -B`. Guard denies subprocess/shell, external/DNS/unowned loopback and datagrams before imports; only fixture-created dynamic listeners reachable. Each gate used a new basetemp. No live service, credentials, audio, deployment, source edit, commit, push or board write.

| Gate | Actual independent result | Proof |
|---|---|---|
| **Unchanged** original adversarial file plus original startup repro | **exit 0; 16 passed in 13.50s**, zero post-self-check guard denials | `unchanged-review.txt/.exit`, `adversarial-observations.json` |
| Exact fixes and selected EARS-86 integration boundary | **exit 0; 72 passed in 10.31s**, zero denials | `fixes-integration.txt/.exit`, sanitized `fixes-integration-summary.txt` |
| Independent extra acknowledgment headers-only probes + generated OpenAPI/contract equality | **exit 0; 7 passed in 3.36s**, zero denials | `final-contract-fixed.txt/.exit` |
| **Actual current-main database** seed, separate guarded process | **exit 0; 1 passed in 1.43s** | `upgrade-seed.txt/.exit` |
| Final candidate reopens that DB | **exit 0; 1 passed in 1.34s** | `upgrade-reopen.txt/.exit` |
| Blob identity, unchanged probe hashes, main ancestry/import identity, both whitespace checks, AST | **exit 0; 75 Python files parse** | `identity-and-worker-evidence.json`, SHA256 manifests |

The 14-test original adversarial file and two-test startup repro were copied byte-for-byte; hashes match their original retained versions. The original real TLS signature/auth, channel/generation isolation, 12-way retry SQL concurrency, terminal race, rollback, restart, revocation/disconnect serialization, no shared-token fallback, closed/capped parser and read privacy assertions all still pass. No omitted generation claims replacement; legacy aggregate/device status remains separate. Disconnect still affects only that enrollment's ordinary receipt capability; one-shot and legacy behavior remain separate.

Integration-focused selection includes unknown/uninitialized speaker read-only admission and TOCTOU revoke/enrollment/signing-key changes: preliminary lookup grants no authority, transaction rechecks refuse stale identity/proof, no new provider/report effect. Upgrade preserves actual main-generated enrollment, one-shot started state, legacy finished receipt and control rows, then accepts ordinary reporting; disconnect leaves one-shot progression usable and integrity_check is `ok`.

SPEC and relay marked blocks remain byte-identical, SHA256 **1395b2ac26636d6fa5ac01fdc8c0fca1b2766e1703560e894c2d8a4044810156**. Generated real-app OpenAPI equals the committed document. Exact timeout remains explicitly per-I/O, not an absolute deadline.

## Worker combined evidence and exit 139

Inspected original retained files, not only the verification prose; copied sanitized evidence locally:

- Integrated full suite: **exit 0; 1700 passed, 7 skipped in 228.56s**. Final execution inputs equal this checkpoint. Seven skips are the unchanged six opt-in Docker provider cases and private-network hook.
- Original strict attempt: actual **exit 139**, only progress dots, no traceback or pytest summary. **Unclassified and not a pass.** No evidence identifies either a product defect or environment/harness cause; do not label it benign or erased by retry.
- Fresh unchanged strict retry: **exit 0; 745 passed in 115.80s** with the documented three deliberate offline/teardown guard denials. Documented passing split runs support the retry but are not independent or additive counts.

The abnormal exit remains a test-stability limitation; it did not reproduce in this focused independent execution. With no actionable source defect and the exact fixes/integration boundaries passing, it does **not** reverse this bounded spec/security producer approval. A recurring abnormal exit needs diagnostic ownership, not a guessed cause. I did not gratuitously rerun the full suite or all 745 historical cases; worker results are explicitly attributed, not presented as independent runs.

## Reproduction and limits

`reproduce.sh` contains exact strict-run commands, selected nodes and the two-stage current-main seed/final reopen recipe. `check_final_identity.py` captures object identities, source equality, hashes and worker evidence without importing app code. Raw fixture keys/DBs remain private; share `report.md` and sanitized proof only.

One extra reviewer-authored headers-only test file initially omitted pytest's imported `moto_endpoint` fixture: contract check passed, six setups errored before product execution. Only the scratch test import was fixed and the entire seven-test gate rerun (exit 0). This was a review-harness issue, not a candidate finding. Original adversarial/startup files were not edited.

Limits: no actual EARS-73 CLI/playback-worker AC5, Android or other platform adoption, production ingress, provider IAM, OS sandbox, deployment or human hearing established. Reference-client timeout/recovery does not prove playback nonblocking. Quality reapproval and final source/ticket actions remain with parent ownership. No repository files modified by this review.
