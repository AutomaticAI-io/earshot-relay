# EARS-66 independent security/spec re-review

## Verdict: PASS for the local relay candidate; no actionable findings

- **Exact candidate:** `3d880b61f1bc2ab355bdb88085d37c3b823442d2`
- **Previously rejected candidate:** `bb1ee13a7e7b068a7389221ecc507bd6e6d13dee`
- **Original base:** `7aeb625cd32ede2fc22fb4b697e15d1a884849ec`
- **Read-only candidate worktree:** `/home/delorenj/code/earshot-relay/.worktrees/ears-66-device-pairing`
- **Exact EARS-65 producer:** `48bd3abf31308cb83d92af70d37f2ce23e6eb624`, `/home/delorenj/code/earshot-relay/.worktrees/ears-65-minio-provisioner-resume-20261129`.

R1 is independently verified repaired through the actual producer functions, owner CLI, HTTP redemption and authenticated decryption, including HTTPS `:443` and both allowed loopback HTTP `:80` forms. Q1's named-session change preserves full random-reference support. Q2's shared synchronization prevents the reproduced worker-versus-normal-send budget bypass. SQLite normalization fails closed and preserves transaction/one-attempt invariants under independently injected faults. No new security/spec defect was confirmed.

This is **independent security/spec approval of this exact local relay commit**, not a quality-review substitute, deployment/provider/phone approval, board closure or permission to publish. The parent retains acceptance and checkpoint authority and must join the separate quality re-review.

I did not implement or repair the candidate. No source files, shared environment, board, live configuration, provider credentials/IAM, phone, existing services, commits, pushes, merges or publication were changed. The only deliverables are this report and private scratch probes/results. Both source worktrees remained clean at their exact commits after testing.

## Repair verdicts and adversarial evidence

### R1 — fixed; canonical comparison does not weaken exact protected handoff binding

Reviewed `src/earshot_relay/pairing.py:249-279`, particularly `264-272`; validated existing `control.py:65-92` and the exact producer `tools/provision/minio_setup.py:57-76,156-160`.

The new comparison uses Control's validated canonical endpoint but encrypts the complete original producer JSON unchanged. EARS-65 origin-only paths and explicit-loopback-only HTTP remain enforced. Canonical equality does not accept a foreign scheme, host or nondefault port.

Independent probes invoked **the actual frozen EARS-65 producer functions**, wrote protected single-link `0600` handoffs inside `0700` fixture directories, and drove real owner `cli.main` with `--session=VALUE` and pipe-supplied synthetic owner credentials. Each exchange then redeemed through the real HTTP API, decrypted with the generated X25519 private key, compared the entire reader object to the exact producer output, compared original handoff file bytes, and refused replay:

```text
https://storage.example.invalid:443 -> CLI 0 -> HTTP 200 -> exact unchanged reader decrypted; replay 403
http://127.0.0.1:80              -> CLI 0 -> HTTP 200 -> exact unchanged reader decrypted; replay 403
http://[::1]:80                 -> CLI 0 -> HTTP 200 -> exact unchanged reader decrypted; replay 403
https://storage.example.invalid:9443 -> CLI 0 -> HTTP 200 -> exact unchanged reader decrypted; replay 403
```

HTTP provider origins were fixture-only, with the existing explicit `EARSHOT_RELAY_ALLOW_HTTP_S3=1` disposable-test opt-in. No connection was made to these endpoint values; enrollment still required the configured HTTPS relay origin.

A separate real owner-CLI probe refused **22 hostile handoff endpoint variants**, always exit 1, empty stdout, exactly generic administration stderr, unchanged `claimed` state and HTTP redemption 403. Variants included foreign scheme/port/host, suffix host, userinfo, nonroot/dot/double-slash/encoded paths, query, fragment, zero/overflow/empty ports, backslash, newline, NUL, trailing-dot/encoded hostname and foreign loopback bindings. Restoring the genuine protected artifact then succeeded. Candidate regressions independently covered another 12 hostile variants.

The committed pure producer fixture was independently compared by AST source segments to the frozen actual producer; both functions were byte-identical:

```text
endpoint_url      a87731628bce2aa144cfb83d4bb1a9db7ebd301710466cfc49e4aac2205e662b
expected_handoffs ca25e71dbb310656a10b109f44974544d956c5a95c4679177a72c042f1badcb1
```

