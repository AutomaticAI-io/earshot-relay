# EARS-55 — native Hermes plugin, real-turn verification

2026-11-29, 17:12–17:45 America/New_York (22:12–22:45 UTC). Live verification of
`plugins/hermes/` on real Hermes turns against a real relay on loopback moto S3, with playback
receipts from a dedicated Android emulator. An emulator `finished` receipt is **device playback
completion**, not proof a human heard it, not a physical phone, and not locked-screen behavior.

## Tested-on

| Component | Exact version |
| --- | --- |
| Hermes | `v0.23.4+390.g07e5bbf`, source `07e5bbfc854a918659c20dbd06040a2a7b0df37f`, launcher `/home/delorenj/.local/bin/hermes` |
| earshot-relay | 1.1.3, repo `6fb0c3796168e9cd4cf83a3b3741d79ddbc2b31b` (main, includes the fix below), plugin 0.1.0 |
| Earshot app | beta debug `io.automaticai.earshot` 0.1.19, earshot repo `625942a`, APK SHA-256 `f5cbf6a17084fe269f28e88e7641d7bc5e8320fd1deff210c395031981b630e9` (`scripts/android/build.sh --debug --edition beta`; no release build, deploy, bump or tag) |
| Emulator | dedicated AVD `EARS55_Isolated_API36`, serial `emulator-5608`, Android 16 / SDK 36 x86_64, `-no-audio -no-window -no-snapshot`, private ADB server port 5077. Physical devices were visible to that ADB server and were never addressed; every command pinned `-s emulator-5608` |
| TTS | F-Droid eSpeak NG 1.52.0 (versionCode 22), APK SHA-256 `0a7822fec54d7f7ae759ffedc9afeaa77f809587b171fb2101998787821ec790` (matches the EARS-7/EARS-56 recorded hash), set as `tts_default_synth` |
| Moto | 5.2.5 (`moto.server`, loopback only), bucket `ears55-fixture` |
| Provider | existing approved AutomaticAI gateway fleet credential (`key_env: AUTOMATICAI_GATEWAY_KEY`, op reference per the standing config), `automaticai/auto/fast`; no new keys minted |

Rig: all runtime state under a new 0700 scratch dir `~/.cache/ears55-run` with a throwaway
`HERMES_HOME`/`HOME`/`TMPDIR`/`XDG_*`; plugin installed by symlink `<HERMES_HOME>/plugins/earshot ->
plugins/hermes` and enabled; `EARSHOT_API_URL`/`EARSHOT_API_TOKEN` (fixture main token) in the
profile's 0600 `.env`. The relay ran from the checked-out repo against loopback moto with fresh
fixture main/beacon tokens. The emulator reached the host through `adb reverse tcp:18557` into a
loopback HTTPS edge that terminates TLS with the repo's committed nonproduction beta-debug
localhost fixture CA, strips a random read prefix and forwards bucket reads to moto, and forwards
`/beacon` POSTs to the relay's `/v1/beacons/<beacon-token>` route. App settings were seeded with
`run-as` (bucket URL `https://localhost:18557/<random>/ears55-fixture`, anonymous auth — not
SigV4-reader proof — channel `phone`, beacon URL on the same edge). No production Hermes profile,
the production `hermes-gateway` service, or any production bucket/credential was touched.

The throwaway gateway ran `hermes gateway run --force --accept-hooks` as a separate foreground
process under the throwaway home. The one ntfy-hazard control from EARS-48/72 was kept: the
profile `.env` sets `NTFY_SERVER_URL=https://ntfy.delo.sh` beside `NTFY_TOPIC`, and the gateway
log confirms `Connected — subscribing to https://ntfy.delo.sh/<topic>` — nothing ever pointed at
public ntfy.sh, and NTFY never pointed at the relay.

Plugin settings for the run: `max_chars: 300`, default platform list **plus** `webhook`,
`chats: [webhook:ears55]` (added only after the pre-opt-in webhook turn).

