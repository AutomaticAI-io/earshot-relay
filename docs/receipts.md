# Receipts

A receipt answers "what did the phone do with this message?" It records device playback. It is **not** proof that a person heard the message: the phone can finish playing into an empty room, a pocket or headphones nobody is wearing. The relay words every receipt that way.

## How it works

1. You send a message. The relay writes the object and remembers the id, channel, key and time (never the text, except text held for `coalesce_window_s`, which is deleted when it is written).
2. The phone polls the bucket, plays the object, and reports `detected`, `started` and `finished` (or `failed` or `missed`) to the beacon URL.
3. The relay matches each beacon to the message by object key and builds the timeline.

If no beacon URL is set in the app, sending still works. You just never get past `stored`, and the receipt says why.

**Paired phones** (an Earshot Beta listener enrolled through `pairing.v1`) report playback through an authenticated `device-beacon.v1` route, not the beacon URL. Those reports appear as `paired_reports` on every receipt read. They are kept apart from the shared-token beacons and never change the legacy `status`, `devices`, `hops` or watchdog. Agents read them through the MCP `receipt` tool, `recent` and the CLI (see [MCP receipt tool](#mcp-receipt-tool)). The "set the phone's beacon endpoint" hint never appears for a paired phone: it is dropped once a paired report exists, and becomes the plain channel hint while a paired device enrolled on the channel has not reported yet.

## Set it up

1. Choose a beacon token: `earshot-relay token`. Set `EARSHOT_RELAY_BEACON_TOKEN` (it must differ from the API token) and `EARSHOT_RELAY_PUBLIC_URL`.
2. Make the relay reachable from the phone over HTTPS: [tunnels](tunnels.md).
3. Run `earshot-relay status` and copy the `beacon URL for the app` line into the Earshot app's **Optional HTTPS beacon endpoint** (no query string, no fragment).
4. Send a message and run `earshot-relay receipt latest --wait 30`.

The token is part of the URL, so it lives in the phone's settings and in your proxy's access logs. A leaked beacon URL can forge receipts but cannot send messages; the API token is a different secret.

## Statuses

| Status | Meaning |
| --- | --- |
| `coalescing` | Not stored yet: the text is held for `coalesce_window_s` and will be written once, with the latest text under its tag ([hygiene](hygiene.md)). The receipt has `write_at`. Once written, the same id reads as a normal receipt. |
| `write_failed` | Only for a held (coalesced) message: the relay accepted it but did not write it, because the bucket (or the TTS server) failed through every retry, or because its channel or compat alarm was switched off before its window closed. Nothing is stored and nothing will play; send it again. Final at once. |
| `stored` | The object is in the bucket. Nothing heard from the phone yet. |
| `detected` | The phone saw the object. |
| `started` | Playback began. |
| `finished` | Playback finished. If the person skipped it, the status is `skipped` instead. |
| `skipped` | The phone reported `finished` with the error `skipped`. |
| `failed` | The phone tried and could not play it (`error` says why). |
| `missed` | The phone did not play it: it went stale (older than the app's freshness limit, 30 minutes by default, for example after being held for a call), audio was unavailable, or the bucket changed. The hop's `error` says which. |
| `unconfirmed` | No beacon arrived within `EARSHOT_RELAY_RECEIPT_WAIT_MIN` minutes. A late beacon still corrects it. |

With several phones, the status is the furthest any device got. If devices end in different final states, the order of preference is `finished`, `skipped`, `failed`, `missed`. `devices[]` shows each phone.

`?wait=N` (and `earshot-relay receipt --wait`) stops early only when waiting longer cannot change the answer: at once on `finished`, and on `skipped`, `failed` or `missed` only when every device that has reported is in a final state. With two phones, one can report `missed` while the other is still playing; the wait keeps going, and a moment later the message reads `finished`. The CLI exits 3 only for a final not-played status; a status that could still change at the deadline exits 4. A paired phone's report counts too: the wait stops at once on a paired `finished`, and on a paired `failed` or `missed` once every phone that has reported, paired or legacy, is final. The CLI exits 0 when either side reports `finished`.

## Receipt fields

`GET /v1/messages/{id}` returns `id`, `type`, `speech`, `channel`, `key`, `created_at`, `status`, `status_at`, `object_last_modified`, `devices`, `hint`, `hops`, `playback`, `final`, `paired_reports` (empty when no enrolled phone has reported the key) and `paired_hops` (every accepted paired report with the relay's `received_at`; the list endpoint leaves it out, as it leaves out `hops`). Each hop has `phase`, `device`, `at` (the phone's clock), `at_server` (moved onto the S3 server clock: the bucket's clock, the same one `LastModified` uses), `received_at` (the relay's clock when the beacon arrived), `clock_skew_ms`, `since_upload_ms` and `error` (null unless the phone sent one). The app version is on each entry of `devices[]`, not on hops.

`paired_reports` lists one entry per enrolled phone and object generation that has reported the key, as `{authentication, device, channel, key, last_modified, phase, at, app_version}` (`at` is the phone's clock). `last_modified` is the exact generation the phone listed: a report for an overwritten key's older generation never advances the newer one, and readers must match the generation rather than treat an old entry as the current result. These entries never feed the legacy `status`, `devices`, `hops`, watchdog or one-shot test results, and they make no human-heard claim.

`playback` and `final` (EARS-96, also on every `GET /v1/messages` item) are the answer every client should read: `playback` is the legacy `status` combined with a paired phone's newest-generation phase (`finished` from either side wins), and `final` is the rule `?wait=` stops on. `status`, `devices` and `hops` are unchanged.

## MCP receipt tool

The MCP `receipt` tool keeps the legacy `status` and `hops` as they are and adds the paired view beside them:

- `paired_status`: the paired phase for the key's newest generation (`null` when no paired phone has reported it).
- `paired_hops`: every phase each paired phone reported for that generation, in order: `device`, `phase`, `at` (phone clock), `received_at` and `since_sent_ms` (relay clock: time from the relay accepting the message to the relay accepting the report). A phase the phone skipped is not filled in.
- `paired_reports`: that generation's entries (`device`, `phase`, `at`, `last_modified`, `app_version`). When older generations were reported too, `older_paired_generations_ignored` gives their count.
- `playback`: the best answer from both sides. `finished` from either side wins; otherwise the further-along phase.
- `summary` and `final` follow `playback`. A summary that comes from the paired phone ends with "Reported by a paired phone."

`recent` adds `paired_status` and `playback` to each item. The CLI `earshot-relay receipt <id>` prints one line per paired phase for the current generation (relay time, time since sent, phone time), then `status:` (legacy), `paired:` and `playback:` lines; `earshot-relay ls` appends `paired <phase>` to a message a paired phone reported.

Clock skew: the app sends `clock_skew_ms` (phone clock minus the S3 server clock, from the listing's `Date` header) when it knows it, and the relay computes `at_server = at - clock_skew_ms`. `since_upload_ms` is the time from the object's `LastModified` (as the phone saw it) to that hop, both on the server clock. Treat it as a rough figure.

Heartbeat beacons update device state in `GET /v1/status` and are never hops. Replayed or duplicate beacons are ignored. Beacons parked on a phone that was offline arrive later and still flip `unconfirmed` to the real status.

## Silent phones

Receipts answer when you ask. To be told without asking, set [the delivery watchdog](hygiene.md#delivery-watchdog): it
posts one notice to a URL you choose when a stored message gets no beacon within `EARSHOT_RELAY_WATCHDOG_S` seconds.
It watches sends, not idle phones (the app sends no heartbeat).

## The beacon wire format

`POST /v1/beacons/<token>` with JSON, at most 4096 bytes: `channel`, `key`, `phase` (`detected`, `started`, `finished`, `failed`, `missed`, `heartbeat`), `at`, `last_modified`, `device`, `app_version`, and optionally `clock_skew_ms` and `error`. A valid beacon returns `200` with an empty body; a malformed one returns `400`. The relay ignores fields it does not know. A beacon whose key it never sent is stored but belongs to no message.

Limits, so a leaked beacon URL can forge receipts but not flood the relay: timestamps must fall between 2000 and 2100, `device` and `app_version` may not contain control characters, one key accepts beacons from at most 16 devices (a 17th is `400`), and over `EARSHOT_RELAY_BEACON_RATE_LIMIT` (default 600 per minute) the answer is `429` with `Retry-After`, which the phone keeps and retries. `GET /v1/status` lists the 20 most recent devices.
