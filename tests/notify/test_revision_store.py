import json
import multiprocessing as mp
import os
import sqlite3

import pytest

from earshot_notify import ContractError, load_approved
from earshot_notify.store import Corrupt, Refused, RevisionStore, UnknownOutcome


DEVICE = '00000000-0000-4000-8000-000000000002'


def allow(installation, binding, proof):
    return proof == (installation, binding)


def available(installation, identifier):
    return True


def make(path, installation='install-a', **overrides):
    ports = dict(verify_consent=allow, sound_available=available, device_available=available)
    ports.update(overrides)
    return RevisionStore.create(path, installation, 'bootstrap', 'operator', 'bootstrap', **ports)


def reopen(path, installation='install-a', **overrides):
    ports = dict(verify_consent=allow, sound_available=available, device_available=available)
    ports.update(overrides)
    return RevisionStore(path, installation, **ports)


def rule(name, sound='tone', device=None):
    action = {'sound_id': sound, 'speech': 'none', 'urgency': 'normal'}
    if device:
        action['delivery'] = {'policy': 'devices', 'device_ids': [device]}
    return {'id': name, 'match': {'type': 'example.event'}, 'action': action}


def put(name, target, sound='tone', device=None):
    return {'id': name, 'operation': 'put_rule', 'target': target,
            'value': rule(target, sound, device)}


def reserve(store, sid, intent):
    store.reserve(sid, json.dumps(intent))
    assert store.reconcile(sid) == {'status': 'unknown'}


def proposal_intent(base, changes, author='agent', reason='proposal'):
    return {'operation': 'propose', 'base_revision': base, 'changes_json': json.dumps(changes), 'author': author, 'reason': reason}


def approval_intent(base, proposal, ids):
    return {'operation': 'approve', 'base_revision': base, 'proposal_revision': proposal,
            'approved_change_ids': ids, 'author': 'operator', 'reason': 'approved'}


def rejection_intent(proposal, reason):
    return {'operation': 'reject', 'proposal_revision': proposal, 'author': 'operator', 'reason': reason}


def undo_intent(base, target):
    return {'operation': 'undo', 'base_revision': base, 'restores_revision': target,
            'author': 'operator', 'reason': 'undo'}


def propose(store, sid, base, changes):
    reserve(store, sid, proposal_intent(base, changes))
    return store.propose(sid, base, json.dumps(changes), 'agent', 'proposal')


def approve(store, sid, base, proposal, ids, *, proof=True):
    reserve(store, sid, approval_intent(base, proposal, ids))
    binding = {'operation': 'approve', 'submission_id': sid, 'base_revision': base,
               'proposal_revision': proposal, 'approved_change_ids': sorted(ids)}
    return store.approve(sid, base, proposal, ids, 'operator', 'approved',
                         (store.installation, binding) if proof is True else proof)


def undo(store, sid, base, target, *, proof=True):
    reserve(store, sid, undo_intent(base, target))
    binding = {'operation': 'undo', 'submission_id': sid, 'base_revision': base,
               'restores_revision': target}
    return store.undo(sid, base, target, 'operator', 'undo',
                      (store.installation, binding) if proof is True else proof)


def data(store):
    history, active = store.history()
    return [json.loads(x) for x in history], active


def test_vector_rejection_partial_approval_undo_and_restart(tmp_path):
    path = tmp_path / 'map.sqlite'
    s = make(path)
    from pathlib import Path
    vectors = json.loads((Path(__file__).parent / 'vectors.json').read_text())
    build = vectors['approved']['rules'][0]
    other = {'id': 'other', 'match': {'type': 'example.other'},
             'action': {'sound_id': 'example-b', 'speech': 'none',
                        'delivery': {'policy': 'seat'}, 'urgency': 'normal'}}
    changes = [{'id': 'c1', 'operation': 'put_rule', 'target': 'build', 'value': build},
               {'id': 'c2', 'operation': 'put_rule', 'target': 'other', 'value': other}]
    assert propose(s, 'p1', 1, changes) == 2
    reserve(s, 'r1', rejection_intent(2, 'not yet')); assert s.reject('r1', 2, 'operator', 'not yet') == 3
    assert data(s)[1] == 1
    assert propose(s, 'p2', 1, changes) == 4
    assert approve(s, 'a1', 1, 4, ['c1']) == 5
    assert [r['id'] for r in json.loads(s.active())['rules']] == ['build']
    assert json.loads(s.active())['rules'] == vectors['approved']['rules']
    assert undo(s, 'u1', 5, 1) == 6
    h, active = data(reopen(path))
    assert active == 6 and h[2]['rules'] == [] and h[5]['rules'] == []
    assert [r['state'] for r in h] == ['approved', 'proposed', 'rejected', 'proposed', 'approved', 'approved']
    assert load_approved(s.active()).revision == 6
    assert s.reconcile('a1')['revision'] == 5