## Plugin bug found and fixed during live verification

Webhook turns could not be opted in at all: Hermes mints a per-delivery chat id
(`webhook:v2:<base64url [profile, route, delivery_id]>`), so neither `/earshot on` nor a `chats`
entry could ever match. `chat_key` now decodes the versioned id and keys webhook chats by route
(`webhook:<route>`), so listing `webhook:ears55` under `chats` opts that route in (README and
plugin.yaml updated). Also removed `provides_middleware: []` from plugin.yaml (an unknown-field
warning on every load). Commit `6fb0c37`; `uv run pytest tests/test_hermes_plugin.py -q` went
13 → **15 passed**; `hermes plugins validate --install-deps` still passes and the load warning is
gone.

## ntfy gateway (self-hosted ntfy.delo.sh, fresh random in/out topics)

Inbound was driven by publishing to the input topic with curl; replies were read off the output
topic's JSON stream.

| Case | Result |
| --- | --- |
| 1. Pre-opt-in turn | Reply `EARS55 ntfy pre-opt-in check 20261129.` delivered on the output topic; relay index `{"items":[]}`, zero relay POSTs. **PASS** |
| 2. `/earshot on` via ntfy | Reply: `Earshot: replies in this chat (ntfy:<in-topic>) will be spoken.` |
| 2. Fake-key long turn | Prompt made the reply 397 chars containing a fabricated `sk-proj-`+48 key. Stored `phone/1b1fe2f3009149ee921d35a8e06bae61.say` is **297 chars, ends `…`, key masked to `«redacted:sk-…»`** (no `sk-proj`, no key tail). Receipt `msg_1b1fe2f3009149ee921d35a8e06bae61`: detected 22:25:08.900 → started 22:25:09.163 → **finished 22:25:31.449 UTC**, device `5b535053-…`, app 0.1.19. **PASS** |
| 3. Second topic, same gateway | A second random input topic on the same subscription got its turn answered (`EARS55 second topic must stay silent 20261129.`) and the relay index stayed unchanged. **PASS** |
| 3. Cron turn | One-shot agent job `81f9b524195b` (`--deliver ntfy:<opted-in-topic>`, `--repeat 1`), triggered with `hermes cron run --wait`: execution `bcbab42d249c41d0a3a34a016917b6af` completed, the cron response was delivered to the opted-in ntfy chat, and the relay index stayed unchanged. Job removed; `cron list --all` empty. **PASS** |
| 4. `/earshot test` via ntfy | `Earshot test msg_f4fcfe9959c34b07829ccd06cec11b30: receipt finished (detected 22:29:58.343Z, started 22:29:58.435Z, finished 22:30:02.908Z): the phone played it.` **PASS** |
| 5. Outage | Baseline opted-in turn with the relay up: publish→reply ≈ 3 s (and was itself spoken: `msg_dd15fdee65c44948bb115e977dd8fa0d` finished — this also proves opt-in state survived two gateway restarts). Relay stopped; the same turn's reply arrived in ≈ 5 s (poll cadence, not a block); the only plugin trace is `WARNING hermes_plugins.earshot.speaker: earshot: reply not sent: relay unreachable: [Errno 111] Connection refused`. The user's reply was not delayed or failed. Relay restarted; SQLite index intact. **PASS** |

One harness-side failure, not a product defect: the first fake-key turn
(`msg_a0e160e471064fdb9008de4a34a3126e`) got receipt `failed: text download failed: HTTP 403`
because moto 5.2.5 refuses anonymous object GETs; the fixture edge now SigV4-signs forwarded reads
with the disposable fixture identity and the rerun passed. The stored object was already redacted
and capped.

## webhook gateway (core webhook adapter, 127.0.0.1:18644)

Routes created with `hermes webhook subscribe`; turns driven with signed POSTs via
`hermes webhook test <route> --payload ...` (fresh delivery id per POST). Both routes deliver to
`log`.

