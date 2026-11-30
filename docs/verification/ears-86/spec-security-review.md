# EARS-86 independent spec/security review

**Verdict: PASS for the EARS-86 acceptance/security criteria at `fe45a4ff2eed9b47c6fe37d5cae331fe9c4d32ad`.** No actionable regression or acceptance blocker was found in this change. This is an independent fixture/source review, not implementation approval for deployment, a board transition, or a physical-speaker claim.

## Findings

### EARS-86 change: no actionable findings

The public schema gate precedes dispatch/SQLite for all six routes. Speaker admission checks the exact active device/enrollment pair without seeking a write lock. Neither that lookup nor possession of individually valid identifiers authorizes a protected effect: the real transactions recheck identity, revocation, signing proof and live Control binding. The final send transaction still serializes provider PUT with revoke.

### P3, pre-existing, non-blocking: refusal cache headers do not match the pairing documentation

- **Location:** `src/earshot_relay/pairing_api.py:99-101`, `src/earshot_relay/api.py:504-515`; documentation `docs/device-pairing.md:113-115`.
- **Trigger:** POST `{}` as JSON to any of the six pairing/speaker-test routes at the configured HTTPS origin.
- **Actual result:** generic 403 as intended, but neither `Cache-Control` nor `Pragma` is present. Only the successful `JSONResponse` in `pairing_api.py` supplies them; the shared `ApiError` handler does not.
- **Attribution:** a separate six-case real-ASGI witness failed identically on both exact candidate and base `30e6ed6eccd3565defc442b4baa6dfea07d2dbff`. The documentation's blanket response-header statement also predates EARS-86. This is not a regression introduced by schema validation or device prechecking.
- **Consequence/correction:** the documented no-cache policy does not cover refusals. The tested refusal bodies contain only constant generic text, so this did not expose a session or credential. A separate narrow repair should consistently add the documented cache headers to pairing error responses, or explicitly narrow the documentation. No repair was made or authorized by this review.

## Revision and isolation

- Reviewed repository: `/home/delorenj/code/earshot-relay/.worktrees/ears-86-pairing-validation`.
- **Exact reviewed and executed candidate:** `fe45a4ff2eed9b47c6fe37d5cae331fe9c4d32ad`.
- **Base:** `30e6ed6eccd3565defc442b4baa6dfea07d2dbff`.
- Implementer's tested code checkpoint: `08bc20562000a70561d2942fe92d139d839f699d`. Independently confirmed that its diff to the reviewed candidate contains only `docs/verification/ears-86/` evidence, not executable source/tests/guards/dependencies/OpenAPI.
- Independent run root: `/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears86-spec-security-SyOHuIDh` (0700). Both candidate and base were frozen with `git archive <exact-SHA>`, not copied from a mutable working tree. Candidate execution tree is `$RUN/tree`; base is `$RUN/base`.
- Candidate archive SHA-256: `8e7103fc83b3fd51f4c0ab7e70072f14cf0192ab5021b37b454232dc4c5248a1`.
- Base archive SHA-256: `3f46304017a5647a7a4662b465a190ec72b32b148fd3b1294976c260fff249bf`.
- **After execution, all 222 tracked candidate files matched the exact archive byte-for-byte, both in the frozen tree and in the original worktree.** Original worktree HEAD remained the reviewed SHA. Its initial status was clean. This report is the only candidate-tree file authored by this reviewer; the parent owns its commit. No app edits, test repairs, pushes, merges or board writes were performed.

Read global policy and the code-reviewer, concurrent-readonly-fixture-review, Earshot scoped relay and fixture-safety guidance before execution. Read both guards before invoking them. Test processes used empty environments, private HOME/TMPDIR/cache, synthetic AWS values, disabled cloud metadata, no proxies/inherited service credentials, and fresh pytest basetemps. The existing private discovery-enabled interpreter was reused read-only:

`/home/delorenj/.hermes/profiles/earshot-pm/cache/scratch/ears86-pairing-m9wr9h8f/venv/bin/python`

