# EARS-66 — independent quality review

**Exact reviewed commit:** `bb1ee13a7e7b068a7389221ecc507bd6e6d13dee`  
**Base:** `7aeb625cd32ede2fc22fb4b697e15d1a884849ec`  
**Read-only candidate:** `/home/delorenj/code/earshot-relay/.worktrees/ears-66-device-pairing`

## Blocking findings

### Q1 — P2: valid generated session references intermittently break the documented owner CLI

**Locations:** `src/earshot_relay/admin.py:104–109`; generation at `src/earshot_relay/pairing.py:199–212`; executable examples at `docs/device-pairing.md:41–44`; affected test at `tests/test_pairing.py:408–418`.

`secrets.token_urlsafe(32)` can produce a session beginning with `-` (approximately 1/64 of sessions). `pair-inspect` and `pair-approve` consume the reference as an argparse positional, without protecting it from option parsing. Shell quoting does not fix this. Consequently, an ordinary successfully created and claimed session cannot be inspected or approved using the documented commands. The existing CLI test has the same random failure.

**Independent, unmodified-suite reproduction:** the first dedicated pairing run generated `-XQLnBwiC2q2e3kuxOFI8lyDcFyJ99GMprcxmKxekYk`. `main(['admin','pair-inspect',ref,'--owner-fd',...])` raised `SystemExit: 2`, with `earshot-relay: invalid administration arguments`. Result: **1 failed, 34 passed in 13.67s**. A subsequent run passed all 35; that does not invalidate the failure.

**Deterministic real-entrypoint reproduction:** in a private fixture, replace only token randomness with `'-' + 'A' * 42`; run actual `main` for `pair-start` with the pipe-supplied fixture owner. Start returns 0 and this valid locator. Generate device keys and claim normally. Run the actual documented `pair-inspect "$SESSION" --owner-fd ...` and `pair-approve "$SESSION" --fingerprint ... --reader-handoff ... --owner-fd ...`. Both exit 2 before dispatch; the session remains `claimed`. No parser or pairing logic was reimplemented.

**Correction:** make the entire generated reference alphabet usable at the CLI boundary, and document the safe invocation. A named session argument using `--session=...`, or correctly placing all options before a positional `-- "$SESSION"`, are possible approaches. Add deterministic leading-dash coverage; do not merely seed the test to avoid this case or reduce secret randomness.

### Q2 — P2: pairing introduces concurrent access to the non-thread-safe shared rate limiter

**Locations:** `src/earshot_relay/pairing.py:327–336`, specifically `relay.limiter.take(channel)` at line 332; worker dispatch at `src/earshot_relay/pairing_api.py:82–84`. Unchanged shared helper: `src/earshot_relay/service.py:91–105,124–133`; normal send admission: `service.py:548`.

The new API executes the complete one-shot send in a worker thread and calls the shared `RateLimiter` there. Normal HTTP sends reserve the same limiter from the ASGI event-loop thread. Its availability checks and deque append are not synchronized. The control transaction only serializes control-DB users; it does not serialize a normal owner send's rate reservation. Two sends can both be stored against a one-send budget.

**Real-API deterministic reproduction:** enroll a fixture speaker normally; configure the actual shared limiter with `RateLimit(1,60)`. Supply a clock that returns `time.monotonic()` but pauses the pairing worker on its third clock call, immediately before `SlidingWindow.take()` appends its stamp, after the availability checks. This represents thread preemption; neither limiter admission code nor writer code is replaced. While paused, POST an authenticated normal `/v1/messages` send on the same TestClient/app. Release the pairing worker.

Actual result:

```text
global 1/min budget, pairing thread preempted at stamp:
normal HTTP=202, pairing HTTP=200 stored,
writes=2, window events=2; later normal=429
```

Both objects were passed to the fixture writer through actual API entrypoints. `service.py` is identical to base; this candidate introduces the worker-thread caller to a helper whose ordinary send reservation path runs on the event loop. The defect affects the established global budget, not just a pairing-specific counter. The per-enrollment one-shot protection still holds; this is not an unlimited-send or key-authentication bypass.

**Correction:** synchronize all shared limiter admission/refund operations across worker/event-loop callers, or arrange pairing reservation through the same serialized execution context as ordinary sends. A lock private to pairing is insufficient. Add an API-level concurrency test covering pairing versus normal traffic.

## Quality verdict

