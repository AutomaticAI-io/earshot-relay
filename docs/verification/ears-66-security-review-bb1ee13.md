# EARS-66 independent security/spec review

## Verdict: FAIL acceptance — one confirmed P2 handoff compatibility defect

**Exact candidate:** `bb1ee13a7e7b068a7389221ecc507bd6e6d13dee`  
**Base:** `7aeb625cd32ede2fc22fb4b697e15d1a884849ec`  
**Read-only worktree:** `/home/delorenj/code/earshot-relay/.worktrees/ears-66-device-pairing`  
**EARS-65 handoff source:** `48bd3abf31308cb83d92af70d37f2ce23e6eb624`, `/home/delorenj/code/earshot-relay/.worktrees/ears-65-minio-provisioner-resume-20261129`.

I did not implement this candidate. The supported enrollment/crypto, single redemption, own-device test and revocation boundaries resisted the attacks exercised below. I did **not** reproduce unauthorized credential disclosure, key replacement after approval, extra test dispatch, another device's result access, or post-revoke dispatch. Acceptance nevertheless fails AC1's exact EARS-65 interoperability requirement: an unchanged valid producer handoff can be refused. Repair and independently re-review that defect before closure. This is a compatibility failure, not a claimed authentication bypass.

No implementation, provider, Android, service configuration, board, publication, commit, push or merge changes were made. Both source worktrees remained clean and at the commits above after execution. Test code and results are confined to this profile's scratch; this file is the durable review.

## Confirmed finding

### R1 — P2: canonical control binding rejects valid EARS-65 handoffs with explicit default ports

**Candidate location:** `src/earshot_relay/pairing.py:258-262`, especially the raw endpoint equality on line 258.  
**Relevant existing normalization:** `src/earshot_relay/control.py:89-90,253-255`.  
**Exact producer contract:** EARS-65 `tools/provision/minio_setup.py:57-76,156-160`.

EARS-65 accepts `https://storage.example.invalid:443`; `endpoint_url()` retains its explicit `:443`, and `expected_handoffs()` publishes that endpoint unchanged. Control initialization accepts the same relay writer binding but canonicalizes it to `https://storage.example.invalid`, removing the default port. Pairing approval compares the protected handoff endpoint to this normalized transcript as raw strings. Consequently the exact, valid EARS-65 reader file is refused, although it describes the same authenticated origin and all other device/workspace/bucket/region/channel fields match.

**Independent reproduction, through the actual owner CLI:**

1. Import the frozen EARS-65 `endpoint_url()` and `expected_handoffs()` functions. Obtain the producer endpoint `https://storage.example.invalid:443` and generate a synthetic reader handoff using those functions, not a manually invented schema.
2. Initialize the real candidate `Control` with that endpoint in both settings and contract. Its immutable stored/transcript endpoint becomes `https://storage.example.invalid`.
3. Start and claim a real session with generated Ed25519/X25519 keys and a correct transcript possession signature. Store the exact generated handoff in a private `0700` directory, single-link regular file `0600`.
4. Invoke real `cli.main(['admin','pair-approve',ref,'--fingerprint',correct_fingerprint,'--reader-handoff',protected_path,'--owner-fd',fixture_fd])` with matching private fixture configuration and owner credential.
5. Observe exit **1**, no stdout, and `earshot-relay: administration failed` on stderr. The actual helper confirms `ControlError('reader handoff binding mismatch')`; session remains `claimed`.

Actual independently repeated output:

```text
CONFIRMED CLI pair-approve exit=1; EARS65 endpoint=https://storage.example.invalid:443 versus control transcript=https://storage.example.invalid
1 passed in 1.82s
```

The probe **passes by asserting the reproduced wrong outcome**; it is not evidence that the product behavior is acceptable. The same test also ran in the complete nine-probe group. Ordinary non-default-port EARS-65-generated handoffs successfully passed actual CLI approval, HTTP redemption and authenticated decryption in the positive exchange.

**Impact:** a legitimate owner using a producer-supported endpoint cannot finish pairing from the unmodified protected handoff. Editing a provider-generated protected artifact to make strings match is not the promised exact handoff integration and is not an acceptable operator workaround.

**Narrow correction:** compare provider endpoints using the same validated canonical representation used by Control, while continuing to reject genuinely different schemes/hosts/nondefault ports/paths. Preserve the original protected handoff rather than rewriting it. Add producer-to-consumer regression coverage using the actual EARS-65 output for explicit HTTPS `:443` (and its allowed loopback HTTP `:80` counterpart), alongside the existing foreign endpoint refusals.

