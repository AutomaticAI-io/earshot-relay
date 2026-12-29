import json

import pytest

from earshot_notify.admission import AdmissionError, AdmissionStore
from earshot_notify.journal import occurrence
from test_admission_store import Allow, approve, body, ident, setup
from test_dispatch_policy import FakeSeat, catalog
from earshot_notify.dispatch import Dispatcher


def test_projection_lifecycle_restart_late_and_no_body(tmp_path):
    revisions, store = setup(tmp_path, policy=Allow())
    approve(revisions)
    assert occurrence(store, ident(1)) is None
    store.admit(body(1, title='sensitive content'), kind='raw', provenance='secret provenance')
    first = occurrence(store, ident(1))
    assert first['state'] == 'pending' and first['delivery']['state'] == 'not_decided'
    store.clock = lambda: 106
    store.close(ident(1))
    assert occurrence(store, ident(1))['delivery']['state'] == 'ready'
    reopened = AdmissionStore(revisions, tmp_path / 'witness', policy=Allow(), sound_available=lambda *_: True)
    c = catalog(tmp_path)
    Dispatcher(reopened, c, seat_adapter=FakeSeat(result=TimeoutError())).dispatch(ident(1))
    reopened.admit(body(2, origin=1), kind='detection', provenance='fixture')
    result = occurrence(reopened, ident(1))
    assert result['revision'] == 3 and result['late_count'] == 1
    assert result['delivery'] == {'state': 'unknown', 'evidence': 'effect_unknown',
                                  'device_identity': 'unknown', 'device_outcome': 'unknown'}
    assert 'sensitive content' not in json.dumps(result)
    assert 'secret provenance' not in json.dumps(result)
    with pytest.raises(AdmissionError):
        Dispatcher(reopened, c, seat_adapter=FakeSeat()).dispatch(ident(1))
    with revisions._connection() as db:
        assert db.execute('SELECT count(*) FROM admission_inputs').fetchone()[0] == 0
        assert db.execute('SELECT count(*) FROM admission_outbox').fetchone()[0] == 0
        stored = json.loads(db.execute('SELECT decision FROM admission_occurrences WHERE occurrence_id=?', (ident(1),)).fetchone()[0])
        assert stored['device_identity'] == stored['device_outcome'] == 'unknown'
        assert stored['dispatch_evidence'] == 'effect_unknown'
        assert 'sensitive content' not in json.dumps(stored)


def test_installation_isolation_and_invalid_key(tmp_path):
    (tmp_path / 'a').mkdir(); (tmp_path / 'b').mkdir()
    _, a = setup(tmp_path / 'a', installation='a')
    _, b = setup(tmp_path / 'b', installation='b')
    a.admit(body(1), kind='raw', provenance='fixture')
    assert occurrence(a, ident(1)) is not None
    assert occurrence(b, ident(1)) is None
    with pytest.raises(AdmissionError) as exc:
        occurrence(a, 'not-a-uuid')
    assert exc.value.code == 'invalid'


def test_projection_uses_witness_and_does_not_reveal_decision_fields(tmp_path):
    revisions, store = setup(tmp_path, policy=Allow()); approve(revisions)
    store.admit(body(1), kind='raw', provenance='fixture')
    store.clock = lambda: 106
    store.close(ident(1))
    data = occurrence(store, ident(1))
    assert set(data) == {'occurrence_id', 'revision', 'state', 'disposition', 'late_count', 'delivery'}
    with revisions._connection() as db:
        db.execute("UPDATE admission_occurrences SET late_count=99")
    with pytest.raises(AdmissionError) as exc:
        occurrence(store, ident(1))
    assert exc.value.code == 'continuity_unavailable'


def test_accepted_and_cancelled_are_not_device_outcomes(tmp_path):
    revisions, store = setup(tmp_path, policy=Allow()); approve(revisions)
    c = catalog(tmp_path)
    store.admit(body(1), kind='raw', provenance='fixture')
    store.clock = lambda: 106
    store.close(ident(1))
    Dispatcher(store, c, seat_adapter=FakeSeat()).dispatch(ident(1))
    delivery = occurrence(store, ident(1))['delivery']
    assert delivery == {'state': 'completed', 'evidence': 'transport_accepted',
                        'device_identity': 'unknown', 'device_outcome': 'unknown'}
    store.admit(body(2), kind='raw', provenance='fixture')
    store.clock = lambda: 112
    store.close(ident(2))
    store.finish(ident(2), 'cancelled')
    assert occurrence(store, ident(2))['delivery']['state'] == 'cancelled'


def test_inflight_projection_and_recovery(tmp_path):
    revisions, store = setup(tmp_path, policy=Allow()); approve(revisions)
    store.admit(body(1), kind='raw', provenance='fixture')
    store.clock = lambda: 106
    store.close(ident(1)); store.claim(ident(1))
    assert occurrence(store, ident(1))['delivery']['state'] == 'inflight'
    reopened = AdmissionStore(revisions, tmp_path / 'witness')
    dispatcher = Dispatcher(reopened, catalog(tmp_path))
    assert dispatcher.recover() == 1
    assert occurrence(reopened, ident(1))['delivery']['state'] == 'unknown'
    assert dispatcher.recover() == 0


@pytest.mark.parametrize('encoded,expected', [
    (json.dumps({'outcome': 'private-future', 'message': 'private-marker'}), 'unknown'),
    (json.dumps({'message': 'private-marker'}), 'unknown'),
    (json.dumps({'outcome': ['private-marker']}), 'unknown'),
    (json.dumps({'outcome': 'unmatched', 'message': 'private-marker'}), 'not_dispatched'),
    ('{private-marker', 'refused'),
    (json.dumps(['private-marker']), 'refused'),
])
def test_unknown_decisions_never_assert_silence_or_leak(tmp_path, encoded, expected):
    revisions, store = setup(tmp_path, policy=Allow())
    store.admit(body(1), kind='raw', provenance='fixture')
    store.clock = lambda: 106
    store.close(ident(1))
    with store._transaction() as db:
        db.execute('DELETE FROM admission_outbox WHERE occurrence_id=?', (ident(1),))
        db.execute('UPDATE admission_occurrences SET decision=? WHERE occurrence_id=?', (encoded, ident(1)))
    if expected == 'refused':
        with pytest.raises(AdmissionError) as exc:
            occurrence(store, ident(1))
        assert exc.value.code == 'continuity_unavailable'
    else:
        projected = occurrence(store, ident(1))
        assert projected['delivery']['state'] == expected
        assert projected['delivery']['evidence'] == ('decision' if expected == 'not_dispatched' else 'unknown')
        assert 'private' not in json.dumps(projected)


def test_terminal_with_outbox_conflict_refused_without_leak(tmp_path):
    revisions, store = setup(tmp_path, policy=Allow()); approve(revisions)
    store.admit(body(1), kind='raw', provenance='fixture')
    store.clock = lambda: 106
    store.close(ident(1))
    with store._transaction() as db:
        db.execute('UPDATE admission_occurrences SET decision=? WHERE occurrence_id=?',
                   (json.dumps({'outcome': 'matched', 'dispatch_outcome': 'completed', 'secret': 'private-marker'}), ident(1)))
    with pytest.raises(AdmissionError) as exc:
        occurrence(store, ident(1))
    assert exc.value.code == 'continuity_unavailable' and 'private-marker' not in str(exc.value)
