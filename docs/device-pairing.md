# Protected speaker pairing (`pairing.v1`)

Local candidate for EARS-66. This is the relay/owner side and a Python reference
client, not an Android feature, deployment, provider IAM test or proof of sound.
It builds protected enrollment for **every scoped speaker**, reusing `control.v1`,
the EARS-65 reader handoff and `S3Writer` (pillar `belsky-doctrine`). No provider
administration runs inside the relay.

## Trust and owner workflow

The existing configured relay owner is the only approving authority. There are
no new owner roles or inferred workspace permissions. The device and channel IDs
must already exist in the immutable `control.v1` contract. `pair-start` selects
explicit channel IDs (not names); the device reader handoff must grant exactly
the corresponding channel names, including at least one non-alarm channel.

Configure `EARSHOT_RELAY_CONTROL_DB`, the writer binding and
`EARSHOT_RELAY_PUBLIC_URL` (a canonical HTTPS origin without a path, query,
userinfo, trailing slash or fragment). Start direct authenticated TLS with:

```sh
earshot-relay serve --tls-cert /private/server-chain.pem --tls-key /private/server-key.pem
```

This changes all listeners of that invocation to TLS. Preserve the established
plaintext serving behavior by omitting both flags, but pairing then fails closed.
Do not deploy these commands without separate deployment authority. The ASGI
pairing routes require actual `https` scope and the configured origin, do not trust
forwarded headers, and do not redirect. A TLS-terminating proxy forwarding HTTP
will be refused; proxy trust configuration is deliberately not added here. A
future ingress must be separately reviewed, not enabled with arbitrary
`X-Forwarded-Proto`. Use a certificate authenticated by the device's trust store
or an independently installed private CA. Never disable certificate verification.

As the trusted relay OS user, use the same protected configuration as the relay.
`$PRIVATE` is an owned `0700` directory; `$OWNER_FILE` is supplied privately by the
secret manager. Open a fresh descriptor each time. Commands never accept owner
credentials as arguments or print reader credentials:

```sh
earshot-relay admin pair-start --device speaker --channel normal --owner-fd 3 3<"$OWNER_FILE"
earshot-relay admin pair-inspect --session="$SESSION" --owner-fd 3 3<"$OWNER_FILE"
earshot-relay admin pair-approve --session="$SESSION" --fingerprint "$COMPARED_FINGERPRINT" \
  --reader-handoff "$PRIVATE/reader-speaker.json" --owner-fd 3 3<"$OWNER_FILE"
earshot-relay admin pair-revoke speaker --owner-fd 3 3<"$OWNER_FILE"
```

Use the **single** `--session="$SESSION"` argument, including the equals sign.
References retain the full base64url alphabet and 256-bit generation; they may
start with `-` or `--`. Quoting a positional reference or using `--session "$SESSION"`
alone does not protect it from option parsing. Do not discard sessions or shorten
randomness to work around the parser.

`pair-start` prints only the locator object
`{"version":"pairing.v1","endpoint":<HTTPS-origin>,"session":<opaque-reference>}`.
This exact JSON is the QR/deep-link payload contract; no credential, challenge,
public key, bearer capability, transcript fingerprint or provider handoff goes in
it. QR image generation and Android deep-link registration are not implemented.
The session reference is **not authorization**. A QR, mDNS advertisement or
advertised fingerprint cannot establish trust. An attacker with a stolen locator
can race a first claim and cause denial of service, but cannot make their key
match the legitimate device's independently displayed transcript. Do not approve
if the displays differ; start a fresh session and investigate.

The device must independently know the trusted relay HTTPS origin, exact workspace
binding, intended device ID and explicit channel entries. These are trusted owner
configuration, not fields to blindly copy from an untrusted discovery response.
`PairingClient` requires this expected binding and refuses a mismatched locator,
server binding or redirect. It disables inherited HTTP proxies/environment trust,
uses authenticated TLS, and avoids `SSLKEYLOGFILE` key logging. Its injectable
HTTP transport is for fixtures only; production callers must not replace TLS
validation with a permissive transport.

Both ends compute and show the same 128-bit transcript fingerprint (eight groups
of four lowercase hex characters). Owner inspection is authenticated locally.
The device computes its own fingerprint after authenticated TLS and verifies the
server echoed its exact transcript. **Compare both trusted displays**: pass the
device-displayed value to `pair-approve`, and the owner-displayed value to device
`redeem(compared_owner_fingerprint=...)`. Neither an advertised value nor the
server's value alone suffices. Software cannot prove a human actually compared
displays; these are explicit comparison gates, not automatic acceptance.

## Provider handoff

