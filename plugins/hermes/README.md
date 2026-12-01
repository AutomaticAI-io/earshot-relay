# Earshot for Hermes

A native Hermes plugin that speaks agent messages on your Android phone through your own
[earshot-relay](../../README.md) and S3-compatible bucket. The Earshot app plays them with
the phone locked too.

- **`earshot_say` tool**: the agent says a sentence on purpose ("tell me out loud when the
  build is done") and can wait for the phone's playback receipt.
- **Reply speaker** (`post_llm_call`): speaks a chat's final replies, only in the chats you
  opt in with `/earshot on`. Off everywhere until then.
- **`/earshot` command**: `on`, `off`, `test`, `status`, `pause`, `resume`.
- **Bundled skill** `earshot-relay:earshot-say`: when to speak and how to word receipts.

Android only. You run the relay; nothing goes to a service of ours.

## Install

The plugin lives in this repository under `plugins/hermes`, and its catalog key and manifest
name are `earshot-relay` (the bare `earshot` name belongs to an unrelated upstream project).
Until it is in the Hermes plugin catalog, link it into a profile:

```sh
git clone https://github.com/AutomaticAI-io/earshot-relay
ln -s "$PWD/earshot-relay/plugins/hermes" ~/.hermes/plugins/earshot-relay
hermes plugins enable earshot-relay
```

`hermes plugins enable` asks for two values and stores them in the profile's `.env`:

| Variable | What |
|---|---|
| `EARSHOT_API_URL` | Your relay's base URL, e.g. `https://relay.example.com` |
| `EARSHOT_API_TOKEN` | The relay's main token (`EARSHOT_RELAY_TOKEN` on the relay host) |

The plugin reads them only through Hermes's profile secret scope. They never go in
`plugin.yaml`, `config.yaml` or any file in this directory. Restart the gateway (or start a
new CLI session) so it loads the plugin.

## Use

In the chat you want spoken (a Telegram DM, a Discord channel, the CLI):

```
/earshot on       this chat's replies are spoken from now on
/earshot test     says a test sentence and waits up to 45 s for the receipt
/earshot status   speaker state, this chat, the relay and the phone's last beacon
/earshot off      stop speaking this chat
/earshot pause    stop all Earshot speech from this profile (tool too); /earshot resume undoes it
```

`/earshot test` reports `finished` only when the phone sends receipts. A phone paired with the
relay (protected pairing, Earshot Beta 0.1.22 or later) reports by itself, and the relay must be
built from main at the EARS-96 commit or later for the plugin to see it. A phone set up from a
bucket link needs the app's **Optional HTTPS beacon endpoint** set to the beacon URL the relay
prints (`earshot-relay status`).

Local surfaces (CLI, TUI, Desktop, ACP editors) share one opt-in: `/earshot on` in any of them
covers all. Opt-in is per chat, not per thread: `/earshot on` in one Telegram forum topic or Slack
thread speaks the whole chat.

## What is spoken, and what never is

A reply is spoken only when all of these hold:

1. The speaker is on (`enabled`, default on) and not paused.
2. The turn's platform is in `platforms` (default: telegram, discord, slack, signal, whatsapp,
   email, ntfy, matrix, cli, tui, desktop, local).
3. The chat was opted in with `/earshot on`, or is listed in `chats` as `platform:chat_id`.

Cron, subagent and kanban-worker turns are never spoken, even if listed. Webhook and API-server
turns are off the default list; add `webhook` to `platforms` and list the route under `chats` as
`webhook:<route>` (Hermes mints a fresh chat id per delivery, so webhook opt-in is per route). A fresh install with no
opted-in chat sends nothing.

Before anything leaves the machine the reply goes through Hermes's own secret scrubber at its
strongest setting (`ctx.redact_text(force=True)`), then it is cut to `max_chars` (default
1500) at a sentence or word boundary, ending with an ellipsis. The scrubber masks credential
shapes (keys, tokens, URL passwords); it does not remove other private content, so only opt in
chats whose replies you are fine having stored in your bucket. The relay strips markdown, emoji
and URLs (`normalize`). Each reply is sent once (an `Idempotency-Key` from the turn id).

