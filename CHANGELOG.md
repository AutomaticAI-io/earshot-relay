# Changelog

All notable changes. Versions follow semver. A `202` always means stored (or, with `coalesce_window_s`, held), never played;
receipts describe device playback, never that a person heard anything.

## Unreleased

### Added

- Notification events in, no sound out yet (N1-B to N1-F: EARS-143 to EARS-147, EARS-164). The relay serves
  `POST /v1/events` and the host map service serves `POST /events` (`earshot notify` on the host). These event
  endpoints authenticate the caller, check its source grant, admit each event durably and idempotently, and answer
  `202`. A `202` means the event was admitted, not delivered: the policy port denies by default, and seat dispatch
  (EARS-148) and the journal (EARS-149) haven't landed. Also added: a durable revision store with operator approval;
  map controls over HTTP, CLI and MCP, where a lost or ambiguous submit reports `unknown` and tells you how to
  reconcile; and a licensed starter catalog with upload and preview. That catalog includes `school-bell-v2`, a
  synthetic electric school bell; `school-bell` keeps its bytes, and a new starter never takes an ID an upload already owns.
  See [docs/event-doors.md](docs/event-doors.md), [docs/notify-admission.md](docs/notify-admission.md),
  [docs/notify-revisions.md](docs/notify-revisions.md), [docs/map-controls.md](docs/map-controls.md) and
  [docs/notification-catalog.md](docs/notification-catalog.md).
- `earshot_notify`, the shared notification-sound resolver core (EARS-142, N1-A). It is a stdlib-only package
  shipped in this wheel. The event endpoints above import it, but no sound is delivered yet. It strictly parses
  `earshot.event.v1` (with `subject` and `correlationid` required) and approved `sound-map.v1` snapshots, using exact
  decimal numbers and refusing duplicate keys, unknown versions and unknown fields. It resolves an event, or a causal
  candidate set, to one deterministic decision: `matched`, `default`, `unmatched`, `source_disabled`,
  `sound_unavailable`, `speech_missing` or `missing_origin`. The host and the relay will both call it (N1-E).
- Every receipt client sees a paired phone's playback (EARS-96). `GET /v1/messages/{id}` and each `GET /v1/messages`
  item add `playback` (the combined answer: legacy status plus a paired phone's phase) and `final` (the `?wait=`
  rule). The legacy fields are unchanged. The Hermes plugin's `earshot_say` (`wait_s`) and `/earshot test` read them,
  stop waiting once final and show a paired phone's phases; against an older relay they fall back to `status`. The
  bundled skills and the curl example tell agents to read `playback`.

- A paired phone's full phase history (EARS-95). `GET /v1/messages/{id}` adds `paired_hops`: every accepted
  device-beacon.v1 report with the relay's `received_at`. The MCP `receipt` tool shows the current generation's
  `paired_hops` with `since_sent_ms`, and the CLI `receipt` prints one line per phase. `paired_reports` is unchanged.