Actual versions: Python 3.12.10, pytest 9.2.0, zeroconf 0.154.0, cryptography 50.0.2, FastAPI 0.165.0, httpx 0.28.1. Import provenance explicitly resolved `pairing.py` and `pairing_api.py` from the independent frozen `$RUN/tree/src`, not the implementer's source checkout or editable-install source.

## Executed results

Counts overlap; do not add them. No final gate used a test exclusion or deselection.

| Independent execution | Actual result |
| --- | --- |
| Full README development suite, discovery extra, unchanged full-suite guard, through `heavy`, outer timeout 600s | **Exit 0: 1,383 passed, 7 skipped in 171.38s** |
| Strict unchanged `scripts/test_agent_kit_guarded.py -I -B`: pairing validation, original pairing, pairing regressions, EARS-84 regressions | **Exit 0: 444 passed in 51.02s; 0 post-self-check guard denials** |
| Entire unchanged requested EARS-84 `test_specsec_probes.py` | **Exit 0: 49 passed in 5.77s; 0 post-self-check guard denials** |
| Reviewer-owned adversarial probes, appendix below, strict unchanged guard | **Exit 0: 42 passed in 6.64s; 0 post-self-check guard denials** |
| `scripts/gen_openapi.py --check` under full-suite boundary | **Exit 0; empty output** |
| Same unchanged EARS-84 probe on exact base archive | **Exit 1: 6 failed, 43 passed in 4.67s**; six speaker device/enrollment huge-integer cases returned 500 with `OverflowError` ERROR logs |
| Separate cache-header witness on candidate / base | **Exit 1 / 1: all 6 cases failed identically on each**, generic 403 missing both headers; pre-existing finding above |

The EARS-84 probe was not edited. Source at `/home/delorenj/code/earshot/docs/verification/ears-84-relay-rereview/test_specsec_probes.py` and candidate's preserved copy both have SHA-256:

`491d5daa0718bdbedc956718108c258b03177fc9de5716a508bc2032bee92870`

The full suite's seven skips are exactly its built-in six opt-in Docker SeaweedFS/Garage provider cases and one private-network namespace hook case. They are **unexecuted**, not passes. The full-suite Python guard recorded 18 connection refusals (16 redirect-escape attempts, unrelated loopback port 9, and a closed fixture listener), no external-DNS or operational-process refusal. Its 171 allowed process events were inspected fixture Python/admin/example/media/read-only historical-archive shapes. This is a Python-level fixture boundary, not an OS sandbox. Strict target/probe runs denied every subprocess and permitted only their own dynamically registered loopback listeners; their guard self-checks passed.

## Acceptance and adversarial evidence

### 1. Published schema before SQLite, generic 403 without ERROR

`pairing_api.py:40-55` consumes `request_schema(action)` and enforces required/closed object shape, string types, constants, whole-string patterns and enum values. Current version constants and report enum also reject non-string JSON values despite having no separate string type keyword. `handle` calls the validator at line 97, before worker dispatch at line 98; dispatch constructs `Pairing(..., initialize=False)` only afterwards. Origin/workspace checks before validation do not perform a DB lookup.

The 369 implementer validation cases were independently rerun as part of the 444-case strict target gate. They cover every required field's wrong types, positive/negative huge integers, booleans, arrays/objects, field patterns, enum, constants, extras/missing fields and runtime linkage to the published schema.

The independent raw-wire probes additionally issued **390 generic-403 requests** across all six real ASGI routes, plus six 8193-byte/413 checks. Every required field was attacked with SQLite-overflow boundaries, a 4096-digit integer, a 5000-digit integer rejected by the JSON parser's own limit, exponent overflow, non-JSON NaN/Infinity, boolean/null/array/object, escaped surrogate/NUL and a non-ASCII digit. Duplicate keys and excessive nesting also normalized. A connection sentinel would raise if SQLite was reached; actual connection count was zero, writer effect count zero, ERROR count zero. Each route's OpenAPI request schema was checked equal to `request_schema(action)`.

Raw final output:

```text
WIRE challenge: 30 generic-403 cases; cap=413; SQL connections=0; ERROR=0
WIRE claim: 72 generic-403 cases; cap=413; SQL connections=0; ERROR=0
WIRE redeem: 58 generic-403 cases; cap=413; SQL connections=0; ERROR=0
WIRE send: 72 generic-403 cases; cap=413; SQL connections=0; ERROR=0
WIRE result: 72 generic-403 cases; cap=413; SQL connections=0; ERROR=0
WIRE report: 86 generic-403 cases; cap=413; SQL connections=0; ERROR=0
```

### 2. Unknown device/enrollment admission is SQL-read-only, before `BEGIN IMMEDIATE`

Dispatch `pairing_api.py:69-72` invokes `require_session` or `require_device` before the operation. `Pairing.require_device` at `pairing.py:181-187` uses only `_device_row`: tombstone SELECT, then the exact `device=? AND enrollment=? AND revoked=0` SELECT at lines 338-344. It does not initialize schema. `Control.connect` opens an existing mode-rw DB and sets connection PRAGMAs; **read-only here describes admission's SQL/effects, not a mode-ro SQLite URI or absence of shared read locks**.

Independent exercises covered unknown identifiers and absent pairing tables on all six routes while another real SQLite connection already held `BEGIN IMMEDIATE`. All refused in **0.0016–0.0024 seconds**, without a second write lock or any write/DDL statement. Before/after DB and sidecar footprints (bytes/hash, mode, inode, size, mtime/ctime, directory membership) were identical. Connection calls and attempted `execute` statements were observed while delegating to real SQLite. This matters because a trace callback alone omits SELECTs that fail during preparation against a missing table.

Two devices were genuinely enrolled with separate keypairs; the second used public challenge/claim/redeem entrypoints. Crossed enrollment/device pairs were then rejected by all three speaker endpoints with no write lock or DB/provider effect. Individually valid identifiers cannot be combined. Exact valid pairs with a foreign signing key reached a real transaction but still returned generic 403, no DML or provider write, unchanged DB footprint. Both the revoked flag alone and tombstone alone denied all three endpoints read-only.

The unchanged 49-case probe independently printed `begin_immediate=False` for all six unknown/uninitialized cases on the candidate. On the base the three speaker routes printed `True`, demonstrating that the new no-lock claim is discriminating rather than merely a green assertion.

### 3. No stale-precheck authority / revocation escape

`Pairing.transaction` obtains `BEGIN IMMEDIATE` and revalidates `_live_contract` (`pairing.py:189-198`). Send and result call `_device` under that lock; report calls `_device_row` and verifies its status-bound proof under the same lock (`354-419`). The extracted helper did not remove a revocation or enrollment constraint. Successful prechecking is not a cached capability.

All three real speaker endpoints were paused **after the original successful precheck**, then a separate thread/connection performed owner revocation, enrollment replacement, signing-key replacement, or live-binding modification. All **12** races refused generically in the subsequent real transaction with no additional provider/report/DB effect. Tests pause execution only; they do not stub signature verification or replace authorization outcomes. Direct DB key/binding/enrollment changes are deliberate fixture fault injection at the trusted local-store boundary, not claimed remote capabilities.

Two additional HTTP send races paused after committing the durable `attempted` row but before final permission check/PUT. Owner revocation or enrollment replacement then produced 403, preserved that inert attempted row, and never called PUT. Finally, an actual HTTP send was blocked inside the fixture writer: owner revoke remained pending until the effect finished; after revoke succeeded, send/result/report all refused read-only. Exactly one effect occurred before revocation, none after it.

The existing full/target suites also exercised real loopback TLS, one-winner redemption, signed report replay/terminal-state rules, uncertain send at-most-once behavior, and actual S3 adapter use against loopback Moto. These are fixture/source outcomes, not real-provider/device qualification.

## Reproduce

Read the unchanged guards first. Create a new mode-0700 root under the active profile scratch, archive the exact candidate into `$RUN/tree` and base into `$RUN/base`, and create private `home`, `tmp`, `cache`, `guard` directories. Set `$PY` to the private interpreter above. Run from the frozen candidate, with a **new** basetemp each time:

```sh
env -i PATH=/usr/bin:/bin LC_CTYPE=C.UTF-8 HOME="$RUN/home" TMPDIR="$RUN/tmp" \
  XDG_CACHE_HOME="$RUN/cache" AWS_ACCESS_KEY_ID=fixture \
  AWS_SECRET_ACCESS_KEY=fixture-secret AWS_EC2_METADATA_DISABLED=true NO_PROXY='*' \
  "$PY" -I -B scripts/test_agent_kit_guarded.py --basetemp "$RUN/tmp/targets" \
  tests/test_pairing_validation.py tests/test_pairing.py \
  tests/test_pairing_regressions.py tests/test_ears84_review_regressions.py
```

Under the identical empty environment, substitute these trailing arguments for the full unchanged EARS-84 probe:

```sh
--basetemp "$RUN/tmp/specsec" --confcutdir docs/verification/ears-86 \
  -p tests.conftest -s docs/verification/ears-86/test_specsec_probes.py
```

Save the appendix below as `$RUN/test_independent_spec_security.py`, then substitute:

```sh
--basetemp "$RUN/tmp/independent" --confcutdir "$RUN" \
  -p tests.conftest -s "$RUN/test_independent_spec_security.py"
```

Full README suite used the exact `heavy timeout ... uv run --extra discovery pytest -q -p no:cacheprovider --basetemp ... tests` recipe in the candidate's verification README, reusing the private discovery venv with `UV_NO_SYNC=1`, `UV_OFFLINE=true`. Its PYTHONPATH was `$RUN/guard:$RUN/tree/src:$RUN/tree`, with the unchanged `docs/verification/ears-84-evidence/full-suite-guard.py` copied to `$RUN/guard/sitecustomize.py`. `GIT_DIR=/home/delorenj/code/earshot-relay/.git` supplied only the historical archive read required by existing tests. No shared venv was synced or candidate source installed.

## Evidence hashes and execution notes

Scratch logs are retained for parent inspection but may be pruned later; the durable acceptance results, discriminating base outcome, independent source, and relevant actual output are preserved here. SHA-256 of final raw scratch evidence:

```text
9ff6a717a6d3ca2217904fee8e75e7d7369dc36609142dae46adbe840142fea9  logs/full.txt
cbec221c5b105b0ad8b1b7d2e303242a79321429db7f4f59ddebdb85dc0f841a  logs/targets.txt
71c920677625c694a6a082131b31621bab47cad118c6d1c3f0177c586706af14  logs/specsec.txt
e625eaa3054046c25874a2fc4ccc0876e81cd7efff1ad68654b926e5a2e63324  logs/independent.txt
ac8d0115665679038ec4c7be57a194bf6114067fbd3f77abc2ebb50f4e92bb82  logs/specsec-base.txt
fc925cff4d93e8f66cdbb8d23530e4d0475e2f7318a5baa2d4f8b46fc8cbbc7a  logs/cache-tree.txt
5dbaa794bbacafc68f4c7faf2e31b6ecf458c0c9d07c289aee5a5b2778325ed6  logs/cache-base.txt
9ecd03e3096ff8f30d779d6a847e7dafb98fed9735b902ce8e854e520344fd5b  logs/provenance.txt
329a6d879380efaf39832180f3bca084d57891b31578d52f633e5e8131da2666  test_independent_spec_security.py
c88d14f532257122a2f52c174819329aa1996a0ab95901fe906804e6de9e1f5e  test_refusal_cache_headers.py
ce58e7f444ac15fa170cc55536a2c804089c57703256b0e32f6753114d2e62b2  tree/src/earshot_relay/pairing_api.py
883eaa95c705c11d8cc53f49a3b5e347d7c2a766e40b8eb648b7b6da9ac8e5a9  tree/src/earshot_relay/pairing.py
01aa374a0d2f744d717a452ca39e7c1fb293831c538a35ad703cd5b278676c20  tree/tests/test_pairing_validation.py
```

