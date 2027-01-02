# Automate

Status: **tested** on 2027-01-02. An Automate HTTP request block sent a message through a disposable relay; the relay stored the exact text and returned a `stored` receipt. Phone playback was **not** tested.

## Build the flow

1. Create a flow and add an **HTTP request** block. Connect **Flow beginning** `GO` to the request block's `IN`.
2. Set **Request URL** to the relay base URL plus `/v1/messages`; use HTTPS except in an isolated test. Set **Request method** to `POST` and **Request content type** to `JSON`.
3. Set **Request content body** to the expression:

   ```text
   jsonEncode({"text":"Hello from Automate"})
   ```

   Replace the string with your flow's text expression. `jsonEncode` constructs JSON rather than interpolating text directly.
4. Set **Request headers** to an Automate dictionary expression with an `Authorization` entry whose value is `Bearer ` followed by the relay token. The test used a disposable token directly in this field. Do not put a real token into a flow you share or export; establish your own private input mechanism first. A variable-based token input was not exercised in this test.
5. Save the flow and press **Start**. `202` means the relay stored the message, not that a phone played it. The message ID can be used with `GET /v1/messages/{id}` to inspect the receipt.

No flow export is supplied: the tested flow contained a disposable credential, and a credential-free export was not verified.

## What was tested

| Item | Value |
| --- | --- |
| Automate | 1.54.0-play, installed from Google Play |
| Android | Android 16 (API 36), dedicated Play emulator |
| Relay | earshot-relay 1.1.3, source checkout `2429fcf`, HTTP via emulator host alias |
| Bucket | Disposable local MinIO bucket |
| Result | Starting the flow produced `POST /v1/messages` `202`; the object text was exactly `Hello from Automate`; receipt was `stored`. The request header used a disposable test token directly. |

**Not tested:** credential-free flow import/export, the variable-based token expression, dynamic text input, quote or newline handling, HTTPS, a physical device, or phone playback.