Consumed format is exactly EARS-65 commit
`48bd3abf31308cb83d92af70d37f2ce23e6eb624`,
`tools/provision/minio_setup.py:expected_handoffs` and `tools/provision/README.md`:
version integer `1`, provider `minio`, workspace, endpoint, region, bucket, role
`reader`, device, channel-name array, access_key and secret_key. The source is an
owner-owned single-link regular file, mode `0600` or stricter, inside an owned
`0700` directory; symlinks, duplicate JSON keys, extra fields, wrong versions,
writer files and any binding mismatch are refused. Provider endpoints are
validated as EARS-65 origins and compared using Control's canonical representation:
HTTPS `:443` and allowed loopback HTTP `:80` are equivalent to omitted default
ports. Foreign schemes, hosts, nondefault ports, credentials, paths, queries and
fragments remain refused. The original handoff is never rewritten; its exact
endpoint is retained inside the encrypted reader payload. The provisioner and recovery
journal are not imported or modified. The protected handoff is read only during
explicit owner approval; it is encrypted immediately. Only the encrypted envelope
is persisted. The control DB never contains reader credential plaintext.

The ordinary relay writer remains put-only. Pairing cannot create provider users,
expand a channel grant or make an unsupported provider equivalent to MinIO. The
owner must obtain a correctly provisioned handoff under its existing authority.
No IAM administration keys enter this protocol.

## Exact enrollment wire contract

All public calls use `POST`, `Content-Type: application/json`, at most 8192 bytes,
closed JSON objects (no duplicates or extras), no query parameters. Explicit
workspace headers must match `control.v1`. Endpoints are exempt from ordinary
bearer auth **only** to perform their own cryptographic checks: an owner, agent,
compat or beacon token cannot substitute for a device proof. Responses use
`Cache-Control: no-store` and `Pragma: no-cache`. Refusals are generic 403
`pairing_refused`; body-size failures use the existing capped-reader 413 behavior.
No sessions or reader secrets appear in ordinary status/capabilities. Every field
is checked against the endpoint's published request schema before opening SQLite;
wrong types (including integers of any size), patterns, constants and enum values
receive the same generic 403 without an ERROR log. All six endpoints first look up
the session or exact device/enrollment pair read-only, so unknown identifiers and
uninitialized pairing state never seek `BEGIN IMMEDIATE` or initialize schema.
Those preliminary checks grant no authority: the write transaction rechecks live
state, revocation and required key proofs before any protected effect.

Access logs contain path templates and status only, not bodies, raw paths or references.
Upstream proxies must also avoid body/credential logging.

Binary values use unpadded canonical base64url. JSON signing canonicalization is
Python `json.dumps(sort_keys=True,separators=(',',':'),ensure_ascii=True)` encoded
as ASCII; all protocol strings are ASCII. Creation and expiry are integer Unix
seconds to avoid cross-language float canonicalization. Exact TTL is 300 seconds
from session creation (not renewed by claim/approval). Backwards clock movement
before creation fails closed; operators must maintain a trustworthy clock and
must not restore old DB backups to revive consumed state.

1. Owner `pair-start` persists a random 256-bit reference and challenge with the
   workspace `{id,endpoint,bucket,region}`, device, sorted full channel entries,
   relay endpoint, version, `created_at`, `expires_at`.
2. `POST /v1/pairing/challenge`: `{version:'pairing.v1',session}` returns that base.
   The reference is only a lookup; this response includes no credential.
3. Device generates independent Ed25519 signing and X25519 encryption keys. Add
   `signing_key` and `encryption_key` (32-byte public keys) to the base to form the
   **transcript**. `POST /v1/pairing/claim` supplies `{version,session,signing_key,
   encryption_key,signature}`. Signature is Ed25519 over canonical
   `{version:'pairing.v1',action:'claim',transcript}`. A claim is immutable; an
   exact retry returns the same transcript and fingerprint. Changed keys fail.
4. Fingerprint is the first 16 bytes of
   `SHA256(b'earshot-pairing-transcript-v1\0' + canonical(transcript))`, hex grouped
   every four characters. Owner and device compare as above. Approval binds the
   exact full transcript and exact protected reader handoff; not merely a device
   name or public-key fingerprint supplied by discovery.
5. `POST /v1/pairing/redeem` supplies `{version,session,fingerprint,signature}`;
   signature covers canonical `{version:'pairing.v1',action:'redeem',transcript}`.
   An approved, unexpired session requires that exact signing key and compared
   fingerprint. SQLite `BEGIN IMMEDIATE` atomically enrolls this one device and
   consumes the session **before** returning. Concurrent redemptions have one
   winner. Restart does not revive consumed/expired/revoked sessions. Concurrent
   approved sessions for the same device cannot overwrite an enrolled key.
6. Response is `{version:'pairing.v1',ephemeral_key,nonce,ciphertext}`. X25519
   ephemeral exchange with the transcript's encryption key, HKDF-SHA256 with salt
   `SHA256(canonical(transcript))`, info `earshot-pairing-envelope-v1`, length 32;
   AES-256-GCM, random 12-byte nonce, AAD `canonical(transcript)`. Decrypted JSON
   is `{reader:<exact-handoff>,enrollment:<session>,test_protocol:'speaker-test.v1'}`.
   Wrong keys or altered transcripts cannot decrypt. It is still transported only
   over authenticated TLS. Encryption is not permission to use an untrusted host.

