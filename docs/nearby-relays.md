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

- `endpoint` is a canonical ASCII HTTPS **origin**, using the existing
  `pairing.origin` validation unchanged: no credentials, path, trailing slash,
  query, fragment, whitespace/backslash, default `:443`, or noncanonical casing.
  Nondefault ports and canonical bracketed IPv6 are supported. It is at most
  **246 bytes** so `endpoint=<value>` fits a 255-byte DNS TXT string.
- `v` and `caps` are the exact strings above, not numeric values, comma-separated
  capabilities or negotiation instructions. Reject unknown/missing/extra keys,
  wrong types/encoding, unsupported versions/capabilities and invalid origins.
- No fingerprint, session, public key, workspace, team, bucket, channel, token,
  provider credentials, enrollment locator or generated instructions is advertised.
  DNS SRV/A/AAAA records necessarily also carry the explicitly selected address
  and origin port. The protocol target hostname is derived from that address,
  never the machine's private hostname. These DNS addresses and ports confer no
  trust and must not replace the HTTPS origin in a client connection.

[`nearby-relays-v1-vectors.json`](nearby-relays-v1-vectors.json) supplies shared
valid/hostile cases. A conforming parser produces an **untrusted candidate** only.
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
