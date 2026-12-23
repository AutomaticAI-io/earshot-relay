import json
import multiprocessing as mp
import os
import sqlite3
from pathlib import Path

import pytest

from earshot_notify.admission import AdmissionError, AdmissionStore
from earshot_notify.store import RevisionStore


def ident(n):
    return f'00000000-0000-4000-8000-{n:012x}'


def body(n, *, origin=None, title='private-title', extra=None):
    data = {'title': title}
    if origin is not None:
        data['source_event_id'] = ident(origin).upper()
    if extra is not None:
        data['extra'] = extra
    event = {'id': ident(n), 'source': 'urn:test', 'type': 'example.done',
             'time': '2000-01-01T00:00:00Z', 'subject': 'test',
             'correlationid': ident(100000), 'data': data}
    if origin is not None:
        event['causationid'] = ident(origin)
    return json.dumps(event, separators=(',', ':')).encode()


class Allow:
    def source_enabled(self, installation, event): return True
    def allow(self, installation, decision): return True


def setup(tmp_path, *, policy=None, installation='test'):
    revisions = RevisionStore.create(tmp_path / 'store.sqlite', installation, 'bootstrap', 'operator', 'initial',
                                     verify_consent=lambda *_: True, sound_available=lambda *_: True,
                                     device_available=lambda *_: True, timeout=10)
    store = AdmissionStore.initialize(revisions, tmp_path / 'witness', policy=policy,
                                      sound_available=lambda *_: True, clock=lambda: 100.0)
    return revisions, store


def approve(revisions):
    rule = {'id': 'r', 'match': {'type': 'example.done'}, 'action': {'sound_id': 'ding', 'speech': 'title', 'urgency': 'normal'}}
    changes = json.dumps([{'id': 'c', 'operation': 'put_rule', 'target': 'r', 'value': rule}], separators=(',', ':'))
    intent = json.dumps({'operation':'propose', 'base_revision':1, 'changes_json':changes, 'author':'a', 'reason':'r'})
    revisions.reserve('proposal', intent)
    assert revisions.propose('proposal', 1, changes, 'a', 'r') == 2
    intent = json.dumps({'operation':'approve', 'base_revision':1, 'proposal_revision':2,
                         'approved_change_ids':['c'], 'author':'a', 'reason':'r'})
    revisions.reserve('approval', intent)
    assert revisions.approve('approval', 1, 2, ['c'], 'a', 'r') == 3


def code(exc):
    return exc.value.code


def test_policy_rate_refusal_no_outbox_and_missing_speech(tmp_path):
    class RefuseRate(Allow):
        def allow(self, installation, decision): return False
    revisions, store = setup(tmp_path, policy=RefuseRate()); approve(revisions)
    store.admit(body(1), kind='raw', provenance='x')
    store.clock = lambda: 106
    assert store.close(ident(1))['outcome'] == 'policy_refused'
    with revisions._connection() as db:
        assert db.execute('SELECT count(*) FROM admission_outbox').fetchone()[0] == 0
    store.policy = Allow()
    missing = json.loads(body(2)); del missing['data']['title']
    store.admit(json.dumps(missing).encode(), kind='raw', provenance='x')
    store.clock = lambda: 112
    assert store.close(ident(2))['outcome'] == 'speech_missing'
    with revisions._connection() as db:
        assert db.execute('SELECT count(*) FROM admission_outbox').fetchone()[0] == 0


def test_pin_restart_retry_conflict_and_backdated_event(tmp_path):
    revisions, store = setup(tmp_path, policy=Allow())
    first = store.admit(body(1), kind='raw', provenance='fixture')
    assert first['revision'] == 1 and first['deadline'] == 105
    approve(revisions)
    store = AdmissionStore(revisions, tmp_path / 'witness', policy=Allow(), sound_available=lambda *_: True, clock=lambda: 106)
    assert store.admit(body(1), kind='raw', provenance='fixture')['revision'] == 1
    with pytest.raises(AdmissionError) as e:
        store.admit(body(1, title='changed'), kind='raw', provenance='fixture')
    assert code(e) == 'conflict' and 'changed' not in str(e.value)
    assert store.close(ident(1))['outcome'] == 'unmatched'
    assert store.admit(body(2), kind='raw', provenance='fixture')['revision'] == 3
    store.clock = lambda: 112
    assert store.close(ident(2))['outcome'] == 'matched'