def test_unrelated_rules_and_defaults_remain(tmp_path):
    s = make(tmp_path / 'db')
    default = {'source': 'urn:unchanged', 'action': rule('x')['action']}
    p = propose(s, 'p1', 1, [put('c1', 'old'), {'id': 'c2', 'operation': 'put_default', 'target': 'urn:unchanged', 'value': default}])
    a = approve(s, 'a1', 1, p, ['c1', 'c2'])
    p = propose(s, 'p2', a, [put('c3', 'new'), put('c4', 'excluded')])
    approve(s, 'a2', a, p, ['c3'])
    active = json.loads(s.active())
    assert [r['id'] for r in active['rules']] == ['old', 'new']
    assert active['source_defaults'] == [default]


def test_stale_reject_uses_original_base_and_disposition_once(tmp_path):
    s = make(tmp_path / 'db')
    p1 = propose(s, 'p1', 1, [put('c1', 'one')])
    p2 = propose(s, 'p2', 1, [put('c2', 'two')])
    a = approve(s, 'a1', 1, p1, ['c1'])
    with pytest.raises(Refused, match='stale_base'):
        approve(s, 'stale', 1, p2, ['c2'])
    reserve(s, 'reject', rejection_intent(p2, 'no')); s.reject('reject', p2, 'operator', 'no')
    h, active = data(s)
    assert active == a and h[-1]['base_revision'] == 1 and h[-1]['rules'] == []
    reserve(s, 'again', rejection_intent(p2, 'again'))
    with pytest.raises(Refused, match='disposed'):
        s.reject('again', p2, 'operator', 'again')
    assert s.reconcile('again')['status'] == 'not-applied'


@pytest.mark.parametrize('ids', [['bad']])
def test_invalid_selection_is_definite_refusal(tmp_path, ids):
    s = make(tmp_path / 'db'); p = propose(s, 'p', 1, [put('c1', 'one')])
    with pytest.raises(Refused):
        approve(s, 'a', 1, p, ids)
    assert data(s)[1] == 1 and s.reconcile('a')['status'] == 'not-applied'


@pytest.mark.parametrize('proof', [None, False, ('wrong-install', {}), ('install-a', {'operation': 'approve'})])
def test_consent_fails_closed(tmp_path, proof):
    s = make(tmp_path / 'db'); p = propose(s, 'p', 1, [put('c1', 'one')])
    with pytest.raises(Refused, match='consent'):
        approve(s, 'a', 1, p, ['c1'], proof=proof)
    assert data(s)[1] == 1


@pytest.mark.parametrize('port,answer', [('sound_available', False), ('sound_available', None), ('device_available', False), ('device_available', None)])
def test_full_snapshot_activation_fails_closed(tmp_path, port, answer):
    s = make(tmp_path / 'db', **{port: lambda *_: answer})
    p = propose(s, 'p', 1, [put('c1', 'one', device=DEVICE)])
    with pytest.raises(Refused, match='unavailable'):
        approve(s, 'a', 1, p, ['c1'])
    assert data(s)[1] == 1


def test_undo_checks_full_restored_snapshot(tmp_path):
    path = tmp_path / 'db'; s = make(path)
    p = propose(s, 'p', 1, [put('c', 'one')]); a = approve(s, 'a', 1, p, ['c'])
    b = undo(s, 'u1', a, 1)
    s = reopen(path, sound_available=lambda *_: None)
    with pytest.raises(Refused, match='sound_unavailable'):
        undo(s, 'u2', b, a)
    assert data(s)[1] == b


def test_isolation_and_not_earlier_undo(tmp_path):
    a = make(tmp_path / 'a', 'a'); b = make(tmp_path / 'b', 'b')
    p = propose(a, 'p', 1, [put('c', 'one')]); rev = approve(a, 'a', 1, p, ['c'])
    assert data(b)[1] == 1
    with pytest.raises(Corrupt):
        reopen(tmp_path / 'a', 'b')
    with pytest.raises(Refused, match='invalid_restore_target'):
        undo(a, 'u', rev, rev)


