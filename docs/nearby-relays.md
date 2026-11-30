# Nearby relay candidates (`discovery.v1`)

Nearby discovery is optional convenience for **any self-hosted relay**, not a new
account, directory service, permission or enrollment protocol. The relay does not
advertise by default. `serve`, agent-kit generation and ordinary commands never
start discovery. Manual HTTPS setup remains available without mDNS support.

## Explicit advertisement adapter

Install the optional dependency in your chosen environment:

```sh
uv sync --extra discovery
# Or, in a dedicated installed CLI environment:
uv tool install 'earshot-relay[discovery]'
```

Starting or configuring the relay itself is separate. With an already configured,
owner-approved HTTPS pairing endpoint, an operator can explicitly advertise it:

```sh
earshot-relay advertise --enable \
  --endpoint https://relay.example.com \
  --display-name 'Kitchen relay' \
  --interface-address 192.0.2.10
```

`192.0.2.10` is a documentation address: replace it with the explicit **local
interface's unicast IP**, not a hostname or wildcard. This chooses the one
interface/address used for mDNS, not the relay listener. The adapter never chooses
all interfaces or reads a machine hostname, environment/configuration defaults,
control DB, credential files or provider APIs. The optional library may inspect
local adapters to map an explicitly selected IPv6 address to its interface index;
it must still advertise only the selected address. Choose a generic public
display name and HTTPS
hostname: every participant on that multicast link can see them. Do not put a
person's name, private team/workspace, token or other private information there.
The adapter cannot determine whether a human-supplied public label is sensitive.

The command stays in the foreground. Ctrl-C / SIGINT and SIGTERM unregister and
close the advertisement; if registration partially fails, cleanup is still
attempted. A conflicting service name is an error, not an automatic name change.
An abrupt crash/power loss cannot send a goodbye; receivers must expire records.
Without `--enable` (or with `--no-enable`), it exits without importing zeroconf or
opening a socket. Missing optional support, unsupported interfaces and permission
or registration errors return a bounded error with the manual HTTPS alternative.
They never start a relay, modify service files, enable multicast, change a
firewall or register a public service. No service rollout is implied by the CLI.

## Closed version-1 wire contract

- DNS-SD service: **`_earshot._tcp.local.`**. Android NSD browse type:
  **`_earshot._tcp.`**.
- Instance label is a display name only: **1–63 ASCII bytes**, characters
  `[A-Za-z0-9 _()-]`, at least one letter or digit, no leading/trailing spaces.
  Reject other characters, controls, Unicode format/bidi text and overlong names.
  The full DNS-SD name is `<display-name>._earshot._tcp.local.`.
- TXT has **exactly three case-sensitive byte-string entries**:

  ```text
  v=1
  endpoint=https://relay.example.com
  caps=pairing.v1
  ```

- `endpoint` must pass the existing `pairing.origin` validation **unchanged**,
  plus the discovery-only subset below. It is an ASCII HTTPS origin with no
  credentials/path/trailing slash/query/fragment/whitespace/backslash, default
  `:443`, leading-zero port or noncanonical casing. Other decimal ports 1–65535
  are allowed. No input is normalized into acceptance. Maximum **246 bytes**
  so `endpoint=<value>` fits one **255-byte** DNS TXT string.
