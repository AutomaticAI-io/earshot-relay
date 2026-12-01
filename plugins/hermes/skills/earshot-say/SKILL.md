---
name: earshot-say
description: Use when the user wants something said out loud on their Android phone, asks to be told when a task finishes while away from the screen, or asks whether the phone played a message. Call the earshot_say tool from the earshot-relay plugin.
---

# Earshot: speak on the user's phone

The `earshot-relay` plugin connects this profile to the user's own earshot-relay. The relay
stores the text in the user's own S3 bucket, and the Earshot Android app speaks it, with
the phone locked too.

## When to call earshot_say

- the user said "tell me when ...", "let me know out loud when ...", "say it on my phone"
- a long job the user is waiting on finished, failed or needs a decision
- the user asked for an alert while they are away from the screen

Do not call it for every reply. Speaking every final reply in a chat is the plugin's reply
speaker, which the user turns on with `/earshot on`; calling the tool in such a chat speaks
the same news twice.

## How to speak well

- One or two plain sentences. No markdown, code, URLs, emoji or lists.
- Never secrets, tokens, passwords or private data. The plugin redacts known credential
  shapes, but the text is still stored in the bucket as a plain object and spoken aloud.
- The tool returns a message id and a status. `stored` means it reached the bucket, not
  that it played: say "sent to your phone", never "you heard it".

## Receipts

Pass `wait_s` (up to 60) when the user wants to know it played. The returned `status` is
the relay's combined playback answer, so a phone paired with the relay counts too; `final`
says whether waiting longer could still change it. Word the answer the way the status
words it:

- `finished`: the phone finished playing it. Not proof a person heard it.
- `stored`, `detected`, `started`: on its way, not finished yet.
- `skipped`: the phone started playing it and the user skipped it.
- `failed`: the phone tried and could not play it. `missed`: it did not play (stale,
  unavailable audio, or the bucket changed).
- `unconfirmed`: the phone has not reported back yet; this can still change.

Use the receipt's hint when it has one; never invent a reason. `/earshot test` and
`/earshot status` are the user's own checks.

## Limits

Android only, one way: the phone cannot answer through Earshot. When the user paused
Earshot (`/earshot pause`), the tool refuses; tell them `/earshot resume` turns it on.
