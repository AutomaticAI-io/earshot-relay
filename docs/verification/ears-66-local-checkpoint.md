# EARS-66 local checkpoint — review candidate, not final acceptance

## Boundary and outcome

Protected enrollment for every scoped speaker is implemented locally (pillar
`belsky-doctrine`: Build LEGO, Not Statues). Existing `control.v1` binds workspace,
provider endpoint, bucket, region, channel entries and devices. Existing relay
owner authentication is the only approval authority. No new owner permissions
were invented. The existing provider adapter writes the bounded normal test.

- Authorized worktree: `/home/delorenj/code/earshot-relay/.worktrees/ears-66-device-pairing`
- Branch: `ears-66-device-pairing`
- Base: `7aeb625cd32ede2fc22fb4b697e15d1a884849ec`
- Exact review commit: the commit containing this checkpoint; resolve with
  `git -C /home/delorenj/code/earshot-relay/.worktrees/ears-66-device-pairing rev-parse HEAD`.
- Full wire, crypto, retry and revocation contract: `docs/device-pairing.md`.
- Original review candidate: `bb1ee13a7e7b068a7389221ecc507bd6e6d13dee`.
  Independent security/spec and quality reviews **requested changes** (R1, Q1,
  Q2); their exact reports are preserved below. This checkpoint's containing
  commit is the repaired local candidate, **pending new independent reviews**.
  Local tests are not reviewer approval, production acceptance or device proof.
- Repair details, commands and actual outcomes:
  [`ears-66-review-repairs.md`](ears-66-review-repairs.md).
- Unmodified independent reports for the original commit:
  [`ears-66-security-review-bb1ee13.md`](ears-66-security-review-bb1ee13.md) and
  [`ears-66-quality-review-bb1ee13.md`](ears-66-quality-review-bb1ee13.md).

No push, main merge, other-worktree modification, board write, publication,
provider/IAM mutation, real credential access, existing-service restart,
deployment or phone installation was performed. EARS-65 was consumed read-only:
`/home/delorenj/code/earshot-relay/.worktrees/ears-65-minio-provisioner-resume-20261129/tools/provision/README.md`
and `minio_setup.py:expected_handoffs` at protected handoff commit
`48bd3abf31308cb83d92af70d37f2ce23e6eb624`. No provisioner runtime or commits were
integrated. Original tests construct explicit dummy handoffs matching that versioned
contract; repair regressions additionally execute byte-identical pinned producer
functions from `tests/fixtures/ears65_handoff_contract.py`, without importing any
provider administration code. They do not pretend to provision real readers.

## Reproduce safely

Use an existing uv-managed environment read-only; do not sync into a shared
`.venv`. The environment used here already contains this lockfile's cryptography
50.0.2 and the relay's test dependencies. Python `-I` clears inherited Hermes
`PYTHONPATH` shadowing, and `-B` disables bytecode writes (environment flags alone
are ignored by `-I`). Source is bootstrapped explicitly by the verifier.

The verifier starts before test imports. It blocks outbound DNS and connections,
permits only loopback ports bound by this fixture process, blocks datagram
sendto, operational subprocesses and shell fallback, and asserts dummy AWS
credentials plus metadata disabled. Moto and the disposable TLS listener bind
OS-assigned loopback ports and stop after tests. No fixed host service is an
allowed fallback. HOME, TMPDIR, cache and pytest basetemp are private active-profile
scratch. A new basetemp is important: pytest removes its supplied basetemp.

```sh
cd /home/delorenj/code/earshot-relay/.worktrees/ears-66-device-pairing
export TMPDIR=/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch
RUN=$(mktemp -d "$TMPDIR/ears66-reverify-XXXXXXXX")
mkdir -m 700 "$RUN/home" "$RUN/tmp" "$RUN/cache"
PY=/home/delorenj/code/earshot-relay/.venv/bin/python
run_guarded() {
  env -i PATH=/usr/bin:/bin HOME="$RUN/home" TMPDIR="$RUN/tmp" \
    XDG_CACHE_HOME="$RUN/cache" AWS_ACCESS_KEY_ID=ears66-fixture \
    AWS_SECRET_ACCESS_KEY=ears66-fixture-secret AWS_EC2_METADATA_DISABLED=true \
    NO_PROXY='*' "$PY" -I -B scripts/verify_pairing.py "$@"
}
run_guarded -q -p no:cacheprovider --basetemp "$RUN/all" tests
run_guarded -q -p no:cacheprovider --basetemp "$RUN/pairing" tests/test_pairing.py
# Optional: regenerate the checked-in API only in this authorized worktree.
# run_guarded --generate-openapi
unset PYTHONPATH PYTHONHOME
uv lock --check --offline --cache-dir "$RUN/uv-cache"
git diff --check
```