**REQUEST CHANGES on this exact candidate:** repair Q1 and Q2 before quality approval. The broad green run does not cover these concrete wrong outcomes. This is an independent quality recommendation; the parent retains ticket writes, acceptance and landing authority. No board operation was performed.

## Execution and safety

- Inspected the actual base-to-candidate diff across **all 15 changed paths**: README, device-pairing and scoped-access docs, checkpoint, OpenAPI, pyproject/lock, verifier, admin/API/CLI integration, the three pairing modules, and the pairing tests. Traced adjacent Control, Store, storage adapter, service admission, error/access logging and fixtures.
- Inspected `scripts/verify_pairing.py` **before execution**, along with its checkpoint and fixture/network/subprocess boundaries. Used the existing `/home/delorenj/code/earshot-relay/.venv/bin/python`, **`-I -B`**, an `env -i` environment, private HOME/TMPDIR/cache/basetemps, explicit dummy AWS credentials, and metadata disabled. No shared environment sync/install occurred.
- Executed only in a **0700 private archived snapshot** under `/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears66-quality-t8ZARzKR`. Candidate scripts/source/test bytes were frozen using `git archive` of the exact commit. Final comparison checked **128 committed regular files, zero mismatches**. Reviewer probes were additional files only in that snapshot, not edits to committed candidate source/tests/verifier.
- The exact candidate guard blocked outbound DNS/connections, non-fixture ports, operational subprocesses and shell fallback. Only ephemeral fixture-owned loopback listeners were used (Moto and TLS/TTS fixtures). No fixed live host-port exception or operational bypass was enabled.
- Candidate HEAD remained the requested commit and `git status --porcelain=v1` remained empty before/after. No code edits, commits, pushes, merges, publication, persistent services, provider/IAM operations, real secret reads or phone operations occurred.

### Actual checks

| Check | Independently observed result |
|---|---|
| Exact verifier, `-q -p no:cacheprovider --basetemp <private>/all tests` | **644 passed, 119 deselected in 94.97s** |
| Exact verifier, dedicated `tests/test_pairing.py`, first run | **1 failed, 34 passed in 13.67s**, Q1 above |
| Exact verifier, dedicated pairing repeat | **35 passed in 13.70s** |
| Nine private real-entrypoint/adversarial probes under unchanged verifier guard | **9 passed in 5.42s**; includes assertions of the Q1/Q2 wrong outcomes |
| Five explicitly inspected non-ffmpeg TTS cases, same safety preamble | **5 passed in 5.10s** |
| `uv lock --check --offline --cache-dir <private>/uv-cache` in snapshot | Exit 0: CPython 3.12.10; **Resolved 87 packages in 0.85ms** |
| `git diff --check <base> <candidate>` | Exit 0, no output |
| Final archived-source byte comparison | **128 files; mismatches=[]** |

The five supplementary TTS cases were `test_voice_override_and_no_leadin`, `test_device_speech_still_default_with_tts_configured`, and the three `test_tts_failures_never_fall_back` variants (provider error, tiny audio, timeout). They use the real local stub and actual S3 adapter/Moto, zero lead-in, no subprocess. A private wrapper applied the exact verifier safety preamble but not its coarse whole-file deselection rule. No network/subprocess allowance was widened.

### Honest exclusion attribution

The 119 exclusions are deliberate verifier selection, **not passes**. Collection-only inventory reproduced:

| File | Deselected cases |
|---|---:|
| test_cli.py | 1 |
| test_elevenlabs.py | 1 |
| test_examples.py | 30 |
| test_gemini.py | 4 |
| test_hermes_hook.py | 27 |
| test_mcp.py | 8 |
| test_providers.py | 6 |
| test_scoped_adapters.py | 3 |
| test_scoped_admin.py | 29 |
| test_scoped_service.py | 2 |
| test_tts.py | 8 |
| **Total** | **119** |

The whole-file `"subprocess."` selector excludes safe cases as well as subprocess cases. Therefore the broad run alone is not complete admin/TTS regression proof. Five of its TTS exclusions were separately verified as described above; **114 distinct repository cases remain unexecuted in this review**. The supplementary probes do not substitute for subprocess owner-crash, stdio MCP, ffmpeg decoding, Docker/provider or hook/example integration proof.

## Other concrete observations and boundary checks