- Agents see a paired phone's playback (EARS-94). The MCP `receipt` tool adds `paired_status`, `paired_reports`
  (the key's newest object generation only) and `playback`; `summary`, `final` and `wait_seconds` take the paired
  phone into account. `recent` adds `paired_status` and `playback`, and the CLI `receipt`/`ls` print the paired
  phase. The legacy `status`, `devices` and `hops` are unchanged. The receipt `hint` no longer tells a paired
  phone's owner to set a beacon endpoint. See [docs/receipts.md](docs/receipts.md#mcp-receipt-tool).

- `POST /v1/speaker-test/send` accepts an optional signed `channel`, so a paired phone's Send test sound lands on a
  channel the phone follows (EARS-93). The relay accepts it only if it is a transcript channel, not `alarm` or
  `replies`, and configured here; a retry of the same request must resolve to the same channel. Without it the legacy
  choice (first non-alarm transcript channel by name, then ID) and the signed bytes are unchanged, so existing
  phones keep working. See [docs/device-pairing.md](docs/device-pairing.md).

## 1.1.3 (2026-11-27)

Directory-listing and docs release: the public Hermes recipe.

### Fixed

- The stdio MCP legacy-status fallback accepts a 1.1.3 relay's status again. Its fail-closed guard pinned the
  1.1.2 status schema by version, so after the version bump a 1.1.3 relay without `/v1/capabilities` was rejected;
  the guard now accepts exactly the versions that ship that schema (1.1.2 and 1.1.3) and still rejects anything
  else.

### Changed

- `server.json` describes the relay Hermes-first: "Make Hermes and other agents speak on your Android phone. Own S3
  bucket, receipts, opt-in alarm" (95 characters, inside the registry's 100).
- The Claude Code plugin metadata adds `hermes` and `hermes-agent` keywords. It stays a Claude Code plugin; the
  keywords are discovery, not a Hermes plugin claim.

### Added

- The Hermes recipe: a [README](README.md#hermes) subsection, self-contained [docs/hermes.md](docs/hermes.md), and
  [examples/hermes/](examples/hermes/) with a config snippet, the EARS-48 final-reply hook (unchanged) and a short
  installable `earshot` skill. Dated tested-on evidence is in the recipe and
  [docs/verification/ears-49.md](docs/verification/ears-49.md).

## 1.1.2 (2026-11-21)

### Fixed

- **ntfy audio attachments play again.** 1.1.1 made the compat routes text only, so `ntfy publish --file ding.wav`
  became a `400`. That undid a 1.1.0 feature and the most requested one in the ntfy, Home Assistant and Pushover
  communities ("send my own audio and have it just play"). An ntfy upload with an audio `Filename` or audio
  `Content-Type` is stored and played as audio again, exactly as in 1.1.0; any other attachment is still ignored.
  Text sends keep every 1.1.1 fix.

## 1.1.1 (2026-11-21)

Reconciles 1.1.0 with the spec-gap corrections that had been left on the `ears25-spec-gaps` branch. Both sets are kept.

### Fixed

- **The watchdog correlates per message.** A beacon only ever accounts for its own message: a receipt for B no longer
  clears or hides an earlier A that got none, and a beacon for a key the relay never stored covers nothing. A message
  never reported on is announced once and no longer blocks later notices (a `covered_until` watermark in the saved
  state; a state saved by 1.1.0 loads unchanged). The notice says how many later messages it also covers.
- **Held writes re-check policy when they flush**, including after a restart: a message held for a channel that was
  since removed from `EARSHOT_RELAY_CHANNELS`, a compat alarm after `EARSHOT_RELAY_COMPAT_ALARM` was switched off, or
  server speech that is no longer configured, is not written. It reads `write_failed` in its receipt, is counted in
  `hygiene.coalescing_failed` and raises one watchdog notice that names the reason.
- **A coalescing window is fixed.** It ends `coalesce_window_s` after its first message. A send under a tag whose
  window has closed but is not yet flushed writes the old text first, then starts a new window; if that write is
  waiting for a retry the send is `503 coalesce_busy` with `Retry-After`. Replacement text can no longer slip into a
  window that has expired.
- **A suppressed request keeps its `Idempotency-Key` outcome** (schema v5, `suppressed_idem`), so a retry after the
  cooldown replays `suppressed` instead of being written, also across a restart.
- The flush loop and the watchdog run on events (a send, a beacon, the next deadline), not on a polling timer.

### Added

- **Directory listings.** `server.json` for the official MCP Registry (`io.github.AutomaticAI-io/earshot-relay`, an OCI
  package plus a remote template), the image label `io.modelcontextprotocol.server.name` the registry checks, a manual
  `publish-mcp` workflow (GitHub OIDC), `glama.json` for claiming the Glama listing, and a Claude Code plugin
  (`plugins/earshot`) with a `.claude-plugin/marketplace.json` so `claude plugin marketplace add AutomaticAI-io/earshot-relay`
  works. See [docs/mcp.md](docs/mcp.md#listings-and-the-claude-code-plugin). Nothing is submitted for you.
- Per-channel text hygiene: `EARSHOT_RELAY_CHANNEL_HYGIENE`, a JSON object `{channel: {normalize, max_words}}`.
- **Gemini TTS adapter** (`EARSHOT_RELAY_TTS_PROVIDER=gemini`, `GEMINI_API_KEY`). Tested against a stub server only; no
  live Gemini call has been made.
- `EARSHOT_RELAY_WATCHDOG_URL` alone now enables the watchdog at 120 s. Without a beacon token it stays off and
  `GET /v1/status` says why (`reason: beacon_token_missing`) instead of refusing to start.

### Changed

- The coalescing field is `coalesce_window_s` everywhere (JSON, MCP, CLI `--coalesce-window-s`, `X-Earshot-Coalesce-Window-S`,
  `earshot_coalesce_window_s`). The 1.1.0 name `coalesce_s` is still accepted on every one of them; sending both with
  different values is `422`.
- Compat routes were made text only: a ntfy request carrying an audio attachment was `400 empty_text`. Reverted in
  1.1.2.
- Schema v5 adds `pending.compat`, `pending.window_end_at` and the `suppressed_idem` table, migrated in place.

## 1.1.0

Producer compatibility and hygiene for every sender (HTTP, MCP, CLI and the compat routes).

### Added

- **Producer compat** (off by default, `EARSHOT_RELAY_COMPAT`): the relay accepts ntfy, Gotify, Pushover and Join
  request shapes under `/compat/<protocol>` (and at the root of `EARSHOT_RELAY_COMPAT_PORT`), so an existing producer
  switches by changing a URL and a token. A protocol's top priority reaches the loud `alarm` channel only with
  `EARSHOT_RELAY_COMPAT_ALARM=1`. See `docs/compat.md`.
- **Text normalizer**: `EARSHOT_RELAY_NORMALIZE=off|basic` (default `off`), a per-request `normalize` true/false,
  and `EARSHOT_RELAY_MAX_WORDS`. Strips emoji and markdown, says URLs as "link", collapses whitespace, cuts at a
  sentence boundary. Text only, never audio. Responses report `normalized` and `truncated`.
- **Coalesce and cooldown by tag**: `tag` with `coalesce_window_s` holds the write and writes only the latest text once
  (`202`, status `coalescing`, the eventual id); `tag` with `cooldown_s` drops repeats (`200`, status `suppressed`).
  Held messages persist in SQLite and flush at startup. Pre-write by design: the relay holds `PutObject` only and
  cannot replace an object. ntfy sequence ids and Gotify extras are not mapped. Compat routes take the same options as
  `X-Earshot-*` headers or `earshot_*` query parameters. See `docs/hygiene.md`.
- **Delivery watchdog** (needs receipts): `EARSHOT_RELAY_WATCHDOG_S`, `EARSHOT_RELAY_WATCHDOG_URL`,
  `EARSHOT_RELAY_WATCHDOG_COOLDOWN_S`, `EARSHOT_RELAY_WATCHDOG_FORMAT`. One out-of-band notice per incident when a
  stored message gets no playback beacon in time, JSON or ntfy-style text. It watches sends, not idle phones (the
  app sends no heartbeat). State in `GET /v1/status`.
- **ElevenLabs TTS adapter**: `EARSHOT_RELAY_TTS_PROVIDER=openai|elevenlabs`, key from `ELEVENLABS_API_KEY` in the
  environment only, voice id required, model id configurable, mp3 or opus, then the existing lead-in to Ogg/Opus.
  Tested against a stub server only. Docs for local OpenAI-compatible voices (Kokoro-FastAPI, openedai-speech, LocalAI),
  marked untested.
- MCP `say` and CLI `say` take `normalize`, `tag`, `coalesce_window_s` and `cooldown_s`; `GET /v1/status` reports the TTS
  provider, hygiene settings and watchdog state; `earshot-relay doctor` checks the watchdog.

### Fixed (review round 2)

- Normalizer: an inline ```` ```x``` ```` or a stray triple backtick no longer deletes the rest of the message; only a
  line-start fence with a closing line becomes "code". `__init__`-style names keep their underscores. A zero-width
  joiner between letters (Indic scripts) is kept; it is removed only inside emoji sequences.
- Compat: a top-priority send over the alarm rate limit is stored as a normal item (`X-Earshot-Downgraded: alarm`)
  instead of a `429`. `X-Earshot-Promoted: alarm` says when it reached the alarm channel.
- A coalesced message whose write fails every retry reads `write_failed` (was a 404), is counted in
  `hygiene.coalescing_failed` and raises a watchdog notice (`incident_kind: write_failed`). Schema v4 adds
  `failed_pending` (no message text).
- ElevenLabs: a per-request voice of `.` or `..` can no longer rewrite the request path.
- Docs: coalesced text is the one exception to "no message text in the database"; compat wording says "stored", not
  "delivered"; which producers can carry hygiene options (Apprise `ntfy://` and Uptime Kuma cannot); receipts are read on
  the main port; URL tokens land in proxy logs; the Docker and TLS notes for the compat port.

### Added (review round 2)

- `EARSHOT_RELAY_COMPAT_TOKEN`: a send-only token for every compat route, valid nowhere else.

### Changed

- The message index gained `tag`, `normalized` and `truncated` columns and the `pending`, `idem_aliases` and `meta`
  tables (schema v3, migrated in place at startup). Held coalescing text is the one case where message text sits on
  disk, and only until the write.

## 1.0.0

First public release.

- `POST /v1/messages` writes text (`.say`) or audio objects into your own S3-compatible bucket with `PutObject` only;
  the Earshot Android app plays them. Random object keys, per-channel allowlist, `alarm` opt-in, rate limits,
  `Idempotency-Key`.
- Receipts from the phone's beacons: `GET /v1/messages/{id}` with a timeline, `?wait=` long-poll, clock-skew handling,
  `unconfirmed` after a quiet period.
- Optional server-side speech through any OpenAI-compatible `/audio/speech` server with a 700 ms lead-in, never
  falling back silently.
- CLI (`say`, `drop`, `receipt`, `recent`, `status`, `doctor`, `token`), MCP server (streamable HTTP and stdio),
  OpenAPI contract, multi-arch container image on GHCR, examples for Claude Code, Codex, GitHub Actions, n8n and
  Home Assistant.
