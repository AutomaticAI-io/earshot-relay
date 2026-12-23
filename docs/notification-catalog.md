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

`school-bell-v2` is an original synthesis authored for AutomaticAI by the Hermes coding agent and revised by Claude Code, under this repository's MIT license. `python scripts/generate_clapper_bell.py` creates only the new WAV, using the standard library and a fixed seed. It models an electric school bell: a clapper strikes a bright gong about 14 times a second (32 strikes over 2.3 s, with seeded timing and velocity jitter), and the trill tapers as the coil releases into a ring-out. Each strike excites seven inharmonic decaying modes from 1.31 to 6.55 kHz, each paired with a slightly detuned twin for beating. Each strike also adds a 7.0–7.6 kHz contact tick, and six early reflections between 11 and 59 ms give a small room. The output ends with a 120 ms fade to zero, peak-normalized to 0.40, as 16-bit mono 16 kHz PCM, 3.2 s long. No samples or recordings are included. The mode frequencies follow peaks measured from a public-domain recording, described below. SHA-256: `f9fc2d3c59045c7cbb3984f127c360b7de11a631e77b669e3146ad77587731e7`. The legacy generator and all existing assets remain unchanged; `school-bell` remains `d9302a6f617bf0de47fb803605b7f43825229a90a4b4905c4fdabdcda09a2ccd`.

The first `school-bell-v2` bytes (`a8ab1c13…`: eight strikes at 6.25 Hz over 523–2519 Hz modes) were replaced in place on 2026-12-23 after the listening test below. This does not break the rule that IDs are never rebound. Those bytes were never released (the CHANGELOG lists them under Unreleased), and no deployment enables the catalog. So no installation could have bound the old digest. Once a release ships, any change needs a new ID.

New starter IDs are chosen transactionally on installation: use the preferred ID if free, otherwise try numbered suffixes until free. The permanent asset-to-ID binding is persisted alongside the catalog; listings expose the chosen ID. Existing upload bytes and media types are never rebound. Back up the whole catalog, including bindings, together. This mechanism applies to later starter additions too; future packages must retain existing manifests and assets. CI installs the built wheel outside the checkout and runs `scripts/check_wheel_starters.py`. Using a fresh catalog and a pre-binding catalog upgraded twice, the script previews every starter in `STARTERS` and checks its bytes, digest and media type, so a missing or altered packaged WAV fails CI.

**Reference.** "Old school bell 2.ogg" by ezwa, Wikimedia Commons, public domain. It was used only as the judge reference and as a source of measurements, and it is not shipped. Measured partials span about 2.57–6.99 kHz, the spectral centroid is about 4.7 kHz, and the strike rate is about 8.8 Hz. The first v2 had a centroid near 1 kHz and struck at 6.25 Hz.

**Local signal analysis of the shipped bytes.** Spectral peaks are 1310, 2590, 3297, 4357, 5142, 6076 and 6550 Hz, with a centroid of 3621 Hz. The peak is 0.4000 (about 8 dB of headroom), with zero clipped samples and zero first and last samples. The maximum in the final 5 ms is 0.00003. Measurements do not establish how the sound is perceived.

**Paid listening, approved by the operator, at most $0.20; spent about $0.173.** The audio-ear panel was gemini-4-carbon, gpt-6.3-astra and qwen3.8-omni-flash, with no brief.

1. `describe`, first v2 against `school-bell` ($0.033). All three models heard the first v2 as a synthetic telephone ringer or FM alarm, with identical strikes, no rattle, thin low end and a dry room.
2. `describe`, candidates A and B ($0.042). A was an 8.8 Hz strike rate. B was a 16 Hz trembler, which the models heard as a "synthesized electric fire alarm bell" and an "old telephone". Both had robotic, identical strikes, crude noise clicks, buzzy beating and an abrupt end.
3. `describe`, candidate C, the shipped bytes ($0.024). The models heard a "shrill little metal alarm bell rattled rapidly, like old telephone/wind-up alarm clock" (gpt), "a cheap digital alarm, toy telephone ring, or synthesized school bell" (gemini) and "a small hand bell / UI ping" (qwen).
4. `judge`, against the PD reference ($0.075). The first v2 scored 2 / 1.5 / 3, B scored 4 / 4.5 / 6 and C scored 5 / 5.5 / 7.8. All three judges preferred C. Their remaining advice was to add body modes at 550–1000 Hz, add a grittier metal-on-metal transient, use less regular damping and add micro-pitch wobble. The sound is still recognizably synthetic. A future revision of this starter, under a new ID, could use that advice.

The calls were billed to the ambient `OPENROUTER_API_KEY`, not the dedicated audio-ear key, because of a key-precedence bug in `ear.py`. That bug has been fixed in the skill. Model descriptions are evidence, not a taste verdict, and they gate nothing.

**Blind listen (audio-ear `describe`, 2026-12-23, panel gemini-4-carbon, gpt-6.3-astra, qwen3.8-omni-flash, $0.04 total, no brief).** Run after landing as part of the independent review. All three models heard synthetic, dry sounds:

- `school-bell`: a single electronic ding or ringer (microwave, lift, desk bell), "not much like a mechanical school bell". All three models agree it does not read as a school bell. Two noted a slight wavering or shimmer.
- `chime`: a clean electronic UI or phone notification of two to four notes, thin, with no low end.
- `deploy-whoosh`: a filtered white-noise swell or air rush, about 0.4–1 s. Two models said it ends abruptly, one heard a click at the end, and one noted a slightly overloaded peak.

These are descriptions, not a taste verdict, and they gate nothing. The concrete finding is that `school-bell` is mislabelled for what it sounds like. The replacement described above uses a separate ID; the original binding remains unchanged.

The EARS-143 revision-store validation port is not present in the base revision; its integration is unproved and belongs to EARS-149. EARS-148 owns actual delivery-time rechecks and the reusable delivery caller. This library does not register a catalog, deploy, route, or publish any events.