def test_arrival_orders_ranking_late_and_unknown_terminal(tmp_path):
    revisions, store = setup(tmp_path, policy=Allow()); approve(revisions)
    store.admit(body(30, origin=1, title='larger'), kind='detection', provenance='bus')
    raw = json.loads(body(1, title='raw')); raw['type'] = 'example.other'
    store.admit(json.dumps(raw).encode(), kind='raw', provenance='bus')
    # An event after the deadline remains eligible until closure serializes.
    store.clock = lambda: 106
    store.admit(body(20, origin=1, title='winner'), kind='detection', provenance='bus')
    decision = store.close(ident(1))
    assert decision['outcome'] == 'matched' and decision['selected_event_id'] == ident(20)
    assert 'speech_text' not in decision and 'private-title' not in json.dumps(decision)
    payload = store.claim(ident(1)); assert payload['speech_text'] == 'winner'
    store = AdmissionStore(revisions, tmp_path / 'witness', policy=Allow(), sound_available=lambda *_: True, clock=lambda: 106)
    with pytest.raises(AdmissionError) as e: store.claim(ident(1))
    assert code(e) == 'not_ready'
    assert store.finish(ident(1), 'unknown')['dispatch_outcome'] == 'unknown'
    assert store.admit(body(10, origin=1), kind='detection', provenance='bus')['status'] == 'late'
    assert store.close(ident(1))['dispatch_outcome'] == 'unknown'
    with revisions._connection() as db:
        assert db.execute('SELECT count(*) FROM admission_inputs').fetchone()[0] == 0
        assert db.execute('SELECT count(*) FROM admission_outbox').fetchone()[0] == 0


def test_missing_origin_quarantine_and_default_policy(tmp_path):
    revisions, store = setup(tmp_path); approve(revisions)
    invalid = json.loads(body(2, origin=1)); invalid['causationid'] = ident(3)
    assert store.admit(json.dumps(invalid).encode(), kind='detection', provenance='bus')['status'] == 'quarantined'
    store.admit(body(4, origin=1), kind='detection', provenance='bus')
    store.clock = lambda: 106
    assert store.close(ident(1))['outcome'] == 'missing_origin'
    assert store.admit(body(1), kind='raw', provenance='bus')['status'] == 'late'
    store.admit(body(5), kind='raw', provenance='bus')
    store.clock = lambda: 112
    assert store.close(ident(5))['outcome'] == 'source_disabled'
    with revisions._connection() as db:
        assert db.execute('SELECT count(*) FROM admission_outbox').fetchone()[0] == 0


def test_rollback_corruption_and_explicit_verified_repair(tmp_path):
    revisions, store = setup(tmp_path)
    backup = tmp_path / 'backup.sqlite'
    with revisions._connection() as source, sqlite3.connect(backup) as dest:
        source.backup(dest)
    store.admit(body(1), kind='raw', provenance='x')
    with revisions._connection() as dest, sqlite3.connect(backup) as source:
        source.backup(dest)
    with pytest.raises(AdmissionError) as e: store.admit(body(2), kind='raw', provenance='x')
    assert code(e) == 'continuity_unavailable'
    with pytest.raises(AdmissionError):
        AdmissionStore.repair(revisions, tmp_path / 'witness', verify_repair=lambda *_: False, evidence=None)
    bindings = []
    repaired = AdmissionStore.repair(revisions, tmp_path / 'witness',
        verify_repair=lambda binding, evidence: bindings.append((binding, evidence)) or True, evidence='independently-verified')
    assert bindings[0][0]['prior_witness']['generation'] > bindings[0][0]['generation']
    assert repaired.admit(body(3), kind='raw', provenance='x')['status'] == 'admitted'
    (tmp_path / 'witness').write_text('corrupt')
    with pytest.raises(AdmissionError) as e: repaired.admit(body(4), kind='raw', provenance='x')
    assert code(e) == 'continuity_unavailable'


def test_installations_are_independent(tmp_path):
    (tmp_path / 'a').mkdir(); (tmp_path / 'b').mkdir()
    _, a = setup(tmp_path / 'a', installation='a'); _, b = setup(tmp_path / 'b', installation='b')
    assert a.admit(body(1), kind='raw', provenance='a')['status'] == 'admitted'
    assert b.admit(body(1, title='different'), kind='raw', provenance='b')['status'] == 'admitted'


def worker(dbpath, witness, n, queue):
    try:
        revisions = RevisionStore(dbpath, 'test', timeout=10)
        store = AdmissionStore(revisions, witness, clock=lambda: 100)
        queue.put(store.admit(body(n), kind='raw', provenance='worker')['status'])
    except Exception as exc:
        queue.put('error:' + str(exc))


def test_real_multiprocess_same_id_and_capacity_race(tmp_path, monkeypatch):
    import earshot_notify.admission as admission
    revisions, store = setup(tmp_path)
    ctx = mp.get_context('fork'); q = ctx.Queue()
    ps = [ctx.Process(target=worker, args=(revisions.path, str(tmp_path / 'witness'), 1, q)) for _ in range(2)]
    for p in ps: p.start()
    for p in ps: p.join(15); assert p.exitcode == 0
    assert sorted(q.get(timeout=2) for _ in ps) == ['admitted', 'retry']
    monkeypatch.setattr(admission, 'PENDING_OCCURRENCES', 2)
    ps = [ctx.Process(target=worker, args=(revisions.path, str(tmp_path / 'witness'), n, q)) for n in (2,3)]
    for p in ps: p.start()
    for p in ps: p.join(15); assert p.exitcode == 0
    assert sorted(q.get(timeout=2) for _ in ps) == ['admitted', 'error:backpressure']