@pytest.mark.parametrize('intent', [
    {'operation': 'approve'},
    dict(rejection_intent(2, 'no'), extra=True),
    {'operation': 'undo', 'base_revision': False, 'restores_revision': {}, 'author': '', 'reason': ''},
    dict(undo_intent(2, 1), base_revision=0),
    dict(undo_intent(2, 1), restores_revision=1.5),
    dict(undo_intent(2, 1), restores_revision=2**63),
    dict(undo_intent(2, 1), author='x' * 257),
    dict(undo_intent(2, 1), reason=''),
    approval_intent(1, 2, []),
    approval_intent(1, 2, ['c', 'c']),
    approval_intent(1, 2, ['Bad']),
    dict(proposal_intent(1, [put('c', 'one')]), changes_json='{}'),
    dict(proposal_intent(1, [put('c', 'one')]), changes_json='[{"id":"c","id":"x"}]'),
    proposal_intent(1, [put('c', 'one'), put('c', 'two')]),
    proposal_intent(1, [put('c', 'one'), put('d', 'one')]),
    proposal_intent(1, [dict(put('c', 'one'), extra=True)]),
    proposal_intent(1, [dict(put('c', 'one'), target='other')]),
    proposal_intent(1, [dict(put('c', 'one'), value=dict(rule('one'), extra=True))]),
    proposal_intent(1, [dict(put('c', 'one'), operation='delete_rule')]),
    proposal_intent(1, [put(f'c{i}', f'r{i}') for i in range(1001)]),
])
def test_reserve_rejects_malformed_intent_without_receipt(tmp_path, intent):
    path = tmp_path / 'db'; s = make(path)
    with pytest.raises((Refused, ContractError)):
        s.reserve('invalid', json.dumps(intent))
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT count(*) FROM submissions WHERE submission_id='invalid'").fetchone()[0] == 0
    assert s.reconcile('invalid')['status'] == 'unknown'
    assert data(reopen(path))[1] == 1


@pytest.mark.parametrize('intent', [
    proposal_intent(99, [put('c', 'one')]),
    proposal_intent(99, [{'id': 'd', 'operation': 'delete_rule', 'target': 'absent', 'value': None}]),
    approval_intent(99, 100, ['unknown']),
    rejection_intent(100, 'no'),
    undo_intent(99, 100),
])
def test_reserve_accepts_closed_intent_without_dynamic_base_checks(tmp_path, intent):
    path = tmp_path / 'db'; s = make(path)
    reserve(s, 'valid', intent)
    assert reopen(path).reconcile('valid')['status'] == 'unknown'


@pytest.mark.parametrize('status', ['pending', 'not-applied', 'applied'])
def test_invalid_stored_intent_fails_audit_for_every_receipt_status(tmp_path, status):
    path = tmp_path / 'db'; s = make(path)
    if status == 'applied':
        propose(s, 'sid', 1, [put('c', 'one')])
    else:
        reserve(s, 'sid', rejection_intent(2, 'no'))
        if status == 'not-applied':
            s.fence('sid')
    with sqlite3.connect(path) as db:
        db.execute("UPDATE submissions SET intent=? WHERE submission_id='sid'", (json.dumps({'operation': 'reject', 'extra': True}),))
    with pytest.raises(Corrupt): s.reconcile('sid')
    with pytest.raises(Corrupt): reopen(path)


def test_unavailable_store_reconcile_is_unknown(tmp_path):
    path = tmp_path / 'db'; s = make(path)
    reserve(s, 'p', proposal_intent(1, [put('c', 'one')]))
    os.rename(path, tmp_path / 'removed')
    assert s.reconcile('p')['status'] == 'unknown'


def test_reserved_intent_cannot_be_substituted(tmp_path):
    s = make(tmp_path / 'db')
    original = [put('c', 'one')]
    reserve(s, 'sid', proposal_intent(1, original))
    with pytest.raises(Refused, match='intent_mismatch'):
        s.propose('sid', 1, json.dumps([put('c', 'other')]), 'agent', 'proposal')
    assert s.reconcile('sid')['status'] == 'unknown'
    assert s.propose('sid', 1, json.dumps(original), 'agent', 'proposal') == 2
    assert s.reconcile('sid')['revision'] == 2