Two reviewer-probe iterations were not product acceptance results: the first stopped all 42 cases at the blanket cache-header assertion (the pre-existing discrepancy is separately preserved above); the next had six harness assertion failures because trace callbacks do not report SELECT preparation failures against absent tables. Recording attempted `execute` calls while retaining actual SQLite execution corrected that observer, and the complete 42 cases then passed. Earlier command launches with missing shell variables never ran the product tests; an explicit scratch script with absolute paths corrected the launch. No candidate code/tests/guards were changed to obtain passing results.

Limits: no live MinIO IAM, production ingress/TLS, real hook namespace, Docker compatibility backend, deployment, release, phone UI, acoustic playback or hearing was tested. Revoke proof establishes relay authorization/PUT serialization, not destruction of already-delivered provider credentials. These limits do not waive any EARS-86 fixture criterion.

## Appendix: final independent fixture source

This is the exact independently executed source; imports target the frozen candidate, and the unchanged strict guard must be installed before collection. Local fixture writes are synthetic; all public requests use the real application entrypoint.

```python
"""Independent EARS-86 real-ASGI probes; fixture-only, no authorization mock."""
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from contextlib import closing, contextmanager
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
import time

import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519, x25519
from starlette.testclient import TestClient

from earshot_relay.api import create_app
from earshot_relay.control import Control
from earshot_relay.pairing import Pairing, VERSION, encode, fingerprint, proof_bytes, report_proof
from earshot_relay.pairing import test_proof as device_proof
from earshot_relay.pairing_api import request_schema
from earshot_relay.service import Relay
from tests.conftest import TOKEN
from tests.test_pairing import rig, enrolled

ACTIONS = ('challenge', 'claim', 'redeem', 'send', 'result', 'report')
SPEAKER = ('send', 'result', 'report')
REFUSAL = {'error': {'code': 'pairing_refused', 'message': 'pairing request refused'}}
WRITE = ('BEGIN IMMEDIATE', 'CREATE', 'ALTER', 'DROP', 'INSERT', 'UPDATE', 'DELETE', 'REPLACE', 'VACUUM', 'REINDEX')


def endpoint(action):
    return '/v1/' + ('speaker-test' if action in SPEAKER else 'pairing') + '/' + action


def payload(action):
    if action in SPEAKER:
        result = dict(version='speaker-test.v1', device='speaker', enrollment='A' * 43,
                      request_id='a' * 32, signature='A' * 86)
        if action == 'report':
            result['status'] = 'finished'
        return result
    result = dict(version=VERSION, session='A' * 43)
    if action == 'claim':
        result.update(signing_key='A' * 43, encryption_key='A' * 43, signature='A' * 86)
    elif action == 'redeem':
        result.update(fingerprint='0000-' * 7 + '0000', signature='A' * 86)
    return result


def raw_field(action, field, value):
    return '{' + ','.join(json.dumps(k) + ':' + (value if k == field else json.dumps(v))
                          for k, v in payload(action).items()) + '}'


def refused(response):
    assert response.status_code == 403, response.text
    assert response.json() == REFUSAL


def footprint(control):
    """Detect replacement, byte/metadata changes, and new SQLite sidecars."""
    path = Path(control.path)
    result = {}
    for p in sorted(path.parent.glob(path.name + '*')):
        s = p.stat()
        result[p.name] = (s.st_mode, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns,
                          hashlib.sha256(p.read_bytes()).hexdigest())
    return result


def tracing(monkeypatch, control):
    class Observations(list):
        connections = 0
    statements = Observations()
    original = control.connect
    def connect():
        statements.connections += 1
        db = original()
        class ObservedConnection:
            def execute(self, sql, *args, **kwargs):
                # Trace callbacks omit SQL that fails during prepare (missing tables).
                # Record attempted SQL without replacing its real SQLite execution.
                statements.append(sql)
                return db.execute(sql, *args, **kwargs)
            def __getattr__(self, name):
                return getattr(db, name)
        return ObservedConnection()
    monkeypatch.setattr(control, 'connect', connect)
    return statements


def no_write(statements, expect_select=True):
    assert statements.connections > 0
    if expect_select:
        assert any(s.lstrip().upper().startswith('SELECT') for s in statements)
    assert not [s for s in statements if s.lstrip().upper().startswith(WRITE)]


def signed(action, ref, sign, device='speaker', request_id='a' * 32):
    body = dict(payload(action), device=device, enrollment=ref, request_id=request_id)
    message = report_proof(device, ref, request_id, body['status']) if action == 'report' else device_proof(action, device, ref, request_id)
    body['signature'] = encode(sign.sign(message))
    return body


@pytest.mark.parametrize('action', ACTIONS)
def test_wire_schema_all_fields_without_any_sql(rig, monkeypatch, caplog, action):
    calls = []
    def forbidden():
        calls.append(True)
        raise AssertionError('SQLite reached by schema-invalid public request')
    app = create_app(rig.relay, mcp=False)
    assert app.openapi()['paths'][endpoint(action)]['post']['requestBody']['content']['application/json']['schema'] == request_schema(action)
    monkeypatch.setattr(rig.relay.control, 'connect', forbidden)
    caplog.set_level(20, logger='earshot_relay')
    bad_literals = ['9223372036854775808', '-9223372036854775809', '9' * 4096,
                    '9' * 5000, '1e400', 'NaN', 'Infinity', 'false', 'null', '[]', '{}',
                    '"\\ud800"', '"\\u0000"', '"\\uff11"']
    count = 0
    with TestClient(app, base_url=rig.settings.public_url, raise_server_exceptions=False) as http:
        for field in request_schema(action)['required']:
            for value in bad_literals:
                raw = raw_field(action, field, value)
                assert len(raw.encode()) <= 8192
                refused(http.post(endpoint(action), content=raw, headers={'content-type': 'application/json'}))
                count += 1
        # Duplicate keys and depth failures must normalize at the real parser too.
        for raw in ['{"version":"x","version":"x"}', '[' * 1100 + '0' + ']' * 1100]:
            refused(http.post(endpoint(action), content=raw, headers={'content-type': 'application/json'}))
            count += 1
        huge = http.post(endpoint(action), content=b' ' * 8193, headers={'content-type': 'application/json'})
        assert huge.status_code == 413
    assert not calls and not rig.writer.writes
    assert not [r for r in caplog.records if r.levelno >= 40]
    print(f'WIRE {action}: {count} generic-403 cases; cap=413; SQL connections=0; ERROR=0')


def enroll_second(rig, http):
    ref = rig.pairing.start(TOKEN, 'second', ['phone'])['session']
    sign, enc = ed25519.Ed25519PrivateKey.generate(), x25519.X25519PrivateKey.generate()
    base = http.post(endpoint('challenge'), json=dict(version=VERSION, session=ref))
    assert base.status_code == 200
    transcript = dict(base.json(), signing_key=encode(sign.public_key().public_bytes_raw()),
                      encryption_key=encode(enc.public_key().public_bytes_raw()))
    body = dict(version=VERSION, session=ref, signing_key=transcript['signing_key'],
                encryption_key=transcript['encryption_key'], signature=encode(sign.sign(proof_bytes('claim', transcript))))
    assert http.post(endpoint('claim'), json=body).status_code == 200
    handoff = rig.private / 'second-reader.json'
    handoff.write_text(json.dumps(dict(rig.value, device='second')))
    handoff.chmod(0o600)
    rig.pairing.approve(TOKEN, ref, fingerprint(transcript), handoff)
    body = dict(version=VERSION, session=ref, fingerprint=fingerprint(transcript),
                signature=encode(sign.sign(proof_bytes('redeem', transcript))))
    assert http.post(endpoint('redeem'), json=body).status_code == 200
    return ref, sign


@pytest.mark.parametrize('action', SPEAKER)
def test_two_real_enrollments_cannot_cross_pair_or_keys(rig, monkeypatch, action):
    ref1, sign1, *_ = enrolled(rig)
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as http:
        ref2, sign2 = enroll_second(rig, http)
        # Existing, active identifiers individually; only the exact pair is authority.
        for device, ref, sign in [('speaker', ref2, sign2), ('second', ref1, sign1)]:
            with monkeypatch.context() as m:
                statements = tracing(m, rig.relay.control)
                before = footprint(rig.control)
                refused(http.post(endpoint(action), json=signed(action, ref, sign, device)))
                assert footprint(rig.control) == before
                no_write(statements)
        # Exact known pair but foreign private key must fail inside its transaction.
        statements = tracing(monkeypatch, rig.relay.control)
        before = footprint(rig.control)
        refused(http.post(endpoint(action), json=signed(action, ref1, sign2)))
        assert 'BEGIN IMMEDIATE' in statements
        assert not [s for s in statements if s.lstrip().upper().startswith(WRITE[1:])]
        assert footprint(rig.control) == before
    assert not rig.writer.writes
    print(f'CROSS-PAIR {action}: two active enrollments rejected read-only; foreign key rejected under lock; DB footprint unchanged')


@pytest.mark.parametrize('action', ACTIONS)
@pytest.mark.parametrize('uninitialized', [False, True])
def test_readonly_refusal_preserves_bytes_and_never_waits_for_writer(rig, monkeypatch, action, uninitialized):
    relay = rig.relay
    if uninitialized:
        settings = replace(rig.settings, control_db=str(rig.private / 'uninitialized.db'))
        Control.initialize(settings.control_db, settings, rig.control.contract, TOKEN)
        relay = Relay(settings, rig.store, rig.writer)
    statements = tracing(monkeypatch, relay.control)
    with TestClient(create_app(relay, mcp=False), base_url=rig.settings.public_url) as http:
        with closing(relay.control.connect()) as lock:
            lock.execute('BEGIN IMMEDIATE')
            statements.clear()
            before = footprint(relay.control)
            started = time.monotonic()
            refused(http.post(endpoint(action), json=payload(action)))
            elapsed = time.monotonic() - started
            assert elapsed < 1.0, 'read-only admission waited on a reserved writer lock'
            no_write(statements)
            assert footprint(relay.control) == before
            lock.rollback()
    assert not rig.writer.writes
    print(f'READONLY {action}/uninitialized={uninitialized}: 403 in {elapsed:.4f}s with BEGIN IMMEDIATE held; no write SQL; bytes/stat/sidecars unchanged')


@pytest.mark.parametrize('action', SPEAKER)
@pytest.mark.parametrize('mode', ['revoked-flag-only', 'tombstone-only'])
def test_both_revocation_representations_deny_readonly(rig, monkeypatch, action, mode):
    ref, sign, *_ = enrolled(rig)
    with closing(rig.control.connect()) as db:
        if mode == 'revoked-flag-only':
            db.execute('UPDATE pairing_devices SET revoked=1 WHERE device=?', ('speaker',))
        else:
            db.execute('INSERT INTO pairing_revoked VALUES(?)', ('speaker',))
    before = footprint(rig.control)
    statements = tracing(monkeypatch, rig.relay.control)
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as http:
        refused(http.post(endpoint(action), json=signed(action, ref, sign)))
    no_write(statements)
    assert footprint(rig.control) == before and not rig.writer.writes
    print(f'REVOKED {action}/{mode}: 403 before write lock; DB footprint unchanged')


@pytest.mark.parametrize('action', SPEAKER)
@pytest.mark.parametrize('race', ['owner-revoke', 'enrollment-replaced', 'key-replaced', 'binding-changed'])
def test_real_concurrent_change_after_precheck_not_authority(rig, monkeypatch, action, race):
    ref, sign, _, transcript = enrolled(rig)
    if action != 'send':
        body = signed('send', ref, sign)
        rig.pairing.test(rig.relay, 'speaker', ref, body['request_id'], body['signature'])
    writes_before = len(rig.writer.writes)
    admitted, proceed = threading.Event(), threading.Event()
    original = Pairing.require_device
    def pause(self, device, enrollment):
        original(self, device, enrollment)
        admitted.set()
        assert proceed.wait(5)
    monkeypatch.setattr(Pairing, 'require_device', pause)
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as http:
        with ThreadPoolExecutor(max_workers=1) as pool:
            request = pool.submit(http.post, endpoint(action), json=signed(action, ref, sign))
            try:
                assert admitted.wait(3)
                if race == 'owner-revoke':
                    rig.pairing.revoke(TOKEN, 'speaker')
                else:
                    with closing(rig.control.connect()) as db:
                        if race == 'enrollment-replaced':
                            db.execute('UPDATE pairing_devices SET enrollment=? WHERE device=?', ('B' * 43, 'speaker'))
                        elif race == 'key-replaced':
                            key = encode(ed25519.Ed25519PrivateKey.generate().public_key().public_bytes_raw())
                            db.execute('UPDATE pairing_devices SET transcript=? WHERE device=?',
                                       (json.dumps(dict(transcript, signing_key=key)), 'speaker'))
                        else:
                            db.execute('DROP TRIGGER binding_no_update')
                            db.execute("UPDATE binding SET contract=contract || ' '")
                before = footprint(rig.control)
            finally:
                proceed.set()
            refused(request.result(5))
    assert footprint(rig.control) == before
    assert len(rig.writer.writes) == writes_before
    print(f'TOCTOU {action}/{race}: concurrent change after successful real precheck; 403; no new DB/provider effect')


@pytest.mark.parametrize('race', ['owner-revoke', 'enrollment-replaced'])
def test_send_rechecks_between_durable_attempt_and_put(rig, monkeypatch, race):
    ref, sign, *_ = enrolled(rig)
    committed, proceed = threading.Event(), threading.Event()
    original = Pairing.transaction
    local = threading.local()
    @contextmanager
    def pause(self):
        with original(self) as db:
            yield db
        if threading.current_thread().name.startswith('AnyIO worker thread'):
            local.commits = getattr(local, 'commits', 0) + 1
            if local.commits == 1:
                committed.set()
                assert proceed.wait(5)
    monkeypatch.setattr(Pairing, 'transaction', pause)
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as http:
        with ThreadPoolExecutor(max_workers=1) as pool:
            request = pool.submit(http.post, endpoint('send'), json=signed('send', ref, sign))
            try:
                assert committed.wait(3)
                with closing(rig.control.connect()) as db:
                    assert db.execute('SELECT state FROM pairing_tests').fetchone()[0] == 'attempted'
                if race == 'owner-revoke':
                    rig.pairing.revoke(TOKEN, 'speaker')
                else:
                    with closing(rig.control.connect()) as db:
                        db.execute('UPDATE pairing_devices SET enrollment=? WHERE device=?', ('B' * 43, 'speaker'))
                before = footprint(rig.control)
            finally:
                proceed.set()
            refused(request.result(5))
    assert footprint(rig.control) == before and not rig.writer.writes
    print(f'FINAL-PUT {race}: durable attempted row retained; final transaction=403; provider PUT count=0')


def test_real_http_put_holds_revoke_until_effect_finishes(rig, monkeypatch):
    ref, sign, *_ = enrolled(rig)
    entered, release, revoking = threading.Event(), threading.Event(), threading.Event()
    original = rig.writer.put
    def blocked(*args):
        entered.set()
        assert release.wait(5)
        return original(*args)
    monkeypatch.setattr(rig.writer, 'put', blocked)
    def revoke():
        revoking.set()
        rig.pairing.revoke(TOKEN, 'speaker')
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as http:
        with ThreadPoolExecutor(max_workers=2) as pool:
            send = pool.submit(http.post, endpoint('send'), json=signed('send', ref, sign))
            try:
                assert entered.wait(3)
                revoke_future = pool.submit(revoke)
                assert revoking.wait(2)
                with pytest.raises(TimeoutError):
                    revoke_future.result(.15)
            finally:
                release.set()
            assert send.result(5).status_code == 200
            revoke_future.result(5)
        assert len(rig.writer.writes) == 1
        statements = tracing(monkeypatch, rig.relay.control)
        before = footprint(rig.control)
        for action in SPEAKER:
            refused(http.post(endpoint(action), json=signed(action, ref, sign)))
        no_write(statements)
        assert footprint(rig.control) == before
    assert len(rig.writer.writes) == 1
    print('INFLIGHT: HTTP send PUT held revoke pending; one effect before revoke; all three post-revoke requests read-only 403')
```
