# EARS-84 relay integration — independent spec/security and quality review

**Scope:** exact committed candidate `584cb5248a2b231a094eba707922135cb1d72f97`, frozen with
`git archive` under `/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears84-independent-review-qAtvEmcG/tree`.
Integrated source checkpoint `c196267a7da2c89bca163067cde35f2873301a06`; main base
`a540df2db811253f3a4ce3e7029fe467baf67918`. Review only: no candidate edits, commits, pushes,
provider calls, deployment, Plane writes, or landing recommendation.

**Separate verdicts:**

- **Spec/security: FAIL.** Three independently reproduced attack surfaces remain.
- **Quality: FAIL.** The same attacks crash core commands or stall unrelated request handling;
  the one-shot channel selector also contradicts its own contract.

## Reproduced blockers

### S1 — A guessed pairing reference can hold the single ASGI loop

- `src/earshot_relay/pairing_api.py:212-219` validates only that a pairing reference is base64url-shaped,
  then enters the synchronous session constructor. The ref need not exist.
- `src/earshot_relay/pairing.py:173-178` wraps the constructor in a thread-local lock and calls
  `pairing_ensure_schema`; `control.py:128-145` runs that SQLite DDL/PRAGMA work synchronously
  (`busy_timeout=5000` at `control.py:131-135`).
- `src/earshot_relay/api.py:427-431` is async but makes the blocking call directly, not via
  `run_in_threadpool`.

Reproduction through TestClient in `test_responsiveness.py`:

- With an SQLite write lock held and a guessed 43-character ref, `/healthz` submitted after the
  challenge did not complete within 200 ms. It completed after `0.657s` with a temporary 1.2 s
  production-like busy timeout; the checked-in `busy_timeout` is 5 s.
- With a read transaction (`BEGIN IMMEDIATE`), the pairing request blocked `/healthz` for `1.102s`
  in the same bounded setup.
- Both challenge requests then failed closed with 403.

Consequence: one unauthenticated request can delay unrelated pairing/auth, queue, receipt, and
liveness traffic on a single worker; low-rate concurrency can repeatedly serialize the process.

Repair direction: reject unknown session refs before constructor/schema work and move pairing session
lookup/DDL off the event loop (or use a non-blocking async connection/thread boundary). Keep
fail-closed authorization unchanged.

### S2 — Agent-kit package parsing escapes the boundary with `RecursionError`

`src/earshot_relay/agent_kit.py:199-211` checks manifest size, passes an `allowed_bytes` check for
bytes 0..40,000, then calls `json.loads(data["agent-kit.json"])`. It catches only `UnicodeDecodeError`
and `JSONDecodeError`. The JSON depth guard at `agent_kit.py:220-229` never runs because Python's
parser raises first.

A 32,001-byte package whose manifest is `'[' * 16000 + '0' + ']' * 16000` is within the 40 KB size
limit but crashes the actual `agent-kit inspect` entrypoint with `RecursionError: maximum recursion
depth exceeded` (`cli.py:439 -> agent_kit.py:251 -> agent_kit.py:207`). This is before
`install_agent_kit`'s temp-directory containment (`agent_kit.py:318-343`), and it bypasses the
contracted normalized refusal.

Repair direction: catch `RecursionError` from all package JSON parses, or parse depth-bounded JSON.
Add inspect/generate/install coverage for deep JSON under the size cap.

### S3 — The one-shot speaker test selects by arbitrary channel id, not by documented name

`docs/device-pairing.md:173-175` says the speaker test writes one ordinary `.say` under the first
lexicographically sorted approved non-alarm channel. `pairing.py:448-451` instead sorts `Channel.id`
before looking up names. `Channel.id` is not created from the name (`pairing.py:106` hashes the
channel name; `control.py:157-161` confirms name-derived ids), so order is arbitrary.

Actual signed `/v1/speaker-test/send` reproduction with channel entries
`{'id': 'aa', 'name': 'phone'}` and `{'id': 'zz', 'name': 'other'}` wrote
`phone/09d99ccb9b59f6dd8b1a5dafcba3c434.say`, while the documented first channel name was `other`.
`tests/test_pairing.py:864-870` reproduces the current ID-order behavior but does not assert the
documented name-order contract.

Repair direction: sort approved channel names (with a deterministic tie-breaker), not arbitrary ids,
and pin the multi-name regression to the documentation.

## Independent evidence

- Guarded runner was audited before use. Isolated `env -i`, private HOME/TMPDIR/cache, fixture
  credentials, cloud metadata disabled, no proxy inheritance, fixture-created loopback listeners
  only, subprocesses denied. Runner self-check passed.
- Existing frozen-candidate targets passed:
  `tests/test_pairing.py tests/test_pairing_regressions.py tests/test_agent_kit.py` — **150 passed**.
- Independent adversarial set — **8 passed, 2 failed**. Failures are S2 and S3.
- Additional core set (`test_control.py`, `test_api.py`, `test_scoped_service.py`,
  `test_hermes_plugin.py`, `test_contract.py`, excluding two tests whose fixture paths intentionally
  sit outside the profile sandbox): **143 passed**. All 16 post-self-check network denials were
  explicit tests asserting the plugin refuses relay redirects.
- Positive checks: wrong signer/reader and wrong bearer did not spend the one-shot test; replay was
  refused; expiry was enforced; simulated redemption commit failure retained `approved`; a simulated
  post-PUT store failure left retryable `attempted/unknown`; pending revocation persisted; EARS-65
  producer pure functions completed exact-reader owner-CLI approval/HTTP redemption for HTTPS :443,
  IPv4 HTTP :80, IPv6 HTTP :80, and HTTPS :9443; plugin redirect tests prove token/text do not follow
  redirects; EARS-69 artifact secret scanning passed.
- Worker's separate reports (not substituted for the above): full suite 845 passed/7 skipped,
  pairing 59, agent kit 46, supplemental 5, OpenAPI parity, clean worktree/upstream parity. Its raw
  base-to-final whitespace check exited 2 while owned/source checks exited 0; that housekeeping
  discrepancy should be explained but did not drive these verdicts.

## Non-blocking observations

- A failed `storage.put` after speaker-test spend is correctly retryable (`attempted/unknown`), but
  the API returns a generic 403 (`pairing_api.py:371-377`). Operators may need a distinct transient
  failure signal without exposing internals.
- The depth-crash fix should be applied consistently to `agent-kit.json`, `examples.json`, and
  generated `agents.json` parses.
- S1–S3 were present in the prerequisite EARS-66/EARS-69 source and were preserved byte-for-byte by
  the integration; they are missed prerequisite defects, not merge regressions.

## Remaining proof boundaries

These results do not establish live provider IAM denial/revocation, ingress TLS/proxy behavior,
Android keystore/playback behavior, physical playback, human hearing, or full production deployment.
Fixture `.say` writes and signed `finished` reports remain distinct from audio heard on a device.

## Recommendation

Do not land `584cb5248a2b231a094eba707922135cb1d72f97`. Repair S1–S3, rerun the frozen-candidate
pairing/agent-kit/core suites and the independent adversarial probes, then request a new exact-commit
review before any landing authorization.