| Case | Result |
| --- | --- |
| 1. Pre-opt-in turn | Route `ears55`, delivery `fae804401b3641549dabeada3dee60d5`: turn ran (response 32 chars, delivered to log); relay index unchanged. **PASS** |
| 2. Opted-in route (`chats: [webhook:ears55]`) | Delivery `00a9942f57d64f6391f4dcac5eb5c6fe`, reply 397 chars with the fabricated key. `msg_5553000ab5144d1983c7d32fbaece3e7`: detected 22:39:58.942 → started 22:39:59.049 → **finished 22:40:21.210 UTC**, same device/app. Stored object identical in shape to the ntfy one (297 chars, `…`, `«redacted:sk-…»`). **PASS** |
| 3. Second route not opted in | Route `ears55quiet`, delivery `574f4a2d07424eec9c6181d317293c67`: turn ran (36 chars), relay index unchanged. **PASS** |
| 3. Cron turn | Proven on ntfy above; the exclusion keys on platform `cron` / `current_cron_execution()`, not the delivering gateway. |
| 4. `/earshot test` via webhook | **Not applicable:** webhook admission refuses slash-command messages (`Native admission refused: invalid_params (command)`) — webhook has no command surface. The command path is proven on ntfy and CLI. |
| 5. Outage | Proven on ntfy above; the send path (bounded queue + one worker thread) is platform-independent. |

## CLI bonus

`/earshot on` in a CLI session opted in `local:-`; the next CLI turn
(`EARS55 CLI turn spoken 20261129.`) was spoken: `msg_24e0a58a27184df0882b90dff448f967`
**finished** 22:43:46 UTC. `/earshot test` on CLI: `msg_82956223ea3b4b3dae98336d934608c2:
receipt finished (detected 22:44:28.370Z, started 22:44:28.470Z, finished 22:44:32.938Z)`.
`/earshot status` reported `Speaker: on`, `2 sent, 0 failed, 0 dropped`, relay 1.1.3 and the
emulator's last beacon.

## Acceptance disposition

| AC | Result |
| --- | --- |
| 1. Default sends nothing | **PASS** on ntfy and webhook real turns (also covered by unit test across telegram/cli/discord/cron). |
| 2. One opted-in chat spoken, redacted, capped; others not | **PASS** on two gateways with receipts above. |
| 3. Hook < 100 ms; outage never delays the reply | **PASS:** unit test `test_hook_is_fast_and_survives_a_dead_relay` (30 turns against a hung relay, max hook time < 0.1 s, bounded queue drops); live outage turn answered in ≈ 5 s with only a plugin warning. |
| 4. validate passes; capabilities match; no token in plugin.json/mcp.json | **PASS:** `hermes plugins validate plugins/hermes --install-deps` passes; the manifest test asserts declared tools/hooks match registrations and that neither file exists. |
| 5. `/earshot test` reports receipt state | **PASS** via ntfy and CLI (`receipt finished` with phase timestamps); webhook has no command surface by design. |
| 6. Real turns on two gateways with receipts | **PASS:** ntfy and webhook, receipts above, plus CLI. |

## Not tested

Telegram (needs the owner to type), any physical phone (S24/S26 untouched), Desktop, TUI, and
SigV4-authenticated bucket reads from the app (the fixture edge read anonymously inside loopback).
Emulator receipts are device playback completion — not human hearing, audibility (the emulator ran
`-no-audio`), or locked-screen proof.

## Cleanup

Gateway stopped; both webhook routes removed; the cron job removed during the run; emulator and the
private ADB server on 5077 stopped; `adb reverse` torn down; the app and eSpeak uninstalled and
`tts_default_synth` restored to `null`; relay, moto, the HTTPS edge and the output-topic subscriber
stopped. Credential-bearing scratch (profile `.env`, fixture tokens, the read-path file, route
secrets in `webhook_subscriptions.json`, relay DB, session/log runtime) deleted; sanitized notes
only. The inert AVD definition remains under the scratch dir. No production profile, service,
bucket, vault item or device was modified.