### Q1 — fixed; actual CLI supports leading `-` and `--` without entropy reduction

Reviewed `src/earshot_relay/admin.py:103-109`, unchanged random generation at `pairing.py:202-207`, and executable examples at `docs/device-pairing.md:41-52`.

Independent deterministic probes replaced only session/challenge randomness for five prefixes (`-`, `--`, `_`, `A`, `0`). They asserted two full 32-byte generation requests, then drove actual CLI start, inspect and approval plus real HTTP claim/possession redemption. All passed. No parser logic or pairing authorization was mocked. The docs correctly require the **single argument** `--session="$SESSION"`, including `=`; neither quoted positional syntax nor a separated option/value is claimed safe for arbitrary generated leading dashes. The original unpublished positional interface is intentionally replaced, not silently supported. Owner-FD authentication and generic error handling remain intact.

### Q2 — fixed; shared accounting is atomic across pairing and established traffic

Reviewed `src/earshot_relay/service.py:84-155`, actual normal send/reservation/refund callers, compat remaining/header callers, and `pairing.py:338-348`. One shared reentrant lock covers the compound global/alarm admission and its windows' direct reads and refunds. It is not pairing-local. No lock is held across provider I/O or an await, and no operational caller bypasses these helpers by editing the event deque directly.

Independent real-API reproduction injected only a monotonic clock preemption at the pairing worker's third clock call, after admission checks and before stamp append. A normal authenticated `/v1/messages` request reached the same real limiter while paused and was confirmed blocked before release. After release:

```text
normal HTTP=429; pairing HTTP=200 stored; writes=1; events=1; exact retry does not PUT
```

This independent test, the candidate API race regression, and the eight-thread compound global/alarm/refund regression were repeated in three separate guarded runs: **3 passed** in **2.34s**, **3.08s**, and **2.90s**. The API race also passed in the broad, dedicated and independent groups.

An additional independent actual HTTP sequence verified a synthetic storage-adapter failure refunds both global/alarm budgets; an alarm-limit refusal consumes no global slot; pairing can use the final legitimate global slot; subsequent normal traffic gets 429. This exercises the existing data plane, not a reimplementation of the limiter.

### SQLite normalization — safe refusal, rollback and uncertain-attempt behavior preserved

Reviewed `pairing.py:154-173`: only `sqlite3.Error` at connection/schema initialization is normalized to the existing safe `ControlError`. It does not swallow authorization errors into success or add retries.

Independent bounded real SQLite probes:

- Held `BEGIN EXCLUSIVE` on the fixture Control DB, shortening only the API connection busy timeout to 50ms. Actual send/result/report each returned exactly generic **403 `pairing_refused`**, with no writer call. After unlock, exact send succeeded once; retry did not write again. Candidate challenge lock/recovery test also passed.
- A SQLite trigger aborted the redemption `consumed` update. Actual HTTP returned 403, enrollment insertion rolled back and the session remained `approved` with its encrypted envelope. After removing only that fixture trigger, exactly one redemption succeeded and replay was 403.
- A SQLite trigger aborted the test `stored` update **after PUT**. HTTP returned safe 403. Reopening Control and retrying the exact request returned `attempted/unknown` with **one total writer call**, not a second dispatch.

These are fixture fault injections through actual entrypoints, not production DB modification or real process-kill/power-loss proof.

## All six live AC

