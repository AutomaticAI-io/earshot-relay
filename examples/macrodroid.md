# MacroDroid

Status: **tested** on 2027-01-02. MacroDroid's HTTP Request action sent a message to a disposable relay; the relay stored the exact text and returned a `stored` receipt. Phone playback was **not** tested.

## Create the macro

1. In **Global Variables**, add String variables `earshot_url` and `earshot_token`. Mark `earshot_token` **Make variable secure**, then set the URL to the relay base URL without a trailing slash and the token to the relay bearer token. Use HTTPS except in an isolated test.
2. Add a macro named `Earshot Say`. Give it an **Empty Trigger** for manual testing, or choose the event you actually want to announce.
3. Under **Local Variables**, add a String named `message` and set it to the text to send. The test used `Hello from MacroDroid`.
4. Add **HTTP Request** with method `POST`, URL `{v=earshot_url}/v1/messages`, and headers:

   ```text
   Authorization: Bearer {v=earshot_token}
   Content-Type: application/json
   ```

   Set its text body to:

   ```json
   {"text":"{lv=message}"}
   ```

   Enable **Block next actions until complete**. Optionally save the HTTP return code into a local Integer variable, such as `http_code`.
5. Save the macro. In the macro list, long-press it and choose **Test actions**. A `202` means the relay stored the message; it does not prove playback. Use the message ID with `GET /v1/messages/{id}` to inspect the receipt.

**JSON limitation:** the body uses raw substitution, not JSON encoding. Do not assume arbitrary text, especially quotes, backslashes or line breaks, will work. Escaping and the raw-quote case were not tested in MacroDroid.

A secure variable is cleared when a macro is shared or manually exported, according to MacroDroid's own variable dialog, but it may remain in automatic/cloud backups and exports made by actions. Inspect any export before sharing it. No macro export is supplied: its contents were not verified.

## What was tested

| Item | Value |
| --- | --- |
| MacroDroid | 6.4.6, installed from Google Play |
| Android | Android 16 (API 36), dedicated Play emulator |
| Relay | earshot-relay 1.1.3, source checkout `2429fcf`, HTTP via emulator host alias |
| Bucket | Disposable local MinIO bucket |
| Result | Test actions produced `POST /v1/messages` `202`; object text was exactly `Hello from MacroDroid`; receipt was `stored`. |

The app displayed **Free**, **7 days remaining**, and **Add Free Days**; the effect of expiration was not tested. Also not tested: imported/shared macro, dynamic input from another macro, quote escaping, HTTPS, physical device, or phone playback.