**The `earshot_say` tool is not gated by opt-in.** The agent calls it on purpose, so it works
from any turn the agent can call tools in, including a cron job ("tell me out loud when the
backup is done"), a subagent or a kanban worker, whatever `enabled`, `platforms` and `chats`
say. Its text gets the same scrubber and a fixed 1000-character cap. `/earshot pause` stops it
along with the reply speaker; removing the `earshot` toolset from a profile removes it.

## Settings

`hermes plugins config earshot-relay`, or under `plugins.entries.earshot-relay.settings` in `config.yaml`:

| Key | Default | Meaning |
|---|---|---|
| `enabled` | `true` | Master switch for the reply speaker. Opt-in per chat still applies. |
| `platforms` | see above | Platforms the speaker may use. |
| `chats` | `[]` | Extra opted-in chats, `platform:chat_id` (`local:-` for CLI/TUI/Desktop). |
| `max_chars` | `1500` | Longest spoken reply, 50 to 4000. |
| `channel` | `""` | Relay channel; empty uses the relay default. |
| `tag` | `hermes` | Relay hygiene tag. |
| `coalesce_window_s` | `0` | Above 0, the relay holds a reply this long and plays only the latest one for the tag. |

## Disclosure

- **Network:** the final reply text of opted-in chats, and whatever the agent passes to
  `earshot_say`, is sent over HTTP(S) to the relay URL you configured, and the relay writes it
  into your bucket as a plain text object anyone who can read that bucket can read. Use a
  private bucket. `/earshot status` and `/earshot test` also read the relay's status and
  receipts. Each request carries a User-Agent with the plugin and Hermes versions, the `tag`
  setting and, for replies, an `Idempotency-Key` made from the turn id. Nothing goes anywhere
  but your relay.
- **Credentials:** `EARSHOT_API_TOKEN` is the relay's main bearer token, which can send, list
  and read receipts on that relay. It is read from the profile's secret scope on each hook or
  tool call and held only in memory. It is sent only to the relay URL: the plugin follows no
  redirect at all (a redirect is reported as an error naming its target), so neither the token
  nor reply text is replayed to a URL you did not configure.
- **Background work:** one daemon thread per profile sends queued replies, so a slow or down
  relay never delays a reply. At most 16 replies wait; more are dropped and logged. The thread
  is stopped when the plugin unloads (queued replies get about 2 s to go out). `earshot_say`
  sends on the turn itself: up to 10 s for the send, plus the `wait_s` the agent asked for (at
  most 60 s). `/earshot test` waits at most 45 s. Each returns its receipt or an error; nothing
  waits for a person.
- **Stored data:** the opted-in chat list (`platform:chat_id` keys), the pause flag and up to
  64 session-to-chat mappings from where `/earshot on` ran live in the plugin's own state under
  `<HERMES_HOME>/plugin-data/`.
- No telemetry, no shell commands, no self-updating. The plugin reads no files outside its own
  `skills/` directory and its plugin state.

## Do not run it next to another Earshot speaker

Run one speaker per profile. This plugin replaces the shell hook from the Earshot Hermes recipe
(`examples/hermes/earshot-say.sh`) and the operator edition's Holocene mirror; with either
of them on as well, every reply plays twice. The MCP path (`mcp__earshot__say`) can stay
configured, but an agent that calls both `mcp__earshot__say` and `earshot_say` speaks twice.

## Limits

- Hermes fires `post_llm_call` before the platform delivers the reply, so a spoken reply is
  not proof the chat message arrived.
- A receipt records what the phone did (device playback), never that a person heard it.
- **`plugins.isolation: host`** (off by default): the hook then runs in a separate process that
  cannot see the turn's chat id, so the speaker matches the session where `/earshot on` ran.
  Run `/earshot on` again after `/new` or when a chat's session changes, and expect `chats`
  entries to match only local surfaces. A changed `EARSHOT_API_TOKEN` is picked up when the
  plugin host restarts. In-process (the default) has none of these limits.
- **Tested** (2026-11-29, Hermes 0.23.4, Earshot beta on an Android 16 emulator, so receipts are
  device playback, not a physical phone): a self-hosted ntfy gateway, the webhook gateway and the
  CLI reached `finished` receipts; a second chat, a second webhook route and a cron turn stayed
  silent; a relay outage left the reply untouched. **Untested:** Telegram, Discord, Slack, TUI,
  Desktop and physical phones. Evidence: [`docs/verification/ears-55-hermes-plugin.md`](../../docs/verification/ears-55-hermes-plugin.md).
