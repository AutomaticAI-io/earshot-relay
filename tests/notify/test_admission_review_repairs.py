import json
import multiprocessing as mp
import os
import threading
import time

import pytest

import earshot_notify.admission as admission
from earshot_notify.admission import AdmissionError, AdmissionStore
from earshot_notify.event import parse_event
from earshot_notify.store import RevisionStore
from test_admission_store import Allow, approve, body, ident, setup


def test_inflight_cancel_is_unknown_with_paused_claimant_and_restart(tmp_path):
    revisions, store = setup(tmp_path, policy=Allow()); approve(revisions)
    store.admit(body(1), kind='raw', provenance='fixture')
    store.clock = lambda: 106
    store.close(ident(1))
    claimed = threading.Event(); resume = threading.Event(); outputs = []
    def claimant():
        store.claim(ident(1)); claimed.set()
        assert resume.wait(10)
        outputs.append('fixture-effect')
        outputs.append(store.finish(ident(1), 'completed')['dispatch_outcome'])
    thread = threading.Thread(target=claimant); thread.start(); assert claimed.wait(10)
    assert store.finish(ident(1), 'cancelled')['dispatch_outcome'] == 'unknown'
    resume.set(); thread.join(10); assert not thread.is_alive()
    assert outputs == ['fixture-effect', 'unknown']
    reopened = AdmissionStore(revisions, tmp_path / 'witness', clock=lambda: 106)
    assert reopened.finish(ident(1), 'cancelled')['dispatch_outcome'] == 'unknown'
    assert reopened.finish(ident(1), 'completed')['dispatch_outcome'] == 'unknown'
    with pytest.raises(AdmissionError, match='not_ready'):
        reopened.claim(ident(1))
    with revisions._connection() as db:
        assert db.execute('SELECT count(*) FROM admission_outbox').fetchone()[0] == 0


def test_ready_cancel_is_conclusive_and_idempotent(tmp_path):
    revisions, store = setup(tmp_path, policy=Allow()); approve(revisions)
    store.admit(body(1), kind='raw', provenance='fixture'); store.clock = lambda:106
    store.close(ident(1))
    assert store.finish(ident(1), 'cancelled')['dispatch_outcome'] == 'cancelled'
    assert store.finish(ident(1), 'completed')['dispatch_outcome'] == 'cancelled'


def delayed_admit(path, witness, stage, entered, release, queue):
    revisions = RevisionStore(path, 'test', timeout=20)
    store = AdmissionStore(revisions, witness, clock=time.time)
    def point(current):
        if current == stage:
            entered.set(); release.wait(15)
    admission._point = point
    try:
        queue.put(store.admit(body(1), kind='raw', provenance='fixture'))
    except Exception as exc:
        queue.put({'error': str(exc)})


@pytest.mark.parametrize('stage', ['before_witness', 'before_commit', 'after_commit'])
def test_deadline_is_committed_with_first_admission_and_never_extended(tmp_path, stage):
    # CONTRACTS 1/5: the first durable admission stores the absolute deadline,
    # five seconds from first arrival. A stalled writer must not move it later.
    revisions, original = setup(tmp_path)
    ctx = mp.get_context('spawn'); entered = ctx.Event(); release = ctx.Event(); queue = ctx.Queue()
    started = time.time()
    process = ctx.Process(target=delayed_admit, args=(revisions.path, str(tmp_path / 'witness'), stage, entered, release, queue))
    process.start(); assert entered.wait(10)
    sampled_by = time.time()
    time.sleep(5.2)
    release.set(); process.join(20)
    assert process.exitcode == 0
    result = queue.get(timeout=3)
    assert result['status'] == 'admitted'
    assert started + 5 <= result['deadline'] <= sampled_by + 5
    with revisions._connection() as db:
        assert db.execute('SELECT deadline FROM admission_occurrences').fetchone()[0] == result['deadline']
    reopened = AdmissionStore(revisions, tmp_path / 'witness', clock=time.time)
    detection = reopened.admit(body(2, origin=1), kind='detection', provenance='fixture')
    assert detection['deadline'] == result['deadline']
    assert reopened.arm(ident(1)) == result['deadline']
    assert reopened.close(ident(1))['outcome'] == 'source_disabled'


def crash_after_first_commit(path, witness):
    revisions = RevisionStore(path, 'test', timeout=15)
    store = AdmissionStore(revisions, witness, clock=lambda: 100)
    admission._point = lambda stage: os._exit(43) if stage == 'after_commit' else None
    store.admit(body(1), kind='raw', provenance='fixture')


def test_crash_after_first_commit_keeps_original_deadline_and_closes(tmp_path):
    revisions, _ = setup(tmp_path)
    ctx = mp.get_context('spawn')
    process = ctx.Process(target=crash_after_first_commit, args=(revisions.path, str(tmp_path / 'witness')))
    process.start(); process.join(15); assert process.exitcode == 43
    approve(revisions)
    # Reopen long after the window: the occurrence is due at 105, not 5 s
    # after recovery, and no explicit arm is needed.
    reopened = AdmissionStore(revisions, tmp_path / 'witness', clock=lambda: 10000)
    retry = reopened.admit(body(1), kind='raw', provenance='fixture')
    assert retry['status'] == 'retry' and retry['deadline'] == 105 and retry['revision'] == 1
    assert reopened.close(ident(1))['revision'] == 1