**Reproduction artifacts:**

- `/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears66-security-u8RA2svn/test_independent_security.py:306-329`
- `/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears66-security-u8RA2svn/default-port-repro.txt`
- `/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears66-security-u8RA2svn/independent-final.txt`

## All six live AC

| AC | Security/spec assessment | Evidence and limit |
|---|---|---|
| **1. Versioned API/owner CLI, scoped access and protected EARS-65 handoff; key possession; exact approval binding and authenticated comparison** | **FAIL exact handoff interoperability (R1); otherwise supported boundaries passed** | Six versioned public routes and four owner commands exist. Real CLI uses owner FD authentication. Ed25519 claim/redeem proofs domain-separate actions and bind both public keys, random challenge/session, exact workspace endpoint/bucket/region, channel entries, device, relay origin and timestamps. Owner compares the locally authenticated transcript; reference client computes its own fingerprint after verified transport. Exact EARS-65-produced normal handoff succeeds; R1's valid default-port form fails. Wrong owner, handoff fields, substituted keys and wrong comparison fail. Human comparison itself remains an operational requirement, not something the software can attest. |
| **2. Locator only, nonauthorizing opaque session; 300 seconds; atomic single redemption; approved-key encryption plus authenticated TLS; discovery not trust** | **PASS within relay/reference-client scope** | Locator has only version, endpoint and reference. Possessing it cannot approve/redeem without the required independent owner comparison and enrolled signature. `TTL=300`; claim/approval do not extend it. AES-256-GCM uses X25519/HKDF-SHA256 and complete transcript AAD. Redemptions enroll and clear the envelope before returning under `BEGIN IMMEDIATE`. Independent seven-way actual HTTP race produced exactly one 200 and six 403s. Real loopback TLS exchange, unknown CA and hostname mismatch were exercised in the candidate suite. Client explicitly requires independently supplied trusted origin/workspace/device/channels, refuses redirects and disables inherited proxy trust/TLS key logging. QR rendering/discovery UI are deliberately absent; payload contract is documented. |
| **3. Hostile endpoint/redirect, stolen reference/substitution/workspace/expiry/replay/races; secret-free surfaces and restart persistence** | **PASS exercised hostile-client cases** | Independent real API tests refused hostile Host/scheme, spoofed Forwarded headers, foreign workspace, query selectors, duplicate JSON, malformed references, owner-bearer fallback, action replay, wrong signing/encryption keys and mismatched approval fingerprints. Client challenge substitution and redirects stop before a second request. Exact expiry and rollback-before-creation tests pass; an independently aged private fixture session was denied at API and reopened Control. Consumed/envelope-cleared state stayed unusable after reopening. INFO relay logs and control DB bytes contained neither synthetic reader key/secret nor owner token; relay logs also excluded session references. CLI has no reader-secret output; locator contract has no secrets, and no clipboard facility was added. Crash/power-loss, physical UI and upstream proxy logging are not proven by these tests. |
| **4. Per-device authenticated ONE bounded normal-channel test; only own result; no owner/agent app token; exact identity/retry contract before Android** | **PASS relay protocol** | Independent two-device HTTP probes enforce exact device/enrollment/signing-key separation for send/result/report. Arbitrary text/channel, alarm substitution, other request IDs and general bearer access are refused. One fixed `Earshot speaker test.` `.say`, `speech=device`, normal approved channel, deterministic request/message/object identity. Six concurrent exact HTTP retries returned the same identity with one writer invocation. Candidate tests cover uncertain PUT and restart/no-redispatch, and actual S3Writer/Moto object readback. Signed reports are tied to the exact request and key; action replay, wrong request, regressions and terminal swaps fail. Other-device legacy beacons cannot become this result. No owner/unrestricted agent token enters the encrypted payload. Android correlation/integration and human hearing are explicitly not claimed. |
| **5. Revoke future pairing/test; static S3 bearer limitation; provider disable separate; offline caches not instant revoke; Autoplay out of scope** | **PASS local revocation and documented limits** | Independent actual HTTP test held its own writer while concurrent revoke waited on the same Control transaction; after revoke succeeded, send/result/report/new pairing were all refused, including reopened Control. Independent revoke/redemption race ended in persisted `revoked`/NULL envelope and subsequent 403; pending-session revocation also passes candidate tests. Docs accurately say local tombstones cannot disable delivered static S3 credentials, require separately authorized exact provider parent/child disable-and-denial verification, and cannot revoke downloaded caches. No provider mutation or Autoplay/private-route capability was added. |
| **6. Legitimate/adversarial exchanges and independent reviews** | **Security/spec review delivered; overall acceptance not complete** | Real positive CLI/API/crypto exchanges plus independent attacks executed below. This report is independent of implementation. Separate quality review is parent-owned and not assumed here. Green stock tests do not override R1. |

