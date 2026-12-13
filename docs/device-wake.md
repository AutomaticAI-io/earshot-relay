# Protected device wake hints (`device-wake.v1`)

A paired device may register a UnifiedPush HTTPS endpoint after pairing, without
re-enrolling. Existing devices and apps that do not register continue unchanged.
The endpoint is a bearer secret: protect the control SQLite database and request
bodies, and never put the endpoint in logs. These are best-effort hints; a hint
is not a receipt, delivery guarantee, playback proof or indication that anyone
heard a message. The bucket remains the source of truth.

## Request and proof

`POST /v1/device-wake` requires direct authenticated TLS at the exact configured
canonical relay origin (forwarded headers do not establish TLS), JSON with no
query parameters, maximum 8192 bytes, and an enrolled Ed25519 signing key. Owner,
agent and legacy beacon bearer tokens cannot replace that proof. The request is
closed: no duplicate or unknown fields.

Required fields: `version` is `device-wake.v1`; `workspace` is the exact four
member `{id,endpoint,bucket,region}` enrollment binding; `device`, `enrollment`
and `fingerprint` are the existing enrollment values; `route` is the configured
HTTPS origin plus `/v1/device-wake`; `sequence` is a positive integer at most
9223372036854775807; `endpoint` is a string HTTPS URL or `null`; and `signature`
is the unpadded base64url Ed25519 signature. Optional `channels` is an array of
unique public channel names offered in the enrollment; `replies` is forbidden.
An omitted list means all public relay writes, an empty list means none. The
endpoint itself is never returned. The closed response is
`{"version":"device-wake.v1","sequence":N,"registered":true}` (or `false`
for deletion), with no-store headers.

Sign all request fields except `signature`, plus `"method":"POST"` and
`"action":"wake-registration"`, encoded as ASCII JSON with lexicographically
sorted keys, no whitespace, and non-ASCII escaped, exactly like the existing
device beacon canonicalization. The signature covers the endpoint and channel
choice. Every mutation, including deletion and an exact retry, must use a
sequence strictly larger than the last accepted sequence for that enrollment.
Persist the next sequence before sending; after a lost response, retry with a
larger one. A signed `endpoint:null` clears the endpoint and subscriptions but
retains the sequence tombstone to prevent old signed requests reviving them.
Owner revoke and protected device disconnect also clear the endpoint and prevent
further registration. A changed endpoint invalidates queued work for its old
sequence. A send already past its last database check can still race a cleanup;
packets already sent cannot be recalled.

## Hint behavior and limits

After `Relay._put` succeeds, and after a scoped control transaction commits, the
relay queues a bounded channel signal on the PUT worker before it returns. This
only appends to bounded deques and writes a nonblocking pipe; wake recovery and
thread startup run on a dedicated process-local bootstrap thread, not the shared
PUT pool or the event loop. Startup stalls can drop old hints from bounded queues
but cannot occupy a shared PUT token. Failed writes and failed scoped commits do
not queue. The separate one-shot pairing speaker test writes through a different
path and is unchanged. The bootstrap is created at Relay construction. If its
initial creation fails, that Relay drops hints until another Relay is constructed;
relay startup and ordinary writes remain available. Forked children require a
fresh Relay construction to recreate the child-local bootstrap. The bootstrap
lazily creates an event-driven dispatcher and retries dead or failed dispatcher
startup on later writes. A sender worker batches queued signals for 500 ms and
sends at most one hint per selected registration per batch. Bounded queues drop
oldest hints on overload. If a sender worker fails to start, a later write triggers
another attempt even when the queue is full. Worker or transport failure cannot
change the write result.
The sender rechecks the durable registration, sequence, revocation and disconnect
immediately before initiating each transport operation. This is a single-process,
best-effort mechanism, not a distributed cancellation or delivery guarantee.
Process exit loses queued hints. Writes directly to the bucket do not produce a
relay hint. Polling remains necessary for missed hints.

The POST body is exactly `{"v":1,"w":<counter>}` and contains no channel,
message content, object key, device name or credentials. Counter is local to a
relay process and may reset on restart; it is not a durable message sequence.
Responses are not followed as redirects and failures are dropped silently.
The sender resolves the endpoint host, refuses non-global address answers,
connects to one of the resolved addresses without resolving again, and validates
TLS against the original hostname. HTTP proxy settings are not used. HTTPS-only
and public-network restrictions mean private/self-hosted LAN distributors are
not supported by this route. DNS waits are capped at three seconds using one
bounded resolver worker; a stuck underlying resolver can temporarily drop further
hints without blocking item writes.
