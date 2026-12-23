# Installation-local notification sound catalog

This is an inert Python library, not a relay endpoint or a seat/player integration. Each installation must configure its own persistent, private catalog directory. The host supplies a directory in its own trust domain; both standalone host and relay can use the same library without depending on each other. For separate installations use separate directories. Protect the parent directory and backups against other users and untrusted processes. A new catalog directory is created with mode 0700 and its database with 0600, subject to umask; existing permissions are not altered or audited. SQLite's adjacent journal files inherit OS/SQLite behavior and the directory boundary. The catalog is not encrypted. There is no public-storage adapter; opaque names do not provide confidentiality. This library handles no private speech and enforces no producer public-target rules; those remain the actual speech producer's responsibility. Any future HTTP/CLI/MCP entrance must enforce its host trust boundary.

```python
from earshot_notify.catalog import Catalog

catalog = Catalog('/private/persistent/installation-catalog')
items = catalog.list()                         # Result per ID, status and hint
with open('/private/my-sound.wav', 'rb') as stream:
    catalog.upload('my-sound-v1', 'My alert', stream, 'audio/wav')
result = catalog.preview('my-sound-v1')        # same data that was verified
if result.status == 'available':
    playable_bytes, media_type, sha256_hex = result.data, result.media_type, result.digest
# For the existing resolver's bool callable: sound_available=catalog.sound_available
```

`check(id)` is the same full integrity and readability check without returning bytes. `preview(id)` reads and validates bounded complete bytes before returning them. Status is `available`, `unavailable` (missing ID or packaged file), `invalid` (corruption, unsupported or mismatched data), or `unknown` (storage or access could not be determined); all non-available states carry repair hints and the boolean adapter returns false. No substitution, map change, approval, seat playback or human hearing is implied. Database failure during `list()` produces one `unknown` result with empty ID instead of an apparently empty catalog. Catalog creation and upload storage errors raise exceptions, rather than claiming success.

IDs follow the landed sound-map slug validator. Each ID is bound permanently to both SHA-256 bytes and media type; upload collision always fails, including identical bytes. Use a new ID for replacement, including starter-pack updates. SQLite transactions publish the complete uploaded blob and metadata together. Back up and restore the whole directory; deleting or tampering with the catalog destroys its immutability history. Installing a new package never rebinds an existing ID. A changed or missing packaged asset is invalid/unavailable, not silently replaced. The packaged ID/digest manifest must retain old IDs and files in later releases. Local database and package are trusted administrative inputs, not a defense against an attacker able to rewrite both.

Uploads accept **only** canonical RIFF/WAVE PCM with a 16-byte fmt chunk followed directly by one data chunk; mono/stereo, 8/16-bit integer PCM, 8–48 kHz, at most 5 seconds and 960,044 total bytes. A data chunk with an odd byte count requires one RIFF alignment byte after the data: the data chunk size excludes it and the enclosing RIFF size includes it; its value is not constrained. This intentionally narrow subset is playable WAV recognized by the relay; other valid WAVs and other relay formats are not accepted. Input is bounded while reading, then its entire structure, frame alignment, lengths, rate and duration are checked before transaction publication. The declared type must be exactly `audio/wav`; a filename is not consulted and neither MIME nor extension can override actual bytes. Empty, oversized, malformed, trailing/truncated, compressed, or mismatched data raises `MediaError`; read failures propagate. PCM decoding requires no external runtime or unbounded codec resources. The uploader must have rights to use and distribute their content and is responsible for content safety; validation is not a malware or content-safety guarantee.

## Starter pack and rights

The three original WAVs were originally synthesized for this project by the Hermes coding agent (AutomaticAI project contributor), using the checked-in `scripts/generate_notification_sounds.py`: deterministic mathematical tones/envelopes and seeded pseudorandom filtered noise, no third-party samples, recordings or external CC0 assets. They are contributed under this repository's MIT license, including redistribution and modification rights, with the license notice retained. `school-bell` is a synthesized multi-partial decaying bell; `chime` is a three-note synthesized sequence; `deploy-whoosh` is tapered filtered synthetic noise. These are descriptions of the synthesis, not listening findings. The generator performs the synthesis and WAV encoding; no other transformation or source asset was used. Digests are pinned in `catalog.py`; packaged files must be retained in the wheel.

### EARS-164 replacement

`school-bell-v2` is an original synthesis authored by the Hermes coding agent for AutomaticAI, under this repository's MIT license. `python scripts/generate_clapper_bell.py` creates only the new WAV: eight tapered attacks over inharmonic decaying sinusoidal modes, mixed and scaled, with a final linear fade and 16-bit mono 16 kHz PCM encoding. No samples or third-party sources were used. SHA-256: `a8ab1c13e7e3982032071c022e2744332340e2e6450c82fbc05d842e6055655a`. The legacy generator and all existing assets remain unchanged; `school-bell` remains `d9302a6f617bf0de47fb803605b7f43825229a90a4b4905c4fdabdcda09a2ccd`.

New starter IDs are chosen transactionally on installation: use the preferred ID if free, otherwise try numbered suffixes until free. The permanent asset-to-ID binding is persisted alongside the catalog; listings expose the chosen ID. Existing upload bytes and media types are never rebound. Back up the whole catalog, including bindings, together. This mechanism applies to later starter additions too; future packages must retain existing manifests and assets. CI installs the built wheel outside the checkout and runs `scripts/check_wheel_starters.py`. Using a fresh catalog and a pre-binding catalog upgraded twice, the script previews every starter in `STARTERS` and checks its bytes, digest and media type, so a missing or altered packaged WAV fails CI.

Free local signal analysis on 2026-12-23: eight authored onsets 0.16 s apart (6.25 Hz), each followed by a rise in 10 ms RMS; first-strike FFT peaks 522.95, 811.04, 1246.95, 1762.94 and 2519.04 Hz (ratios 1, 1.551, 2.384, 3.371, 4.817). RMS fell from 0.09149 at 1.2–1.4 s to 0.001244 at 2.8–3.0 s. Peak 0.39041 (8.17 dBFS headroom), zero clipped samples, first and last samples zero, maximum in final 5 ms 0.000061. These edge measurements do not prove inaudibility of clicks. Blind describe/judge and human listening were not performed; paid panel calls remain unapproved and are a nongating evidence gap. Acoustic measurements do not establish perceived source or quality.

**Blind listen (audio-ear `describe`, 2026-12-23, panel gemini-4-carbon, gpt-6.3-astra, qwen3.8-omni-flash, $0.04 total, no brief).** Run after landing as part of the independent review. All three models heard synthetic, dry sounds:

- `school-bell`: a single electronic ding or ringer (microwave, lift, desk bell), "not much like a mechanical school bell". All three models agree it does not read as a school bell. Two noted a slight wavering or shimmer.
- `chime`: a clean electronic UI or phone notification of two to four notes, thin, with no low end.
- `deploy-whoosh`: a filtered white-noise swell or air rush, about 0.4–1 s. Two models said it ends abruptly, one heard a click at the end, and one noted a slightly overloaded peak.

These are descriptions, not a taste verdict, and they gate nothing. The concrete finding is that `school-bell` is mislabelled for what it sounds like. The replacement described above uses a separate ID; the original binding remains unchanged.

The EARS-143 revision-store validation port is not present in the base revision; its integration is unproved and belongs to EARS-149. EARS-148 owns actual delivery-time rechecks and the reusable delivery caller. This library does not register a catalog, deploy, route, or publish any events.