**Nonblocking robustness observation:** `Pairing.__init__` at `pairing.py:158–159` executes schema SQL outside `transaction()`'s sqlite-error normalization. `pairing_api.py:70,86–87` does not catch `sqlite3.Error`. A real SQLite `BEGIN EXCLUSIVE` lock on the disposable existing-schema DB, with only that connection's busy timeout shortened to 50ms for the bounded probe, made the challenge API return **500 `internal_error`**, logging the safe class `OperationalError`; after unlock the same request returned 200. No secret was reflected and no authorization succeeded. This differs from the documented uniform pairing refusal but is not an additional approval blocker here. The initial probe expected plain `Internal Server Error`; the existing global handler correctly returned redacted JSON instead. The corrected assertion was rerun successfully.

Additional private probe results:

- Invalid session JSON types, duplicate JSON keys: generic 403; 8193-byte request: 413; no canary reflection.
- Actual owner CLI with FIFO, hardlink and missing handoffs: exit 1, empty stdout, exactly generic stderr. FIFO input did not hang. Existing candidate tests additionally cover symlink, mode and duplicate-key refusal.
- Sixty successful/refused result requests after real enrollment/test: process FD count **14 → 14** after collection. This is a bounded leak smoke test, not an exhaustive lifetime proof.
- Fixed device-speech test remained independent of a configured TTS sentinel; one `.say` writer call, no server synthesis. Supplementary normal-message TTS tests preserved configured defaults, override behavior, provider failure/timeout handling and **no silent device fallback**.
- SQLite trigger abort during redemption consumption rolled back enrollment and retained `approved`; after removing the fault, exactly one successful redemption (200), replay refused (403).
- SQLite trigger abort after test PUT returned generic 403; reconstructed Control/Pairing exact retry remained `attempted/unknown`, with **one total writer call**. No automatic resend occurred.
- Multiple approved grants (`phone`, `alarm`, `other`) encrypted the exact handoff and selected `other`, the first sorted non-alarm grant, for one normal `.say` test.

## Six-AC quality assessment and limits

1. **Versioning/owner/key binding:** implemented and exercised by the candidate tests, actual local owner CLI and real TLS client/API exchange. Q1 prevents reliable documented CLI completion. Human comparison cannot be proven by a software gate.
2. **Five-minute encrypted single redemption:** integer 300-second TTL, key-bound envelope, exact/replayed/raced exchange and normal restart covered; reviewer-added SQL abort probe confirmed rollback safety. No real-device keystore proof.
3. **Hostile exchanges/no secrets:** reviewed strict body, TLS/origin, transcript and protected-file handling; exercised candidate attack tests and extra malformed/protected-input cases. No concrete credential disclosure reproduced. This is not a substitute for the separately requested security/spec review.
4. **One bounded authenticated normal-channel test:** exact request/message identity, own signed results, one writer attempt and restart refusal covered, including actual boto3/Moto object readback in the candidate suite. **Q2 violates the shared configured rate budget.** No acoustic or phone integration claim.
5. **Persistent revocation/caveats:** candidate restart/revocation and in-flight serialization tests passed. Docs accurately distinguish local enrollment/test revocation from independently authorized MinIO parent/child credential revocation, static bearer S3 reads and already cached audio. No live provider denial/IAM test was performed or inferred.
6. **Legitimate/adversarial tests plus independent review:** independent quality review is now performed on the exact commit, with the two blockers above; it is not approval. Generated OpenAPI equality passed, but pairing response bodies remain untyped `{}` in OpenAPI and the detailed wire/response contract lives in the prose docs. No deployment, proxy trust, Android setup/QR handling, hardware playback or security-review acceptance was verified.

## Deliverables and encountered issues

Only this requested durable report was created outside the review's own private scratch probes. Reproduction helpers remain temporarily under `ears66-quality-t8ZARzKR/` (`source/tests/test_quality_probes.py`, `tts_safe.py`, exclusion inventory and archive comparison helpers); scratch retention is not a permanent artifact guarantee. The detailed triggers/results above preserve the findings without relying on those helpers surviving.

No candidate files were modified. Encountered issues were the real intermittent CLI failure, the reproduced shared-budget race, the nonblocking locked-DB 500, and one corrected probe expectation for the pre-existing redacted global error handler. An incidental `git` status command in the intentionally non-Git archive refused as expected; status and exact-commit checks were subsequently run in the authorized worktree, and the offline lock check ran separately and passed.