| AC | Independent assessment on this exact commit |
|---|---|
| **1. Versioned pairing API/owner CLI, scoped/protected EARS-65 handoff, possession, exact key/workspace/bucket/channels/session and authenticated comparison** | **PASS, relay scope.** R1 and Q1 now work through actual producer/CLI/API exchanges. Strict reader file/type/field/binding checks persist. Ed25519 proofs bind both keys and the complete immutable transcript; action replay and key replacement are refused. Owner inspection is locally authenticated and the reference client computes/compares its own transcript after trusted TLS. Human comparison is an explicit operational requirement, not a claimed machine-attested fact. |
| **2. Locator only, opaque nonauthorizing reference, 300-second lifetime, atomic single redemption, approved-key encryption plus authenticated TLS, discovery not trust** | **PASS.** Locator contains only version/endpoint/session. Stolen reference cannot approve or redeem without exact proof and trusted comparison. TTL remains 300 seconds without claim/approval renewal. X25519/HKDF-SHA256/AES-256-GCM binds the full transcript as AAD. Seven concurrent independent HTTP redemptions produced one 200 and six 403s; consumption/envelope deletion persisted. Candidate's real loopback TLS client/API exchange, unknown-CA refusal and hostname refusal ran successfully. QR/deep-link payload is specified; image/UI implementation is explicitly absent. |
| **3. Hostile endpoint/redirect, stolen reference/substitution/workspace/expiry/replay/races, secret-free surfaces, restart persistence/no revival** | **PASS exercised boundaries.** Independent attacks refused wrong scheme/Host/Forwarded/workspace/query, duplicate JSON, malformed references, general owner-bearer fallback, substituted keys and wrong action signatures. Client refuses redirect follow-up and changed expected binding. Exact expiry/clock rollback and aged fixture expiry refuse; reopened consumed/expired/revoked state cannot redeem. Positive exchange checked synthetic reader key/secret absence from DB bytes and relay INFO logs, and owner/session absence from relay logs. CLI approval prints no secret; no clipboard facility is added. Upstream logging and real UI handling remain deployment/Android responsibilities. |
| **4. Per-device authenticated ONE bounded normal-channel test, only own result, no owner/agent app token, exact request/message retry identity before Android** | **PASS relay protocol.** Q2's shared budget now holds. Two-device independent API attacks could neither dispatch as another enrollment/device nor access its results/reports. Arbitrary text/channel/alarm/body fields, different request ID and general relay bearer access refuse. One fixed ordinary `.say`, deterministic exact request/message/object identity, one dispatcher writer call, exact retry/race/reopen stability and terminal-report monotonicity passed. Candidate actual S3Writer/Moto readback ran. Signed completion is only that client's report, not human hearing; Android exact-key correlation is a documented future integration requirement. |
| **5. Revoke future pairing/test, accurate static S3 bearer/provider-disable/offline-cache limits, Autoplay out of scope** | **PASS local behavior and contract.** Independent in-flight writer/revoke serialization, revoke/redemption race and post-revoke send/result/report/new-pairing refusal passed, including reopened Control. Pending encrypted envelopes clear and tombstones persist. Docs distinguish local revocation from separately authorized precise MinIO parent/child disable-and-denial verification; delivered static S3 credentials and cached audio are not instantly revoked. No provider disable or Autoplay/private-route mechanism was added or exercised. |
| **6. Legitimate/adversarial exchanges and independent reviews** | **Security/spec review PASS delivered here.** Positive exchanges and independent adversarial/fault tests actually ran, not merely stock suite assertions. This reviewer did not implement the candidate. Separate independent quality re-review and final parent acceptance are not asserted by this report. |

Optional voice remains optional; the one-shot path stays fixed device speech and uses the existing writer adapter. Shared limiter synchronization is a safety repair to existing accounting, not a data-plane permission expansion. Existing ordinary/compat/scoped/service tests and five explicit process-free TTS regressions passed.

## Actual checks and provenance

Private run root: `/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears66-security-rereview-ZFJ0FQ8V`.

`candidate/` is an exact `git archive` of `3d880b61f1bc2ab355bdb88085d37c3b823442d2`. All **133 committed files** were compared to the worktree after execution: **zero mismatches**. `ears65/` is a separate read-only archive of the pinned producer file. Candidate worktree HEAD/status and EARS-65 HEAD/status were checked before and after; both clean. The unchanged archived original security review matched its original scratch report SHA-256 `ac5213a06c71ba23dee9d43c0e01e079edcd84eb51b0ef80cdf9dd81111c3a8a`.

| Actually executed independently | Actual result | Run-root evidence |
|---|---|---|
| Exact guarded candidate pairing + repair suites | **59 passed in 35.64s**, exit 0 | `pairing.txt` |
| Exact guarded candidate full `tests` | **668 passed, 119 deselected in 101.32s**, exit 0 | `all.txt` |
| Three independent security probe modules, final corrected harness | **27 passed in 15.18s**, exit 0 | `independent-final.txt` |
| Isolated producer/refund probe recheck | **5 passed in 3.63s**, exit 0 | `probe-corrections.txt` |
| Three bounded cross-thread race/refund repeats | **3 passed** each, **2.34s / 3.08s / 2.90s**, exit 0 | `race-1.txt` through `race-3.txt` |
| Five inspected process-free normal TTS cases under identical safety preamble | **5 passed in 6.08s**, exit 0 | `tts.txt` |
| Final committed-file byte comparison | **133 files; mismatches=[]** | Terminal evidence |
| Repair diff whitespace excluding exact archived historical reports; final worktree diffs/status | Exit 0, no output; exact HEAD confirmed | Terminal evidence |

