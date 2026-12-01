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
The request cannot select text, speech mode, voice, tag, alarm or message
ID. It writes UTF-8 `Earshot speaker test.` as one ordinary `.say` on one approved
non-alarm channel, through the existing writer adapter and shared rate limiter.
Which channel (EARS-93): the relay does not know which channels the phone follows
(the follow choice is local), so the phone names it. The rule on both sides is
**the first, by channel name (channel ID breaks any tie), of the transcript's
non-alarm channels that the phone follows**. If the phone follows none, the app
refuses before contacting the relay and says so in plain words ("No allowed
channel followed; follow or add a non-alarm channel"). The relay accepts a named
channel only if it is a channel name in the enrollment transcript, is not `alarm`
or `replies`, and is configured on this relay; otherwise it refuses
(`test channel unavailable`) and writes nothing. When no channel is named, the
relay keeps the legacy choice: the first non-alarm transcript channel by
(name, ID). Admission/refund and global/alarm window reads
are synchronized across normal ASGI sends and pairing worker threads; the lock
covers in-memory accounting only, never provider I/O. Other devices following
that ordinary channel may also play it; this is not private delivery or an
Autoplay lease (EARS-59).

- `POST /v1/speaker-test/send`: `{version:'speaker-test.v1',device,enrollment,
  request_id,[channel],signature}`. `request_id` is a client-generated lowercase 32-hex
  identifier, retained for every retry. `channel` is optional and matches the relay
  channel-name pattern `^[a-z0-9][a-z0-9_-]{0,31}$`. Signature covers canonical
  `{version:'speaker-test.v1',action:'send',device,enrollment,request_id}`, plus
  `channel` when the request carries it, so a named channel cannot be swapped,
  added or dropped in flight. Without `channel` the signed bytes are exactly the
  pre-EARS-93 ones, so 0.1.21 and 0.1.22 phones keep working. An app names the
  channel only when its choice differs from the legacy default, so a phone that
  follows the default also works against a relay that predates the field. The
  chosen channel is stored with the durable attempt; an exact retry must resolve
  to the same channel (a retry whose named or default channel differs is refused
  with no write). `result` and `report` requests are unchanged and carry
  no `channel`.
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

## Protected ordinary receipt transport

The following `device-beacon.v1` contract is shared with Earshot `SPEC.md`.
Existing enrollment and one-shot speaker-test rules above are unchanged.

<!-- device-beacon.v1-contract:start -->
## Protected ordinary playback reports (`device-beacon.v1`)

This is the shared relay/reference-client transport for **every `pairing.v1`
enrolled client**, not Linux-only authorization. An authenticated report means
that the enrolled client reported a phase. It is **not** independent evidence of
an S3 read, actual output routing, sound, attention, or a person hearing anything.
Legacy shared-token beacons never establish paired-device proof.

### Transport and authorization

- Report: **`POST /v1/device-beacons`** at the exact independently trusted,
  configured relay HTTPS origin. No trailing slash or query. TLS verification is
  mandatory; the relay requires actual ASGI `https` and that exact Host/origin,
  and ignores `Forwarded`/`X-Forwarded-*`. A proxy forwarding plaintext is refused.
- Receipt initialization is optional: legacy public URLs accepted by the relay
  parser but not canonical pairing HTTPS origins (including paths, uppercase
  hosts and explicit default ports) leave ordinary protected receipts disabled.
  Both protected routes then return generic `403` without modifying their
  journal or normalizing a signed origin; unrelated relay startup, scoped
  status/sends, legacy beacons and receipts keep their established behavior.
- The `pairing.v1` enrolled Ed25519 key is the only capability. The relay checks
  exact device, enrollment/session, full workspace `{id,endpoint,bucket,region}`,
  locally recomputed transcript fingerprint, configured relay origin, signed
  destination route, and approved channel **name** on every attempt. A channel
  must be in the enrolled transcript, not merely configured on the relay.
- Reader keys, discovery locators, owner/agent/compat bearer credentials and
  shared beacon tokens cannot substitute for this proof. No reader/shared-token
  fallback exists. Authorization happens again **before** replay acknowledgment.
- `pair-revoke` denies subsequent reports, including exact retries after restart.
  Ordinary receipt disconnect is separately described below. No change to the
  existing one-shot `speaker-test.v1` PUT allowance or its reports/results.

### Closed report request and response

`Content-Type: application/json`; maximum **8192 bytes**, both declared and
streamed. Duplicate members at any nesting depth, extra/missing members,
malformed/deep JSON, non-finite numbers, wrong types and invalid bounds are
refused. All string values are printable ASCII; Unicode keys/content are not
silently normalized. Required request members (only the two listed optional
members may be added):

| Member | Exact type / bound |
|---|---|
| `version` | String, exactly `device-beacon.v1` |
| `workspace` | Closed object with exactly string `id`, `endpoint`, `bucket`, `region`; each 1–512 printable ASCII characters; exact enrolled workspace, including canonical endpoint |
| `device` | String, `[a-z0-9][a-z0-9_-]{0,63}`; exact enrolled device |
| `enrollment` | String, `[A-Za-z0-9_-]{43}`; exact consumed pairing session |
| `fingerprint` | String, eight groups of four lowercase hex characters separated by `-`; computed from the complete enrolled pairing transcript |
| `route` | String, 1–2048 printable ASCII characters; exactly `<trusted-HTTPS-origin>/v1/device-beacons` |
| `receipt_id` | String, `[0-9a-f]{32}`; client-generated random 128-bit event identity, persisted before send, retained on every retry |
| `channel` | String, `[a-z0-9][a-z0-9_-]{0,31}`; approved channel name; `replies` reserved/refused |
| `key` | String, 1–512 printable ASCII characters, starting with `channel + '/'` and nonempty remaining segments; no empty, `.` or `..` segment |
| `last_modified` | String, exact generation from the object listing, canonical `YYYY-MM-DDTHH:MM:SS.mmmZ`, UTC, inclusive 2000-01-01 / exclusive 2100-01-01 |
| `phase` | String, exactly `detected`, `started`, `finished`, `failed`, or `missed`; no heartbeat or `skipped` phase |
| `at` | String, original client observation time, same canonical timestamp grammar/range as `last_modified`; retries never resample it |
| `app_version` | String, 1–80 printable ASCII characters |
| `signature` | Canonical unpadded base64url encoding of the 64-byte Ed25519 signature (86 characters) |
| `error` (optional) | String, 1–300 printable ASCII characters; omitted when absent; not `null` |
| `clock_skew_ms` (optional) | JSON **integer**, inclusive -86400000 through 86400000; no boolean, float, string or `null` |

`200` acknowledges the durable event. The **closed** response has exactly:
`{version,receipt_id,device,channel,key,last_modified,phase}`, each copied verbatim
from the accepted request. This is an event acknowledgment, not a current global
playback result. An earlier exact retry returns its original acknowledgment even
if a later phase has already committed; it never rolls progress back. No other
device receipts, reader secrets, owner credentials or provider error details are
returned. Responses, including refusals, use `Cache-Control: no-store` and
`Pragma: no-cache`. Report and disconnect acknowledgments are uncompressed:
clients request `Accept-Encoding: identity` and accept only an absent
`Content-Encoding` or a single `identity` value (case-insensitive, surrounding
whitespace ignored). Every other encoding, including empty, repeated or combined
values, is refused on headers **before reading the response body**. The reference
client then reads raw 1024-byte chunks, never a decompressor, and refuses a body
over 8192 bytes whether length-delimited or chunked. Invalid/encoded/mismatched
acknowledgments do not authorize outbox deletion; retain the exact signed event
for reconciliation/retry, never downgrade credentials or mint a replacement ID.

### Signing bytes

Use the existing pairing canonicalization: Python
`json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True)`
encoded as ASCII. All object member names sort lexicographically; no whitespace.
Binary encodings are unpadded canonical base64url. There are no floating-point
values in this protocol.

For a report, remove **only** `signature` from the complete request, add
`"method":"POST"` and `"action":"report"`, canonicalize the resulting object,
and sign those exact bytes with the enrolled Ed25519 private key. Thus the signed
content includes version, method, action, absolute destination route, full
workspace, device, enrollment, transcript fingerprint, channel, key, exact item
generation, event identity, phase, original time, app version and every supplied
optional member. `action` and `method` are signing-domain members, **not** accepted
request members. Altering/omitting any signed member invalidates the proof.

### Identity, progress and durability

An item generation is `(workspace, channel, key, last_modified)`; the device
progress namespace adds the enrollment. `last_modified` is the canonical listing
value, **not** the device's clock or the relay message creation time. Clients
normalize a listing's whole-second timestamp to `.000Z`, never round away a
nonzero millisecond. No implicit “latest key” lookup or cross-generation merge is
performed. The relay writer stays put-only: it cannot independently attest that
the client reported a real/current listing generation. A compromised enrolled
client can lie within its approved channels; this is not a provider attestation.

The control SQLite database holds immutable `(enrollment, receipt_id)` event
content and progress keyed by `(enrollment, channel, key, last_modified)`.
`BEGIN IMMEDIATE` serializes the live authorization, idempotency lookup, event
insertion and progress update with revoke/disconnect, in **one** transaction.
The default SQLite full synchronous commit precedes `200`. Multiple relay
processes sharing that control DB cannot create duplicate effects. A failed
progress write rolls back its event. A lost/uncertain acknowledgment is retried
with the identical persisted body, not a new event identity. Normal relay restart
neither erases idempotency nor revives revoked/disconnected capabilities.

Phase ranks: `detected` = 1, `started` = 2, and `finished` / `failed` / `missed` = 3.
Missing intermediate phases are permitted (for recovery or immediate failure).
A new event must strictly advance its own generation's rank. Each phase is
immutable, so a new ID repeating a previously accepted phase is also a conflict;
retry the original ID/body instead. Terminal outcomes are final and cannot
replace each other. Exact previously accepted events may be acknowledged at any
time while authorization remains active. A receipt for an overwritten key's old
generation never advances the new generation, even when delivered later.

Authenticated owner/scoped message receipt reads expose additive `paired_reports`
entries, each exactly `{authentication:'device-beacon.v1',device,channel,key,
last_modified,phase,at,app_version}`, grouped by exact device and generation.
Existing principal/channel receipt permissions apply **before** querying these
entries. No public device receipt listing is added. These entries do **not**
feed legacy aggregate `status`, `devices`, `hops`, watchdog or one-shot test
results: those existing shared-token semantics remain unchanged. Consumers must
match the exact generation, never reinterpret old `paired_reports` as the
current key's result. No new human-heard claim is implied.

What an agent sees (EARS-94): the MCP `receipt` tool, `recent` and the CLI
`receipt`/`ls` keep the legacy `status`/`hops` as they are and add the paired
view beside them. They take the newest `last_modified` reported for the
message's key as the current generation and show only that generation's
entries (`paired_status`, `paired_reports`); older-generation entries are
counted, never shown as the result. `playback`, `summary` and `final` combine the
two sides: a paired `finished` is final at once, and a paired
`failed`/`missed` is final once every paired and legacy phone that reported is
terminal. `?wait=` and `wait_seconds` use the same rule, so they return as soon as
the paired phone finishes. The receipt `hint` never tells a paired phone's owner
to set a beacon endpoint: it is dropped once a paired report exists, and when the
channel has an enrolled (not revoked or disconnected) paired device that has
not reported yet, it is the plain "no device has reported this message yet"
channel hint. The relay cannot tell which offered channels the phone follows,
so an offered channel counts.

Single-message reads (`GET /v1/messages/{id}`, not the list) also carry
additive `paired_hops` (EARS-95): every accepted event, each exactly
`{authentication,device,channel,key,last_modified,phase,at,app_version,
received_at}`, in phase order per exact device and generation. `received_at`
is the relay clock when it accepted the report. `paired_reports` keeps its
exact shape and still lists only the latest phase. Missing intermediate phases
stay missing; the relay never fills them in. The MCP `receipt` tool shows the
current generation's `paired_hops` with `since_sent_ms` (`received_at` minus
the message's `created_at`, both on the relay clock), and the CLI `receipt`
prints one line per phase.

Limit: the relay does not record the generation it
wrote, so if a key were rewritten and only a phone holding the older generation
had reported, that older generation would read as current. Keys are unique per
message id, so this needs an overwritten or retried put.

Events/progress/disconnect tombstones are retained in the protected control DB;
ordinary message/beacon retention does not prune them or revive an identity.
Capacity planning and protected database backup are the operator's responsibility.
There is no remote journal reset/prune or un-disconnect operation. Restoring an
old private DB backup can restore authorization/idempotency state and is outside
the hostile-client threat model; do not use backup rollback as client recovery.

### Disconnect, refusal and retry

`POST /v1/device-beacons/disconnect` uses the same TLS/origin, JSON cap and closed
schema rules. Required members are **only** `version,workspace,device,enrollment,
fingerprint,route,signature`; their types/bounds are as above, but `route` is
exactly `<trusted-HTTPS-origin>/v1/device-beacons/disconnect`. Signing bytes remove
`signature` and add `method:'POST',action:'disconnect'`. The closed `200` response
is exactly `{version:'device-beacon.v1',device,disconnected:true}`. It permanently
tombstones this enrollment's **ordinary receipt capability**. An identical
signed disconnect can be retried after loss/restart; a revoked enrollment is
still refused. No reconnect/reset is supported. This does not change existing
pairing or one-shot semantics and does **not** revoke the static S3 reader key,
stop another client process or erase downloaded audio. Provider-reader disable
remains a separate authorized operator action. Deleting a local key/outbox alone
cannot inform an offline relay; a client must deliver the signed disconnect (or
obtain owner revoke) to establish server-side disconnected state.

| HTTP | Meaning / client action |
|---|---|
| `200` | Exact durable acceptance; remove that event from the protected outbox |
| `403` | Generic `{"error":{"code":"device_beacon_refused","message":"device receipt refused"}}`; invalid proof/binding/schema, inactive capability or control unavailable. Do not fallback; quarantine for owner/config repair rather than blindly dropping an offline event |
| `409` | Generic `{"error":{"code":"device_beacon_conflict","message":"device receipt conflicts with recorded progress"}}`; changed identity, repeated phase with a new ID, regression or terminal replacement. Permanent for this event; do not mint a new ID to bypass it |
| `413` | Existing capped-reader `too_large`; body over 8192 bytes. Permanent until locally corrected; never truncate an already signed body |
| Network error, timeout, `5xx` | Persist and retry the identical event with bounded backoff; an acknowledgment may have been lost |

No redirects are followed, no credentials/body/raw reference is logged, and
refusals disclose no other device's receipts. Backpressure/retry is separate from
playback: an unavailable or stalled receipt endpoint must **never** delay the
player. This transport does not implement a playback worker.

### Reference API and client adoption boundary

`earshot_relay.device_beacon_client.DeviceBeaconClient` uses authenticated TLS,
`trust_env=False`, no redirect following, no `SSLKEYLOGFILE`, a bounded per-I/O
timeout (default 5 s, configurable >0 through 15 s), identity-only raw
8192-byte response reading and exact acknowledgment validation. This is a per-I/O
timeout, not an absolute request deadline. It takes the **protected enrolled
transcript and matching signing key**, not a discovery locator or reader token.
`prepare(...)` produces the complete signed immutable request; persist that
request privately **before** `post(prepared)`. Restore it unchanged after offline
failure/restart. `report(...)` is a single-attempt convenience, not a durable
outbox. `disconnect()` uses the signed disconnect route. `DeviceBeaconRefused`
exposes only `status_code`; network/`5xx` exceptions remain retryable. No public
provider IAM work or new capability token is needed.

Relay/reference API implementation does not mean all clients have adopted it:
- **Linux (EARS-73):** its owner wires the real CLI/outbox/playback worker. EARS-91
  AC5 requires actual CLI disposable-relay evidence for acceptance, identical
  retry, offline/restart recovery, revoke refusal and nonblocking playback under
  a stalled endpoint. Reference-client fixtures alone do not pass AC5.
- **Android beta:** separately tracked follow-up, owned/named by the parent PM:
  adopt this route from protected enrollment, durably preserve signed generation
  reports and disconnect, keep network off the player, and prove revoke/restart
  without a shared-token downgrade. It is **not implemented** by this endpoint.
- **macOS/Windows (EARS-85), iOS (EARS-74):** pending in their client tickets.

No deployment, live service restart, physical playback, or human hearing is
established by the shared source/tests. Independent exact-candidate spec/security
and quality reviews plus Linux AC5 evidence remain completion gates.
<!-- device-beacon.v1-contract:end -->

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