def test_callback_cannot_change_caller_selection_after_consent(tmp_path):
    ids = ['c1']
    def verifier(installation, binding, proof):
        assert binding['approved_change_ids'] == ['c1']
        ids[:] = ['c2']
        return True
    s = make(tmp_path / 'db', verify_consent=verifier)
    p = propose(s, 'p', 1, [put('c1', 'one'), put('c2', 'two')])
    reserve(s, 'a', approval_intent(1, p, ids))
    assert s.approve('a', 1, p, ids, 'operator', 'approved', 'proof') == 3
    assert json.loads(s.active())['approved_change_ids'] == ['c1']
    assert [r['id'] for r in json.loads(s.active())['rules']] == ['one']


def test_absent_selection_never_means_all(tmp_path):
    s = make(tmp_path / 'db'); p = propose(s, 'p', 1, [put('c', 'one')])
    reserve(s, 'a', approval_intent(1, p, ['c']))
    with pytest.raises(Refused):
        s.approve('a', 1, p, None, 'operator', 'approved', None)
    assert s.reconcile('a')['status'] == 'unknown'
    assert data(s)[1] == 1


def test_fencing_never_reexecutes_and_exact_attribution(tmp_path):
    s = make(tmp_path / 'db')
    reserve(s, 'lost-before', proposal_intent(1, [put('c', 'one')])); assert s.reconcile('lost-before')['status'] == 'unknown'
    s.fence('lost-before')
    assert s.reconcile('lost-before')['status'] == 'not-applied'
    with pytest.raises(Refused, match='terminal'):
        s.propose('lost-before', 1, json.dumps([put('c', 'one')]), 'agent', 'proposal')
    p = propose(s, 'p', 1, [put('c', 'one')]); a = approve(s, 'a', 1, p, ['c'])
    first = undo(s, 'u1', a, 1)
    p2 = propose(s, 'p2', first, [put('c', 'one')]); a2 = approve(s, 'a2', first, p2, ['c'])
    second = undo(s, 'u2', a2, 1)
    assert s.reconcile('u1')['revision'] == first and s.reconcile('u2')['revision'] == second
    assert s.reconcile('absent')['status'] == 'unknown'
    assert len(data(s)[0]) == 7


def _worker(path, mode, sid, base, proposal, barrier, queue):
    s = reopen(path, timeout=10)
    barrier.wait()
    try:
        if mode == 'approve':
            binding = {'operation': 'approve', 'submission_id': sid, 'base_revision': base, 'proposal_revision': proposal, 'approved_change_ids': ['c']}
            result = s.approve(sid, base, proposal, ['c'], 'operator', 'yes', ('install-a', binding))
        elif mode == 'reject':
            result = s.reject(sid, proposal, 'operator', 'no')
        else:
            binding = {'operation': 'undo', 'submission_id': sid, 'base_revision': base, 'restores_revision': 1}
            result = s.undo(sid, base, 1, 'operator', 'undo', ('install-a', binding))
        queue.put(('applied', result))
    except Refused:
        queue.put(('refused', None))


def test_real_process_approve_reject_race(tmp_path):
    path = str(tmp_path / 'db'); s = make(path); p = propose(s, 'p', 1, [put('c', 'one')])
    reserve(s, 'a', dict(approval_intent(1, p, ['c']), reason='yes'))
    reserve(s, 'r', rejection_intent(p, 'no'))
    ctx = mp.get_context('spawn'); barrier = ctx.Barrier(2); q = ctx.Queue()
    workers = [ctx.Process(target=_worker, args=(path, kind, sid, 1, p, barrier, q)) for kind, sid in [('approve', 'a'), ('reject', 'r')]]
    for w in workers: w.start()
    for w in workers: w.join(20); assert w.exitcode == 0
    assert sorted(q.get(timeout=2)[0] for _ in workers) == ['applied', 'refused']
    h, active = data(reopen(path)); assert len(h) == 3 and active in (1, 3)