def legacy_unarmed(store):
    # Simulate an occurrence written by the earlier release (deadline 0).
    store._admit_initial(body(1), kind='raw', provenance='fixture', version='earshot.event.v1')
    with store._transaction() as db:
        db.execute('UPDATE admission_occurrences SET deadline=0')


def test_legacy_unarmed_occurrence_is_recovered_by_arm(tmp_path):
    revisions, store = setup(tmp_path)
    legacy_unarmed(store)
    reopened = AdmissionStore(revisions, tmp_path / 'witness', clock=lambda: 200)
    with pytest.raises(AdmissionError, match='unarmed'):
        reopened.close(ident(1))
    assert reopened.arm(ident(1)) == 205
    reopened.clock = lambda: 300
    assert reopened.arm(ident(1)) == 205
    assert reopened.admit(body(1), kind='raw', provenance='fixture')['deadline'] == 205


def crash_during_arm(path, witness, stage):
    revisions = RevisionStore(path, 'test', timeout=15)
    store = AdmissionStore(revisions, witness, clock=lambda: 200)
    admission._point = lambda current: os._exit(42) if current == stage else None
    store.arm(ident(1))


@pytest.mark.parametrize('stage,mismatch', [('before_witness', False), ('before_commit', True), ('after_commit', False)])
def test_legacy_arm_crash_boundaries_never_leave_early_deadline(tmp_path, stage, mismatch):
    revisions, store = setup(tmp_path)
    legacy_unarmed(store)
    ctx = mp.get_context('spawn')
    process = ctx.Process(target=crash_during_arm, args=(revisions.path, str(tmp_path / 'witness'), stage))
    process.start(); process.join(15); assert process.exitcode == 42
    if mismatch:
        with pytest.raises(AdmissionError, match='continuity_unavailable'):
            AdmissionStore(revisions, tmp_path / 'witness')
    else:
        reopened = AdmissionStore(revisions, tmp_path / 'witness', clock=lambda: 201)
        with revisions._connection() as db:
            deadline = db.execute('SELECT deadline FROM admission_occurrences').fetchone()[0]
        if deadline == 0:
            with pytest.raises(AdmissionError, match='unarmed'):
                reopened.close(ident(1))
            assert reopened.arm(ident(1)) == 206
        else:
            assert deadline == 205
            with pytest.raises(AdmissionError, match='not_due'):
                reopened.close(ident(1))


def test_physically_damaged_store_is_store_corrupt_not_temporary(tmp_path):
    revisions, store = setup(tmp_path)
    store.admit(body(1), kind='raw', provenance='fixture')
    for suffix in ('-wal', '-shm'):
        if os.path.exists(revisions.path + suffix):
            os.remove(revisions.path + suffix)
    with open(revisions.path, 'r+b') as handle:
        handle.write(b'\0' * 100)
    with pytest.raises(AdmissionError, match='store_corrupt'):
        store.admit(body(2), kind='raw', provenance='fixture')
    with pytest.raises(AdmissionError, match='store_corrupt'):
        store.close(ident(1))


def test_deep_parser_valid_extension_admitted_and_replayed(tmp_path):
    revisions, store = setup(tmp_path)
    raw = body(1)[:-1] + b',"extension":' + b'[' * 700 + b'1.0' + b']' * 700 + b'}'
    alternate = body(1)[:-1] + b',"extension":' + b'[' * 700 + b'1e0' + b']' * 700 + b'}'
    assert parse_event(raw).id == ident(1)
    assert store.admit(raw, kind='raw', provenance='fixture')['status'] == 'admitted'
    assert store.admit(alternate, kind='raw', provenance='fixture')['status'] == 'retry'
    with pytest.raises(AdmissionError, match='invalid'):
        store.admit(raw[:-2], kind='raw', provenance='fixture')
    with pytest.raises(AdmissionError, match='too_large'):
        store.admit(raw + b' ' * 65536, kind='raw', provenance='fixture')


def test_unexpected_commitment_failure_is_content_free(tmp_path, monkeypatch):
    _, store = setup(tmp_path)
    def broken(*args, **kwargs):
        raise RuntimeError('private payload')
    monkeypatch.setattr(admission, 'commitment', broken)
    with pytest.raises(AdmissionError) as exc:
        store.admit(body(1), kind='raw', provenance='fixture')
    assert str(exc.value) == 'temporarily_unavailable'


def test_damaged_admission_table_page_is_store_corrupt(tmp_path):
    revisions, store = setup(tmp_path)
    store.admit(body(1), kind='raw', provenance='fixture')
    with revisions._connection() as db:
        db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        size = db.execute('PRAGMA page_size').fetchone()[0]
        root = db.execute("SELECT rootpage FROM sqlite_master WHERE name='admission_inputs'").fetchone()[0]
    assert root > 1
    with open(revisions.path, 'r+b') as handle:
        handle.seek((root - 1) * size)
        handle.write(b'\xff' * 16)
    with pytest.raises(AdmissionError, match='store_corrupt'):
        store.admit(body(2), kind='raw', provenance='fixture')


def test_reopening_a_damaged_store_is_store_corrupt(tmp_path):
    revisions, store = setup(tmp_path)
    store.admit(body(1), kind='raw', provenance='fixture')
    for suffix in ('-wal', '-shm'):
        if os.path.exists(revisions.path + suffix):
            os.remove(revisions.path + suffix)
    with open(revisions.path, 'r+b') as handle:
        handle.write(b'\0' * 100)
    with pytest.raises(AdmissionError, match='store_corrupt'):
        AdmissionStore(revisions, tmp_path / 'witness')