An approved session survives a normal restart until its original deadline.
A relay-origin change invalidates pending sessions. Once redemption is committed,
a lost response is not replayed, and the same device ID cannot automatically
re-enroll: reconcile/rotate the provider identity deliberately before using a
fresh control device ID. This favors non-revival over automatic recovery. There
is no API to un-revoke, reset test allowance or reissue an already enrolled key.
Private DB backup rollback is outside the hostile client threat model; protect
backup lifecycle just like the control DB and handoff.

## Exact one-shot device test contract (`speaker-test.v1`)

The enrolled Ed25519 key is the capability. No owner, unrestricted agent, shared
beacon token or newly issued bearer token is delivered to the app. Each enrollment
has **one provider PUT attempt total**, not one per retry, day or session read.
The request cannot select text, channel, speech mode, voice, tag, alarm or message
ID. It writes UTF-8 `Earshot speaker test.` as one ordinary `.say` on the first
lexicographically sorted approved non-alarm channel **name** (channel ID breaks
any tie), through the existing writer
adapter and shared rate limiter. Admission/refund and global/alarm window reads
are synchronized across normal ASGI sends and pairing worker threads; the lock
covers in-memory accounting only, never provider I/O. Other devices following
that ordinary channel may also play it; this is not private delivery or an
Autoplay lease (EARS-59).

- `POST /v1/speaker-test/send`: `{version:'speaker-test.v1',device,enrollment,
  request_id,signature}`. `request_id` is a client-generated lowercase 32-hex
  identifier, retained for every retry. Signature covers canonical
  `{version:'speaker-test.v1',action:'send',device,enrollment,request_id}`.
- Exact message identity is `msg_` plus the first 32 hex characters of
  `SHA256(canonical(['speaker-test.v1',enrollment,request_id]))`; object key is
  `<selected-channel>/<message-id-without-msg_>.say`. This is immutable and scoped
  to that enrollment. The server decides the key, never the client.
- Before any PUT, a durable `attempted` row is committed. The final authorization
  check and PUT hold the same control transaction as device revocation. Successful
  PUT and index insertion become `stored`. On failure/crash/uncertain outcome,
  state stays `attempted`, status `unknown`; **never automatically PUT again**.
  Even a crash before the PUT consumes the allowance. A successful in-flight PUT
  completes before a successful revoke; no new PUT starts after revoke succeeds.
- Exact retries (including races/restart) return the same request/message identity
  and current own result; a different request ID is refused, with no new write.
  An uncertain result is not proof of failure and is not permission to retry with
  a fresh ID. S3 SDK transport retries, if any, target the same deterministic key;
  the test dispatcher never issues a second `writer.put` call.
- `POST /v1/speaker-test/report`: same fields plus `status` in `detected`, `started`,
  `finished`, `skipped`, `failed`. Signature covers canonical
  `{version:'speaker-test.v1',action:'report',device,enrollment,request_id,status}`.
  Only the exact enrolled key can report its stored test. Identical report retries
  are no-ops; progress cannot regress or change a terminal state. Android must
  correlate the exact object key/message ID before signing; integration is later.
- `POST /v1/speaker-test/result`: send fields but signature action is `result`.
  Response for send, report and result has exactly `{version,request_id,message_id,
  state,status}`. State is `attempted` or `stored`. Status is `unknown`, `stored`,
  or that device's authenticated report. No other device list, raw beacon errors,
  provider credentials, global hints or arbitrary receipts are exposed.

Legacy shared-token beacons are intentionally **not** promoted to authenticated
one-shot test results, even if their `device` field names this speaker. Existing
ordinary messages, provider reader behavior, beacons, compat routes and receipts
retain their semantics. A signed `finished` means the enrolled client reported
completion, not that a person heard sound or that a compromised device is honest.

## Revocation and limitations

`pair-revoke` permanently prevents future pairing, approval/redemption, test
send/report/result for the control device ID, persists a tombstone and discards
pending encrypted envelopes. It is local relay revocation, **not provider-reader
revocation**. Already delivered S3 credentials are static bearer credentials, not
proof-of-possession reads. An authorized provider operator must disable/delete
that precise MinIO parent reader, inventory child accounts, and verify parent and
child denials as documented by EARS-65. No such administration is performed here.
Removing a handoff, uninstalling the app or revoking its relay test key cannot
revoke S3 access. Downloaded/offline cached audio cannot be remotely unsounded or
instantly revoked. Autoplay leases and private replies remain separate.

The control DB, trusted local OS user, private owner configuration, TLS trust and
protected handoff source are trusted. Same-user DB modification or provider admin
compromise can bypass authorization; there is no assertion otherwise. An
untrusted discovery locator cannot create trust; no TOFU or advertised-key pinning
is silently added. Independent security/spec and quality reviews of the exact
candidate are required before any completion/landing claim.