### Original candidate execution (superseded by review repairs)

The results in this section are the original implementation run, not a claim
that its later independent review passed. R1/Q1/Q2 were real defects despite
these green runs. The repaired candidate's fresh execution, deterministic
regressions and preserved review reports are in `ears-66-review-repairs.md`.

Executed the commands above with private run root
`/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears66-proof`, and basetemps
`final-all` and `final-pairing`. Exact terminal summaries:

```text
644 passed, 119 deselected in 89.78s (0:01:29)
35 passed in 15.63s
Using CPython 3.12.10
Resolved 87 packages in 1ms
```

All four checks exited zero. `git diff --check` produced no output.
Full final pytest output is retained privately at:

- `/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears66-proof/final-all.txt`
- `/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears66-proof/final-pairing.txt`

`openapi.yaml` was actually generated through the same guarded process; the
committed/generated contract comparison is included in the 644 passing tests.
The lockfile already held cryptography transitively; this candidate declares it
directly and updates only the root dependency metadata. Offline UV check validates
that exact graph without network, downloads or shared-environment modification.

### Isolation exclusions and encountered issues

The full repository suite is **not** claimed as unconditionally passing: 119
cases are deliberately deselected by `scripts/verify_pairing.py`, which reports
pytest's actual deselection count. Suites that invoke subprocesses (Docker,
examples, hook subprocesses, stdio MCP, owner CLI subprocess/crash fixtures,
ffmpeg) are outside this guarded lane. Additionally excluded are the real-base
archive/crash subprocess probe, documented admin FD shell test, legacy/scoped
stdio tests, the fixed-port unreachable CLI probe, and five indirect ffmpeg
cases in ElevenLabs/Gemini. Pairing's own CLI is exercised through the real
in-process `main`, and its real TLS fixture uses no subprocess.

Initial broad runs found these guard interactions rather than opening a live
fallback: one fixed `127.0.0.1:9` CLI probe was refused by the owned-port guard;
five indirect ffmpeg tests were refused by the subprocess guard. They were
explicitly added to the exclusion set, then the broad guarded suite reran green.
No ffmpeg, host-port, Docker or subprocess bypass was allowed. An initial
`uv lock --offline` against a new empty scratch cache could not resolve packages;
using the already locked transitive cryptography version and root metadata update
made `uv lock --check --offline` resolve the exact graph in 1 ms. No network
installation was substituted. Inherited Hermes PYTHONPATH initially shadowed
pydantic's binary extension; `-I -B` with the existing uv environment fixed the
actual import path, not an invented dependency result.

## AC evidence map

### 1. Versioned API, owner approval and exact key/workspace binding

`Pairing`, the six public POST routes, four owner CLI commands and
`PairingClient` implement `pairing.v1` / `speaker-test.v1`. Ed25519 possession
proof signs both independent public keys plus the complete immutable transcript.
Owner authenticates locally through the existing descriptor/getpass path,
compares the device-displayed fingerprint and supplies the protected exact
reader handoff. Device compares the authenticated owner display before signing
redemption. No agent token is issued to the device.

Passing tests: `test_legitimate_encrypted_exchange_and_no_plaintext_persistence`,
`test_owner_cli_actual_entrypoint`, `test_opaque_locator_no_authority_and_owner_required`,
`test_real_authenticated_tls_exchange_and_hostname_refusal`, and nine exact
handoff binding cases. The TLS test actually validates a generated test CA,
exercises HTTP claim/redemption, decrypts the envelope and rejects an untrusted
CA and hostname mismatch. Human comparison itself cannot be proven by software;
both explicit gates are exercised, not waived.

### 2. Nonauthorizing locator, five minutes, atomic encrypted redemption

Locator has only version, verified-later endpoint and opaque session reference.
No QR renderer/Android link handler is added, but exact QR/deep-link payload is
specified and enforced by the reference client. Sessions expire at creation+300
integer seconds; owner approval cannot renew them. SQLite `BEGIN IMMEDIATE`
commits consumption and clears the envelope before returning. X25519 +
HKDF-SHA256 + AES-256-GCM encrypts to the approved encryption key with the full
transcript as AAD; transport additionally requires authenticated HTTPS.

Passing tests: locator closed-field assertion, exact five-minute expiry and
clock rollback, six-way redemption race with one winner, approved restart,
wrong-key/changed-AAD decrypt refusal, real TLS exchange, and CLI TLS wiring.

### 3. Hostile exchanges, privacy and persistent replay refusal

Wrong endpoint, redirect, workspace, channel/bucket/region, stolen reference,
first-claim theft, signing or encryption key substitution, claim-as-redeem,
wrong comparison, expiry, replay and conflicting same-device enrollment all
fail closed. Locator theft can cause denial of service, not authorization.
Consumed/revoked rows and enrollment uniqueness survive normal restarts.
Changed relay origin invalidates pending sessions. Reader credentials remain
only in the protected handoff source, in transient process memory and in an
encrypted envelope. Ordinary status and capabilities were not expanded.