def test_real_process_approval_undo_cas_race(tmp_path):
    path = str(tmp_path / 'db'); s = make(path)
    p1 = propose(s, 'p1', 1, [put('c', 'one')]); base = approve(s, 'a1', 1, p1, ['c'])
    p2 = propose(s, 'p2', base, [put('c', 'two')])
    reserve(s, 'a2', dict(approval_intent(base, p2, ['c']), reason='yes'))
    reserve(s, 'u', undo_intent(base, 1))
    ctx = mp.get_context('spawn'); barrier = ctx.Barrier(2); q = ctx.Queue()
    workers = [ctx.Process(target=_worker, args=(path, kind, sid, base, p2, barrier, q)) for kind, sid in [('approve', 'a2'), ('undo', 'u')]]
    for w in workers: w.start()
    for w in workers: w.join(20); assert w.exitcode == 0
    assert sorted(q.get(timeout=2)[0] for _ in workers) == ['applied', 'refused']
    assert data(reopen(path))[1] == 5


def test_real_process_two_undo_cas_race(tmp_path):
    path = str(tmp_path / 'db'); s = make(path)
    p = propose(s, 'p', 1, [put('c', 'one')]); base = approve(s, 'a', 1, p, ['c'])
    reserve(s, 'u1', undo_intent(base, 1)); reserve(s, 'u2', undo_intent(base, 1))
    ctx = mp.get_context('spawn'); barrier = ctx.Barrier(2); q = ctx.Queue()
    workers = [ctx.Process(target=_worker, args=(path, 'undo', sid, base, p, barrier, q)) for sid in ('u1', 'u2')]
    for worker in workers: worker.start()
    for worker in workers: worker.join(20); assert worker.exitcode == 0
    assert sorted(q.get(timeout=2)[0] for _ in workers) == ['applied', 'refused']
    assert data(reopen(path))[1] == 4


def _crash(path, when):
    import earshot_notify.store as module
    s = reopen(path)
    def crash(stage):
        if stage == ('before_commit' if when == 'before' else 'after_commit'):
            os._exit(71 if when == 'before' else 72)
    module._operation_point = crash
    s.propose('crash', 1, json.dumps([put('c', 'one')]), 'agent', 'p')


@pytest.mark.parametrize('when,exitcode,expected', [('before', 71, 'unknown'), ('after', 72, 'applied')])
def test_process_crash_before_and_after_commit(tmp_path, when, exitcode, expected):
    path = str(tmp_path / 'db'); s = make(path); reserve(s, 'crash', proposal_intent(1, [put('c', 'one')], reason='p'))
    ctx = mp.get_context('spawn'); p = ctx.Process(target=_crash, args=(path, when)); p.start(); p.join(20)
    assert p.exitcode == exitcode
    s = reopen(path); assert s.reconcile('crash')['status'] == expected
    if when == 'before':
        assert len(data(s)[0]) == 1
        s.fence('crash'); assert s.reconcile('crash')['status'] == 'not-applied'
    else:
        assert len(data(s)[0]) == 2


def _paused_approval(path, ready, release):
    import earshot_notify.store as module
    s = reopen(path, timeout=10)
    def pause(stage):
        if stage == 'before_commit':
            ready.set()
            if not release.wait(10):
                os._exit(90)
    module._operation_point = pause
    binding = {'operation': 'approve', 'submission_id': 'paused', 'base_revision': 1,
               'proposal_revision': 2, 'approved_change_ids': ['c']}
    s.approve('paused', 1, 2, ['c'], 'operator', 'yes', ('install-a', binding))


def test_real_inflight_reader_and_fence(tmp_path):
    path = str(tmp_path / 'db'); s = make(path, timeout=0.02)
    propose(s, 'p', 1, [put('c', 'one')]); reserve(s, 'paused', dict(approval_intent(1, 2, ['c']), reason='yes'))
    ctx = mp.get_context('spawn'); ready = ctx.Event(); release = ctx.Event()
    p = ctx.Process(target=_paused_approval, args=(path, ready, release))
    p.start()
    try:
        assert ready.wait(10)
        before, active = data(s)
        assert active == 1 and len(before) == 2
        assert s.reconcile('paused')['status'] == 'unknown'
        with pytest.raises(UnknownOutcome): s.fence('paused')
    finally:
        release.set(); p.join(20)
    assert p.exitcode == 0
    after, active = data(reopen(path))
    assert active == 3 and len(after) == 3
    assert s.reconcile('paused')['status'] == 'applied'