Optional voice and the existing storage data-plane semantics remain outside the new capability; the test uses the established writer adapter and a normal `.say` object, not a paid TTS call or a private/Autoplay route.

## Execution evidence and isolation

Frozen `git archive` snapshots were made inside an owned mode-`0700` scratch root:

`/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears66-security-u8RA2svn`

Candidate snapshot is `candidate/`; exact EARS-65 source snapshot is `ears65/`. SHA-256 hashes for candidate pairing core/API/client and verifier matched the reviewed worktree. Source tests were not modified. All imports/execution used existing `/home/delorenj/code/earshot-relay/.venv/bin/python -I -B`, an empty environment with private HOME/TMPDIR/cache, explicit dummy AWS credentials and metadata disabled. I read `scripts/verify_pairing.py` before using it: socket/DNS/datagram guards and subprocess/shell guards install before pytest imports; only dynamically bound fixture-owned loopback ports are permitted. No fixed host endpoint, external DNS/service, paid provider, operational subprocess fallback or live configuration was allowed. Independent protocol tests use a local recording writer; stock adapter tests use disposable loopback Moto. The TLS server and Moto fixtures stopped after their runs. No running review worker remains.

| Actually executed | Result | Saved output under the scratch root |
|---|---|---|
| Guarded candidate `tests/test_pairing.py` | **35 passed in 16.91s**, exit 0 | `pairing.txt` |
| Guarded candidate `tests` | **644 passed, 119 deselected in 78.42s**, exit 0 | `all.txt` |
| Independent real-entrypoint security probes | **9 passed in 4.75s**, exit 0; includes positive exchange and R1 asserted reproduction | `independent-final.txt` |
| Independent extra expiry, revoke/redemption race, protected-file probes | **3 passed in 1.50s**, exit 0 | `extra.txt` |
| R1 standalone repeat | **1 passed in 1.82s**, exit 0; wrong outcome confirmed again | `default-port-repro.txt` |
| Candidate/base `git diff --check`; final source diffs/status | Exit 0; no output; both clean | Terminal verification |

The 119 stock deselections are real, not silently counted as passes: the reviewed verifier excludes subprocess/Docker/stdio/ffmpeg/example/crash-fixture cases and a non-owned fixed-port connection test. No guard was weakened to run them. In-process CLI/API tests, real loopback TLS and Moto did run. No true process-kill/power-loss test, real provider IAM, TLS deployment ingress, Android key storage/player integration, device audibility or independent quality verdict is asserted.

### Reproduce R1 without touching source

Use the retained frozen snapshot, private fixtures, and a **new** basetemp. Only this probe's own synthetic file/DB fixtures are created; no provider call occurs.

```sh
RUN=/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears66-security-u8RA2svn
cd "$RUN/candidate"
BASE=$(mktemp -d "$RUN/repeat-XXXXXXXX")
env -i PATH=/usr/bin:/bin HOME="$RUN/home" TMPDIR="$RUN/tmp" \
  XDG_CACHE_HOME="$RUN/cache" AWS_ACCESS_KEY_ID=ears66-fixture \
  AWS_SECRET_ACCESS_KEY=ears66-fixture-secret AWS_EC2_METADATA_DISABLED=true \
  NO_PROXY='*' /home/delorenj/code/earshot-relay/.venv/bin/python -I -B \
  scripts/verify_pairing.py -v -s -p no:cacheprovider --basetemp "$BASE/pytest" \
  "$RUN/test_independent_security.py::test_ears65_default_port_exact_handoff_contract"
```

The complete independent probes are `test_independent_security.py` and `test_extra_security.py` beside that snapshot. They drive the real CLI, API, reference client and Control/Pairing entrypoints, mocking only the remote storage boundary (apart from candidate Moto adapter proof). The exact producer handoff functions are imported read-only from the EARS-65 snapshot. The expiry-only probe ages its own disposable DB timestamps; no live or source DB is accessed.

## Remaining action

Fix R1 in an authorized implementation lane; re-run producer-to-consumer regressions and the refused foreign endpoint cases, then obtain review on the new exact commit. Keep this candidate unclosed until that and the separate quality review are resolved. Findings here are confirmed and scoped; no speculative exploit has been promoted to a blocker.