Passing tests include `test_key_substitution_and_stolen_session_cannot_approve_or_redeem`,
`test_stolen_locator_first_claim_is_denial_only`,
`test_restart_and_raced_redemption_single_winner`,
`test_conflicting_sessions_cannot_replace_enrolled_key`,
`test_client_rejects_redirect_untrusted_locator_and_workspace`,
`test_api_strict_body_wrong_workspace_no_bearer_fallback_and_no_secrets`, and
`test_changed_relay_origin_invalidates_pending_session`. INFO access logs are
captured and checked for session reference, tokens, handoff secrets and hostile
body values; DB bytes are checked for reader credential plaintext.

### 4. One bounded normal test, exact identity/retry and own result

Each enrolled key gets one durable provider PUT attempt for fixed
`Earshot speaker test.` text, `speech=device`, on its first sorted approved
non-alarm channel. There is no arbitrary payload/channel/receipt endpoint or
bearer capability. Deterministic request/message/object identity is specified
before Android integration. An uncertain durable attempt is never redispatched,
even after restart/races. Final authorization and PUT serialize with revoke.
Only the enrolled device can sign its per-device test report; legacy shared-token
beacons cannot authenticate this result. Result has only protocol version,
request ID, message ID, attempt state and its own signed status.

Passing tests: `test_one_bounded_test_retry_identity_and_only_own_device`,
`test_raced_test_and_uncertain_put_never_redispatch`,
`test_actual_s3_adapter_writes_one_normal_object_and_retries_do_not_put`,
`test_authenticated_report_api_rejects_other_device_replays_and_regression`, and
`test_signed_report_wrong_request_and_terminal_change_refused`. The adapter test
uses actual boto3/S3Writer PUT against disposable loopback Moto and reads the
exact stored object back. This is adapter proof, not real provider IAM or sound.

### 5. Revocation and accurate provider-reader limitations

Persistent device tombstones reject new pairing, approval/redemption and test
send/report/result. In-flight PUT holds the revoke transaction; successful revoke
cannot race a later PUT. Pending envelopes are discarded. No provider user is
disabled by this local operation. Docs explicitly require separately authorized
MinIO parent/child revocation and denial verification; delivered S3 credentials
remain static bearer credentials. No PoP storage reads, instant offline-cache
revocation or Autoplay lease claim is made.

Passing tests: future-pairing/test restart refusal, pending session revocation,
post-revoke result refusal, and `test_revoke_pending_approval_and_inflight_write_serializes`.
Provider revocation itself is not tested here: it belongs to EARS-65's protected
provider lane and requires separate live/local-provider authority.

### 6. Legitimate/adversarial exchanges and independent review

The original 35 pairing tests and 24 deterministic repair regressions pass (59
total), including actual TLS, adapter/Moto readback, canonical producer handoffs,
full-alphabet CLI and concurrent shared-budget admission/refund. The repaired
broad guarded suite has 668 passes and 119 explicit deselections. The original
independent reviews requested R1/Q1/Q2 changes; exact reports and new execution
are in `ears-66-review-repairs.md`. Parent must obtain **new** independent
security/spec and quality approval on this checkpoint's containing commit. This
checkpoint does not label the ticket Done or claim those reviews passed.

## Owned paths and remaining limits

Created: `src/earshot_relay/pairing.py`, `pairing_api.py`, `pairing_client.py`,
`tests/test_pairing.py`, `scripts/verify_pairing.py`, `docs/device-pairing.md`,
this checkpoint. Modified: `src/earshot_relay/admin.py`, `api.py`, `cli.py`,
`pyproject.toml`, `uv.lock`, generated `openapi.yaml`, `docs/scoped-access.md`,
`README.md`. The review repair additionally touches only the shared limiter
helper in `src/earshot_relay/service.py` (explicitly authorized cross-callsite
fix), adds `tests/test_pairing_regressions.py` and the pinned producer contract
fixture, and persists both independent reports plus `ears-66-review-repairs.md`.
No provider tool, Android or unrelated product source was edited.

Device/test outcomes are signed client reports, not human hearing. Other
speakers following the normal test channel may play the same object. Lost
redemption responses and uncertain test outcomes deliberately do not auto-reissue
or auto-resend; operator reconciliation/rotation is required. Device key storage,
Android integration, discovery UI/QR rendering, proxy deployment, real provider
IAM, hardware playback and reviewer approval remain outside this local candidate.
Trusted-owner DB backup rollback, same-user mutation and compromised provider
administration are not hostile-client guarantees; protect those boundaries.