The dedicated/full stock suites overlapped in time and used separate owned basetemps and ephemeral fixture ports; independent probes and their final repeat ran after completion. No stock failure occurred.

**Encountered probe issues, retained honestly:** the first independent group returned **3 failed, 24 passed in 14.67s** (`independent.txt`). Two HTTP `:80` owner-CLI probes omitted the existing disposable HTTP-S3 config opt-in and failed before approval; one storage-refund probe injected raw `OSError`, which the TestClient re-raised rather than yielding the expected adapter error response. I corrected only the private harness: explicit test-only HTTP opt-in and the adapter's actual `StorageError` boundary. The isolated five-case recheck and complete 27-case group then passed. Candidate source/tests/verifier did not change, no guard was relaxed, and these harness failures are not presented as product defects or erased by a blind retry.

### Safety and exclusions

All runtime checks used the existing `.venv/bin/python -I -B`, clean `env -i`, private HOME/TMPDIR/cache, explicit dummy AWS credentials, metadata disabled, and the reviewed candidate verifier's unchanged socket/DNS/datagram/subprocess/shell guards **before importing application/tests**. Only dynamically owned loopback Moto/TLS/TTS fixtures could connect. No example storage endpoint or other live port was contacted. Independent tests replaced only remote storage with a recording/failing writer, token randomness for deterministic CLI prefixes, the monotonic clock for preemption, or disposable DB state/timeout/triggers for faults. Actual CLI/API/crypto/authorization/admission code was exercised unmodified.

The five supplementary TTS cases were `test_voice_override_and_no_leadin`, `test_device_speech_still_default_with_tts_configured`, and all three `test_tts_failures_never_fall_back` variants. Their wrapper runs the **entire exact verifier safety preamble** and only these inspected cases, bypassing coarse whole-file selection but not any safety boundary. No subprocess was allowed.

The broad **119 deselections are not passes**. Five were separately run as above, so **114 distinct repository cases remain unexecuted** in this re-review: subprocess CLI/stdio/crash, ffmpeg, Docker/operational integration and other coarse-selected cases. This review does not prove actual process-kill/power-loss durability, live provider IAM/revocation, deployed TLS ingress/proxy trust, Android keystore/player/QR integration, device audibility or human fingerprint comparison. All spawned fixture servers terminated with the tests; no review worker remains running. Cleanup touched only owned fixtures.

## Bounded reproduction

The retained independent probe modules are `test_independent_security.py`, `test_extra_security.py`, and `test_repaired_boundaries.py` in the run root. They preserve the old review's hostile tests with only named-session syntax adapted and R1's wrong-outcome assertion replaced by actual success/decryption/replay assertions. New tests cover the repaired shared boundaries. To repeat without source writes, use a new pytest basetemp:

```sh
RUN=/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears66-security-rereview-ZFJ0FQ8V
cd "$RUN/candidate"
BASE=$(mktemp -d "$RUN/recheck-XXXXXXXX")
env -i PATH=/usr/bin:/bin HOME="$RUN/home" TMPDIR="$RUN/tmp" \
  XDG_CACHE_HOME="$RUN/cache" AWS_ACCESS_KEY_ID=ears66-fixture \
  AWS_SECRET_ACCESS_KEY=ears66-fixture-secret AWS_EC2_METADATA_DISABLED=true \
  NO_PROXY='*' /home/delorenj/code/earshot-relay/.venv/bin/python -I -B \
  scripts/verify_pairing.py -v -s -p no:cacheprovider --basetemp "$BASE/pytest" \
  "$RUN/test_independent_security.py" "$RUN/test_extra_security.py" \
  "$RUN/test_repaired_boundaries.py"
```

**Remaining security/spec findings: none.** Parent may preserve this report in the local checkpoint and combine it with the independent quality verdict; this report performs no acceptance/board/publication mutation.
