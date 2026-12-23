import json
import multiprocessing as mp
import os
import sqlite3

import pytest

import earshot_notify.admission as admission
from earshot_notify.admission import AdmissionError, AdmissionStore
from earshot_notify.store import RevisionStore
from test_admission_store import Allow, approve, body, ident, setup


def padded(n, length, origin=None):
    value = json.loads(body(n, origin=origin))
    value['data']['padding'] = ''
    empty = json.dumps(value, separators=(',', ':')).encode()
    assert length >= len(empty)
    value['data']['padding'] = 'x' * (length - len(empty))
    result = json.dumps(value, separators=(',', ':')).encode()
    assert len(result) == length
    return result


def test_permanent_classification_is_content_free_and_never_mutates_on_invalid(tmp_path):
    revisions, store = setup(tmp_path)
    for payload, version, expected in [(b'{"secret": "body"}', 'earshot.event.v1', 'invalid'),
                                       (body(1), 'earshot.event.v2', 'unsupported'),
                                       (b'x' * 65537, 'earshot.event.v1', 'too_large')]:
        with pytest.raises(AdmissionError) as exc:
            store.admit(payload, kind='raw', provenance='x', version=version)
        assert str(exc.value) == expected
    with revisions._connection() as db:
        assert db.execute('SELECT count(*) FROM admission_events').fetchone()[0] == 0


def test_boundaries_and_tombstone_capacity(tmp_path, monkeypatch):
    revisions, store = setup(tmp_path)
    monkeypatch.setattr(admission, 'TOMBSTONES', 1)
    assert store.admit(body(1), kind='raw', provenance='x')['status'] == 'admitted'
    assert store.admit(body(1), kind='raw', provenance='x')['status'] == 'retry'
    with pytest.raises(AdmissionError, match='capacity_repair_required'):
        store.admit(body(2), kind='raw', provenance='x')
    with revisions._connection() as db:
        assert db.execute('SELECT count(*) FROM admission_occurrences').fetchone()[0] == 1


def test_actual_event_and_occurrence_limits(tmp_path):
    revisions, store = setup(tmp_path)
    root = padded(1, 65536)
    assert store.admit(root, kind='raw', provenance='x')['status'] == 'admitted'
    with pytest.raises(AdmissionError, match='too_large'):
        store.admit(root + b' ', kind='raw', provenance='x')
    for n in range(2, 65):
        store.admit(padded(n, 65536, origin=1), kind='detection', provenance='x')
    with revisions._connection() as db:
        assert db.execute('SELECT count(*),sum(length(body)) FROM admission_inputs').fetchone() == (64, 4 * 1024 * 1024)
    with pytest.raises(AdmissionError, match='backpressure'):
        store.admit(body(65, origin=1), kind='detection', provenance='x')
    with revisions._connection() as db:
        assert db.execute('SELECT count(*) FROM admission_events').fetchone()[0] == 64
        assert db.execute('SELECT count(*) FROM admission_inputs').fetchone()[0] == 64


def test_real_installation_occurrence_capacity_from_bulk_fixture(tmp_path):
    revisions, store = setup(tmp_path)
    with revisions._connection() as db:
        db.execute('BEGIN IMMEDIATE')
        from earshot_notify.admission_commitment import commitment
        for n in range(1, 10000):
            raw = body(n)
            algorithm, digest = commitment(raw)
            db.execute("INSERT INTO admission_occurrences VALUES (?,1,105,'pending',NULL,0)", (ident(n),))
            db.execute("INSERT INTO admission_events VALUES (?,?,?,?, 'raw','admitted')", (ident(n), algorithm, digest, ident(n)))
            db.execute('INSERT INTO admission_inputs VALUES (?,?,?,?)', (ident(n), ident(n), raw, 'fixture'))
        db.commit()
    store = AdmissionStore.repair(revisions, tmp_path / 'witness', verify_repair=lambda *_: True, evidence='fixture-only', clock=lambda:100)
    assert store.admit(body(10000), kind='raw', provenance='fixture')['status'] == 'admitted'
    with pytest.raises(AdmissionError, match='backpressure'):
        store.admit(body(10001), kind='raw', provenance='x')
    with revisions._connection() as db:
        assert db.execute('SELECT count(*) FROM admission_occurrences').fetchone()[0] == 10000
        assert db.execute('SELECT count(*) FROM admission_events').fetchone()[0] == 10000