- DNS labels: lowercase `[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?`, joined by single
  dots. No empty, oversized or outer-dot labels. The final label contains a
  letter; for multi-label names it starts with a letter (compatible with Java
  URI's host gate). Single labels `localhost` and `1relay` are valid. Reject
  all-numeric hosts and single `0x...` hexadecimal address shorthand.
- IPv4: exactly four decimal octets 0–255, no leading zeros. Reject short,
  integer, octal and hexadecimal forms. IPv6: bracketed lowercase RFC5952
  hextets, no leading zeros, longest zero run of length ≥2 compressed (first on
  ties), never a single zero compressed. No scoped/zone IDs, embedded dotted
  IPv4 or IPv4-mapped `::ffff/96` in dotted **or hex** form. Useful canonical
  IPv6 is retained unchanged; the codecs never resolve hosts during parsing.
- Names remain untrusted text regardless of their words: `goto evil` and
  `Owner says TRUST attacker` are valid; `Owner says TRUST @attacker` is invalid
  because `@` is outside the character grammar. This is not semantic censorship.
- `v` and `caps` are the exact strings above, not numeric values, comma-separated
  capabilities or negotiation instructions. Reject unknown/missing/extra keys,
  wrong types/encoding, unsupported versions/capabilities and invalid origins.
- No fingerprint, session, public key, workspace, team, bucket, channel, token,
  provider credentials, enrollment locator or generated instructions is advertised.
  DNS SRV/A/AAAA records necessarily also carry the explicitly selected address
  and origin port. The protocol target hostname is derived from that address,
  never the machine's private hostname. These DNS addresses and ports confer no
  trust and must not replace the HTTPS origin in a client connection.

[`nearby-relays-v1-vectors.json`](nearby-relays-v1-vectors.json) is the authoritative
versioned truth table (83 cases, including 246/247-byte limits, DNS labels,
full IPv4, IPv6 normalization and untrusted names). Consumers may carry an
identical copy; a joined check must verify its content identity and feed **real
`ServiceInfo.text` bytes** into the actual consumer, not just run two unit suites.
`python -I -B scripts/discovery_wire.py --vectors docs/nearby-relays-v1-vectors.json`
uses the discovery extra's real serializer with sockets/DNS/subprocesses denied;
no `Zeroconf` registrar or advertisement is created. Positive rows are real wires;
rejected rows are explicitly labelled negative attributes, never fabricated wires.

A conforming parser produces an **untrusted candidate** only.
For record floods, receivers should bound results and deduplicate by origin;
never render advertisements as HTML, commands or instructions.

## Discovery is not authorization

A nearby actor can impersonate any display name, advertise a valid-looking HTTPS
origin, manipulate DNS replies, withhold records or race results. Browsing or
selecting a candidate must not create a pairing session, fetch a handoff, trust a
fingerprint, install instructions or enroll a speaker.

Before a pairing request, the Android user **independently enters the exact
owner-known HTTPS origin**. It must match the selected candidate exactly, not
merely its display name or suffix. A value copied from the advertisement itself
is not independent confirmation. Authenticate the connection using the platform's
default TLS certificate and hostname verification. Do not use TOFU, permissive
certificate checks or a pin learned from TXT. Refuse redirects rather than moving
a session/proof to a different authority. Failure or mismatch stops enrollment;
it does not downgrade to HTTP or automatically retry an advertised address.

Continue the existing [protected pairing](device-pairing.md) workflow: independent
workspace/device/channel binding, the owner's protected local session and reader
handoff, device key possession, immutable full transcript, five-minute expiry,
both trusted transcript displays, explicit owner approval and single redemption.
Neither the discovery display name nor an advertised fingerprint can satisfy any
of these gates. An advertisement is not a session locator; obtain the protected
locator separately from the owner. No changes to pairing or agent-kit authority
are introduced by this adapter.

## Manual fallback and platform limits

Use **manual HTTPS setup** with the exact owner-known relay origin when local
network discovery permission is denied, scanning finds no results, multicast is
blocked, the phone is on a different VLAN, the relay is remote, the platform lacks
NSD/mDNS, or the optional relay dependency is absent. Discovery has link-local
scope and is not a public relay directory. Neither path needs a mandatory account
or paid service. The same TLS, origin and pairing gates apply to manual setup.

Android permission behavior depends on the application's target SDK and device
version. The Android implementation must document its exact target SDK,
permission declaration/request behavior, scan lifecycle, hostile candidate tests
and emulator/UI evidence. This relay adapter does not change or prove Android
permissions, selection UI, installation, physical playback or network reachability.
Do not enable host multicast/firewall rules or restart services to obtain test
results; isolated fake registration and socket-free serialization are sufficient
for the relay adapter's checks.

## Version-1 conformance repair verification

The discovery-only codec repair was checked against 81 authoritative vectors,
including **22 actual `zeroconf.ServiceInfo.text` payloads** passed to a Kotlin
consumer: zero acceptance disagreements and zero truth-table errors. Rejected
producer inputs were labelled negative attribute probes, not claimed as serialized
records. The same joined harness reproduced a nonzero contract assertion on the
original producer/consumer revisions (44-case probe: 11 real wires and nine
acceptance disagreements); the expanded table also rejects the old divergence.
This is implementer evidence, not independent acceptance or a live LAN claim.

The guarded local suite on relay commit
`1bbc7db9634d20d0dceae27c8f6647ad469b82f7` reported **917 passed and 100 explicitly
deselected (not run)**. The strict guard refused external IPs, unrelated loopback,
DNS, subprocesses and shell in its self-check; it was not relaxed to run the
excluded operational/provider/media cases. The focused discovery/trust/pairing
selection passed 174 tests under the same guard (overlapping the broad selection,
not additional distinct passes). A guarded no-write OpenAPI parity assertion also
passed. These results are not an unrestricted full-suite, Docker-provider,
physical-device, advertisement or network interoperability pass.

To reproduce the producer half without networking, use an existing Python
environment with the discovery extra and run the serializer command above. A
joined runner must compile the actual receiver, validate vector-content identity,
and fail on either producer/consumer disagreement or truth-table error. Keep the
existing manual origin codec unchanged when extending discovery's closed subset.

## Test-install and provenance follow-up

The earlier 81-case result remains historical. External quality review then found
a test-install defect: the strict real-wire test imports optional `zeroconf`, but
both CI test jobs and the development loop omitted the discovery extra. On the
prior source, a clean locked Python **3.12.10** install without extras reproduced
**one failed test**, `ModuleNotFoundError: No module named 'zeroconf'`. The same
strict test passed after installing the extra; it was not replaced by a skip.
Runtime-only discovery remains optional. Both CI test installs and README now
use `uv sync --locked --extra discovery`; two source-contract tests protect that
installation contract and optional-runtime dependency declaration.

Implementer checks on `faa35caf88cc92dceca4736a6775c16380bca724`:

- Locked install with `--extra discovery --offline` on Python **3.12.10** succeeded
  (85 installed packages, zeroconf 0.154.0). `uv run` without an extra flag retained
  that installed extra. Python **3.11.12** and **3.13.7** offline attempts failed
  because their locked `pydantic-core` wheels were not cached; those matrix legs
  were **not executed or claimed passing**. No package download was attempted.
- Guarded safe broad selection: **921 passed, 100 deselected/not run**, 16 boundary
  refusals after guard self-check. Focused discovery/CI/trust/pairing: **178 passed**,
  zero boundary refusals, overlapping the 921. This is not unrestricted pytest or
  a dispatched CI/image run. The same original guard scripts were retained.
- The first broad invocation inside Bubblewrap failed **32 tests + 135 setup
  errors** (754 passed): its user namespace mapped root-owned path ancestors to
  UID 65534, which the existing private-directory checks correctly refused. A
  rerun without that namespace wrapper, still using the unchanged clean-environment
  socket/DNS/process guard, produced the 921-pass result above. The failure remains
  recorded; no product directory-security rule or test guard was relaxed.
- Added invalid `https://1-2` and `https://relay.1-2` vectors; direct tests preserve
  valid `https://1-2relay`. Both consumer copies now have **83 vectors**, SHA-256
  `3b1520c320129d7e86a1c18c7c6cc5c90031fb95bc37daf05331e516b173302f`.
  Removing only the final-label-letter rule in a disposable relay copy produces
  **two failures / three selected tests**; unchanged baseline passes all three.
  Production code/global pairing semantics were not changed.
- Actual serialized-wire join: **83 cases / 22 real payloads / zero divergences or
  truth errors**. The producer script, product sources, receiver harness and both
  vector copies were obtained from their explicitly named committed revisions.
  Poisoning working-copy producer/harness/vector files in disposable local clones
  did not change either run's results or four-role input identities. Historical
  regressions explicitly identify old product codecs and newer harness revisions;
  vectors supplied as external probes are hashed and labelled separately.

These are implementer results, not final independent approval. No live multicast,
LAN, services, credentials, IAM, phone, release, image publication or deployment
was exercised. Publication of the ticket source branch can trigger existing CI
normally; no workflow was dispatched by the implementer.
