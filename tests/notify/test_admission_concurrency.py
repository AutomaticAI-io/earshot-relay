import json
import multiprocessing as mp
import os

import pytest

import earshot_notify.admission as admission
from earshot_notify.admission import AdmissionError, AdmissionStore
from earshot_notify.store import RevisionStore
from test_admission_store import Allow, body, ident, setup


def prepare_proposal(revisions):
    change = [{'id':'c', 'operation':'put_rule', 'target':'r', 'value':{'id':'r', 'match':{'type':'example.done'}, 'action':{'sound_id':'ding', 'speech':'none', 'urgency':'normal'}}}]
    changes = json.dumps(change)
    revisions.reserve('proposal', json.dumps({'operation':'propose', 'base_revision':1, 'changes_json':changes, 'author':'a', 'reason':'r'}))
    revisions.propose('proposal', 1, changes, 'a', 'r')
    revisions.reserve('approval', json.dumps({'operation':'approve', 'base_revision':1, 'proposal_revision':2, 'approved_change_ids':['c'], 'author':'a', 'reason':'r'}))


def hold_approval(path, entered, release, results):
    import earshot_notify.store as module
    revisions = RevisionStore(path, 'test', timeout=15, verify_consent=lambda *_: True, sound_available=lambda *_: True)
    def point(stage):
        if stage == 'before_commit':
            entered.set(); release.wait(10)
    module._operation_point = point
    try:
        results.put(('approval', revisions.approve('approval', 1, 2, ['c'], 'a', 'r')))
    except Exception as exc:
        results.put(('error', type(exc).__name__))


def hold_admission(path, witness, entered, release, results):
    import earshot_notify.admission as module
    revisions = RevisionStore(path, 'test', timeout=15)
    store = AdmissionStore(revisions, witness, clock=lambda: 100)
    def point(stage):
        if stage == 'before_witness':
            entered.set(); release.wait(10)
    module._point = point
    try:
        results.put(('admission', store.admit(body(1), kind='raw', provenance='x')['revision']))
    except Exception as exc:
        results.put(('error', type(exc).__name__))


def normal_admission(path, witness, results):
    revisions = RevisionStore(path, 'test', timeout=15)
    store = AdmissionStore(revisions, witness, clock=lambda: 100)
    results.put(('admission', store.admit(body(1), kind='raw', provenance='x')['revision']))


def normal_approval(path, results):
    revisions = RevisionStore(path, 'test', timeout=15, verify_consent=lambda *_: True, sound_available=lambda *_: True)
    results.put(('approval', revisions.approve('approval', 1, 2, ['c'], 'a', 'r')))


@pytest.mark.parametrize('first', ['approval', 'admission'])
def test_approval_admission_cross_process_lock_order(tmp_path, first):
    revisions, store = setup(tmp_path); prepare_proposal(revisions)
    ctx = mp.get_context('spawn'); entered = ctx.Event(); release = ctx.Event(); q = ctx.Queue()
    witness = str(tmp_path / 'witness')
    if first == 'approval':
        p = ctx.Process(target=hold_approval, args=(revisions.path, entered, release, q))
        other = ctx.Process(target=normal_admission, args=(revisions.path, witness, q))
    else:
        p = ctx.Process(target=hold_admission, args=(revisions.path, witness, entered, release, q))
        other = ctx.Process(target=normal_approval, args=(revisions.path, q))
    p.start(); assert entered.wait(10)
    other.start(); release.set()
    p.join(20); other.join(20)
    assert p.exitcode == other.exitcode == 0
    results = dict((q.get(timeout=3), q.get(timeout=3)))
    assert results == {'approval':3, 'admission':3 if first == 'approval' else 1}
    reopened = AdmissionStore(revisions, witness, clock=lambda: 106)
    assert reopened.admit(body(1), kind='raw', provenance='x')['revision'] == results['admission']


def hold_close(path, witness, entered, release, results):
    import earshot_notify.admission as module
    revisions = RevisionStore(path, 'test', timeout=15)
    store = AdmissionStore(revisions, witness, policy=Allow(), sound_available=lambda *_: True, clock=lambda: 106)
    def point(stage):
        if stage == 'before_witness':
            entered.set(); release.wait(10)
    module._point = point
    results.put(('close', store.close(ident(1))['outcome']))


def late_admission(path, witness, results):
    revisions = RevisionStore(path, 'test', timeout=15)
    store = AdmissionStore(revisions, witness, clock=lambda: 106)
    results.put(('detection', store.admit(body(2, origin=1), kind='detection', provenance='x')['status']))


def test_closure_serializes_racing_late_admission(tmp_path):
    revisions, store = setup(tmp_path); store.admit(body(1), kind='raw', provenance='x')
    ctx = mp.get_context('spawn'); entered = ctx.Event(); release = ctx.Event(); q = ctx.Queue()
    witness = str(tmp_path / 'witness')
    p = ctx.Process(target=hold_close, args=(revisions.path,witness,entered,release,q))
    p.start(); assert entered.wait(10)
    other = ctx.Process(target=late_admission,args=(revisions.path,witness,q)); other.start()
    release.set(); p.join(20); other.join(20)
    assert p.exitcode == other.exitcode == 0
    assert dict((q.get(timeout=3), q.get(timeout=3))) == {'close':'unmatched', 'detection':'late'}