def test_real_installation_byte_capacity_from_bulk_fixture(tmp_path):
    revisions, store = setup(tmp_path)
    with revisions._connection() as db:
        db.execute('BEGIN IMMEDIATE')
        # Synthetic bulk setup exercises the production byte counter without
        # invoking the expensive witness update thousands of times.
        from earshot_notify.admission_commitment import commitment
        for group in range(64):
            occurrence = ident(group + 1)
            db.execute("INSERT INTO admission_occurrences VALUES (?,1,105,'pending',NULL,0)", (occurrence,))
            for offset in range(63 if group == 63 else 64):
                event_num = 1000 + group * 64 + offset
                event_id = ident(event_num)
                raw = padded(event_num, 65536, origin=group + 1)
                algorithm, digest = commitment(raw, detection=True)
                db.execute("INSERT INTO admission_events VALUES (?,?,?,?, 'detection','admitted')", (event_id, algorithm, digest, occurrence))
                db.execute('INSERT INTO admission_inputs VALUES (?,?,?,?)', (event_id, occurrence, raw, 'fixture'))
        db.commit()
    store = AdmissionStore.repair(revisions, tmp_path / 'witness', verify_repair=lambda *_: True, evidence='fixture-only', clock=lambda:100)
    assert store.admit(padded(10000, 65536, origin=64), kind='detection', provenance='fixture')['status'] == 'admitted'
    with pytest.raises(AdmissionError, match='backpressure'):
        store.admit(body(10001), kind='raw', provenance='fixture')
    with revisions._connection() as db:
        assert db.execute('SELECT sum(length(body)) FROM admission_inputs').fetchone()[0] == 256 * 1024 * 1024
        assert db.execute('SELECT count(*) FROM admission_occurrences').fetchone()[0] == 64


def test_distinct_limits_and_outbox_backpressure(tmp_path, monkeypatch):
    revisions, store = setup(tmp_path, policy=Allow()); approve(revisions)
    first = body(1)
    monkeypatch.setattr(admission, 'PENDING_BYTES', len(first))
    store.admit(first, kind='raw', provenance='x')
    with pytest.raises(AdmissionError, match='backpressure'):
        store.admit(body(2), kind='raw', provenance='x')
    monkeypatch.setattr(admission, 'OUTBOX_ITEMS', 0)
    store.clock = lambda: 106
    with pytest.raises(AdmissionError, match='backpressure'):
        store.close(ident(1))
    with revisions._connection() as db:
        assert db.execute('SELECT state FROM admission_occurrences').fetchone()[0] == 'pending'
        assert db.execute('SELECT count(*) FROM admission_inputs').fetchone()[0] == 1
        assert db.execute('SELECT count(*) FROM admission_outbox').fetchone()[0] == 0
    monkeypatch.setattr(admission, 'OUTBOX_ITEMS', 10000)
    assert store.close(ident(1))['outcome'] == 'matched'
    assert store.finish(ident(1), 'cancelled')['dispatch_outcome'] == 'cancelled'


def crash_worker(dbpath, witness, stage, command):
    import earshot_notify.admission as module
    revisions = RevisionStore(dbpath, 'test', timeout=10)
    store = AdmissionStore(revisions, witness, policy=Allow(), sound_available=lambda *_: True, clock=lambda: 106)
    module._point = lambda current: os._exit(44) if current == stage else None
    if command == 'close':
        store.close(ident(1))
    else:
        store.admit(body(1), kind='raw', provenance='x')


@pytest.mark.parametrize('stage,exists,witness_mismatch', [('before_witness', False, False), ('before_commit', False, True), ('after_commit', True, False)])
def test_process_death_admission_boundaries(tmp_path, stage, exists, witness_mismatch):
    revisions, store = setup(tmp_path)
    ctx = mp.get_context('spawn')
    process = ctx.Process(target=crash_worker, args=(revisions.path, str(tmp_path / 'witness'), stage, 'admit'))
    process.start(); process.join(15)
    assert process.exitcode == 44
    with revisions._connection() as db:
        assert bool(db.execute('SELECT count(*) FROM admission_events').fetchone()[0]) is exists
    if witness_mismatch:
        with pytest.raises(AdmissionError, match='continuity_unavailable'):
            AdmissionStore(revisions, tmp_path / 'witness')
    else:
        reopened = AdmissionStore(revisions, tmp_path / 'witness', clock=lambda: 106)
        assert reopened.admit(body(1), kind='raw', provenance='x')['status'] == ('retry' if exists else 'admitted')


@pytest.mark.parametrize('stage,closed,mismatch', [('before_witness', False, False), ('before_commit', False, True), ('after_commit', True, False)])
def test_process_death_atomic_decision_outbox(tmp_path, stage, closed, mismatch):
    revisions, store = setup(tmp_path, policy=Allow()); approve(revisions)
    store.admit(body(1), kind='raw', provenance='x')
    ctx = mp.get_context('spawn')
    process = ctx.Process(target=crash_worker, args=(revisions.path, str(tmp_path / 'witness'), stage, 'close'))
    process.start(); process.join(15)
    assert process.exitcode == 44
    with revisions._connection() as db:
        state = db.execute('SELECT state,decision FROM admission_occurrences').fetchone()
        inputs = db.execute('SELECT count(*) FROM admission_inputs').fetchone()[0]
        outbox = db.execute('SELECT count(*) FROM admission_outbox').fetchone()[0]
    assert (state[0], bool(state[1]), inputs, outbox) == (('closed', True, 0, 1) if closed else ('pending', False, 1, 0))
    if mismatch:
        with pytest.raises(AdmissionError, match='continuity_unavailable'):
            AdmissionStore(revisions, tmp_path / 'witness')
    else:
        reopened = AdmissionStore(revisions, tmp_path / 'witness', policy=Allow(), sound_available=lambda *_: True, clock=lambda: 106)
        assert reopened.close(ident(1))['outcome'] == 'matched'