def test_lost_commit_response_reconciles_exact_revision(tmp_path, monkeypatch):
    import earshot_notify.store as module
    s = make(tmp_path / 'db'); reserve(s, 'lost', proposal_intent(1, [put('c', 'one')], reason='p'))
    def lost(stage):
        if stage == 'after_commit':
            raise sqlite3.OperationalError('simulated lost acknowledgment')
    monkeypatch.setattr(module, '_operation_point', lost)
    with pytest.raises(UnknownOutcome):
        s.propose('lost', 1, json.dumps([put('c', 'one')]), 'agent', 'p')
    assert s.reconcile('lost')['revision'] == 2
    with pytest.raises(Refused, match='terminal'):
        s.propose('lost', 1, json.dumps([put('c', 'one')]), 'agent', 'p')
    assert len(data(s)[0]) == 2


def test_read_snapshot_old_or_new_during_uncommitted_write(tmp_path):
    path = tmp_path / 'db'; s = make(path)
    db = sqlite3.connect(path, isolation_level=None); db.execute('BEGIN IMMEDIATE')
    db.execute('UPDATE metadata SET active=999')
    assert data(s)[1] == 1
    db.rollback(); db.close(); assert data(s)[1] == 1


def test_fence_refuses_while_writer_inflight(tmp_path):
    path = tmp_path / 'db'; s = make(path, timeout=0.01); reserve(s, 'sid', proposal_intent(1, [put('c', 'one')]))
    db = sqlite3.connect(path, isolation_level=None); db.execute('BEGIN IMMEDIATE')
    assert s.reconcile('sid')['status'] == 'unknown'
    with pytest.raises(UnknownOutcome): s.fence('sid')
    assert s.reconcile('sid')['status'] == 'unknown'
    db.rollback(); db.close(); s.fence('sid')
    assert s.reconcile('sid')['status'] == 'not-applied'


@pytest.mark.parametrize('damage', ['pointer', 'snapshot', 'variant', 'receipt', 'version', 'intent'])
def test_cross_record_corruption_fails_closed(tmp_path, damage):
    path = tmp_path / 'db'; s = make(path)
    p = propose(s, 'p', 1, [put('c', 'one')]); approve(s, 'a', 1, p, ['c'])
    with sqlite3.connect(path) as db:
        if damage == 'pointer': db.execute('UPDATE metadata SET active=2')
        elif damage == 'receipt': db.execute("DELETE FROM submissions WHERE submission_id='a'")
        elif damage == 'intent':
            intent = json.loads(db.execute("SELECT intent FROM submissions WHERE submission_id='a'").fetchone()[0])
            intent['proposal_revision'] = 999
            db.execute("UPDATE submissions SET intent=? WHERE submission_id='a'", (json.dumps(intent),))
        else:
            body = json.loads(db.execute('SELECT body FROM revisions WHERE revision=3').fetchone()[0])
            if damage == 'snapshot': body['rules'] = []
            elif damage == 'variant': body['changes'] = []
            else: body['version'] = 'sound-map.v2'
            db.execute('UPDATE revisions SET body=? WHERE revision=3', (json.dumps(body),))
    with pytest.raises(Corrupt, match='repair'):
        s.active()
    with pytest.raises(Corrupt): reopen(path)


def test_physically_damaged_file_is_corrupt_not_unknown(tmp_path):
    path = tmp_path / 'map.db'
    store = make(path)
    for suffix in ('-wal', '-shm'):
        if os.path.exists(str(path) + suffix):
            os.remove(str(path) + suffix)
    path.write_bytes(b'bad header' * 512)
    with pytest.raises(Corrupt):
        store.history()
    with pytest.raises(Corrupt):
        store.reconcile('bootstrap')
    with pytest.raises(Corrupt):
        store.fence('bootstrap')
    with pytest.raises(Corrupt):
        reopen(path)


def test_bytes_path_creates_and_reopens(tmp_path):
    path = os.fsencode(tmp_path / 'map.db')
    store = make(path)
    assert store.reconcile('bootstrap') == {'status': 'applied', 'revision': 1, 'detail': None}
    assert reopen(path).history()[1] == 1


def test_bootstrap_submission_id_reuse_is_definite_refusal(tmp_path):
    store = make(tmp_path / 'map.db')
    with pytest.raises(Refused, match='submission_already_terminal'):
        store.reject('bootstrap', 1, 'operator', 'no')
    assert store.reconcile('bootstrap') == {'status': 'applied', 'revision': 1, 'detail': None}
    assert len(store.history()[0]) == 1
