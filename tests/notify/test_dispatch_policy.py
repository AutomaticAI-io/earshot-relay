import json
import multiprocessing as mp
import sqlite3

import pytest

from earshot_notify.admission import AdmissionError, AdmissionStore
from earshot_notify.catalog import Catalog
from earshot_notify.dispatch import Dispatcher, Target
from earshot_notify.policy import SourcePolicy
from earshot_notify.store import RevisionStore
from test_admission_store import setup, approve, body, ident


def config(path, *, enabled=True, burst=2, window=60, coalesce=10):
    path.write_text(json.dumps({'version':'notification-policy.v1', 'installation':'test',
        'sources':{'urn:test':{'enabled':enabled, 'burst':burst, 'window_seconds':window, 'coalesce_seconds':coalesce}}}))


def rig(tmp_path, **kw):
    path = tmp_path / 'policy.json'; config(path, **kw)
    policy = SourcePolicy('test', path)
    revisions, store = setup(tmp_path, policy=policy); approve(revisions)
    return revisions, store, path


def close(store, number, t):
    store.clock = lambda: t
    store.admit(body(number), kind='raw', provenance='fixture')
    store.clock = lambda: t + 5
    return store.close(ident(number))


def test_policy_restart_coalescing_burst_and_disabled(tmp_path):
    revisions, store, path = rig(tmp_path)
    assert close(store, 1, 100)['outcome'] == 'matched'
    second = close(store, 2, 101)
    assert second['outcome'] == 'coalesced' and second['policy']['suppressed_count'] == 1
    store = AdmissionStore(revisions, tmp_path / 'witness', policy=SourcePolicy('test', path), sound_available=lambda *_: True)
    assert close(store, 3, 120)['outcome'] == 'matched'
    assert close(store, 4, 140)['outcome'] == 'burst_limited'
    assert close(store, 5, 180)['outcome'] == 'matched'
    config(path, enabled=False)
    assert close(store, 6, 200)['outcome'] == 'source_disabled'
    with revisions._connection() as db:
        assert db.execute('select count(*) from admission_outbox').fetchone()[0] == 3


def test_configured_event_service_wires_policy_and_catalog(tmp_path):
    from earshot_notify.event_config import open_events
    revisions, store, path = rig(tmp_path); c = catalog(tmp_path)
    event_config = tmp_path / 'events.json'
    event_config.write_text(json.dumps({'installation':'test', 'database':str(revisions.path),
        'witness':str(tmp_path / 'witness'), 'grants':{}, 'policy':str(path), 'catalog':str(c.directory)}))
    service = open_events(event_config, revisions=revisions)
    assert isinstance(service.store.policy, SourcePolicy)
    assert service.catalog.preview('ding').status == 'available'
    assert service.store.sound_available('test', 'ding') is True
    assert service.store.sound_available('another', 'ding') is False
    path.write_text('bad config')
    with pytest.raises(ValueError): open_events(event_config, revisions=revisions)


def test_invalid_configuration_does_not_close_or_dispatch(tmp_path):
    revisions, store, path = rig(tmp_path)
    store.clock = lambda: 100
    store.admit(body(1), kind='raw', provenance='fixture')
    path.write_text('{invalid')
    store.clock = lambda: 106
    with pytest.raises(AdmissionError) as exc:
        store.close(ident(1))
    assert exc.value.code == 'temporarily_unavailable'
    with revisions._connection() as db:
        assert db.execute('select state from admission_occurrences').fetchone()[0] == 'pending'
        assert db.execute('select count(*) from admission_outbox').fetchone()[0] == 0


class FakeSeat:
    def __init__(self, *, target=Target(True, False, False), result='accepted'):
        self.target = target; self.result = result; self.sent = []
    def prepare(self, action): return self.target
    def send(self, target, data, media_type, speech, urgency):
        self.sent.append((data, media_type, speech, urgency))
        if isinstance(self.result, Exception): raise self.result
        return self.result


def catalog(tmp_path):
    c = Catalog(tmp_path / 'catalog')
    sound = c.preview('chime')
    import io
    c.upload('ding', 'fixture', io.BytesIO(sound.data), sound.media_type)
    return c


def test_dispatch_real_catalog_bytes_and_replay_refusal(tmp_path):
    _, store, _ = rig(tmp_path)
    c = catalog(tmp_path); seat = FakeSeat()
    assert close(store, 1, 100)['outcome'] == 'matched'
    result = Dispatcher(store, c, seat_adapter=seat).dispatch(ident(1))
    assert result['dispatch_outcome'] == 'completed'
    assert result['dispatch_evidence'] == 'transport_accepted'
    assert seat.sent == [(c.preview('ding').data, 'audio/wav', 'private-title', 'normal')]
    with pytest.raises(AdmissionError): Dispatcher(store, c, seat_adapter=seat).dispatch(ident(1))
    assert len(seat.sent) == 1


@pytest.mark.parametrize('mutation,expected', [('deleted','sound_unavailable'), ('corrupt','sound_invalid'), ('unknown','sound_unknown')])
def test_catalog_rechecked_after_decision(tmp_path, mutation, expected):
    _, store, _ = rig(tmp_path); c = catalog(tmp_path); seat = FakeSeat()
    close(store, 1, 100)
    if mutation == 'unknown':
        c.path.unlink()
    else:
        with sqlite3.connect(c.path) as db:
            if mutation == 'deleted': db.execute("delete from sounds where id='ding'")
            else: db.execute("update sounds set payload=? where id='ding'", (b'corrupt',))
    result = Dispatcher(store, c, seat_adapter=seat).dispatch(ident(1))
    assert result['dispatch_outcome'] == 'failed' and result['dispatch_evidence'] == expected
    assert not seat.sent


def test_refusal_privacy_and_preview(tmp_path):
    _, store, _ = rig(tmp_path); c = catalog(tmp_path)
    public = FakeSeat(target=Target(True, True, False))
    action = {'sound_id':'ding', 'speech':'title', 'urgency':'normal'}
    assert Dispatcher(store, c, seat_adapter=public).preview(action, 'secret') == ('failed', 'privacy_refused')
    close(store, 1, 100)
    assert Dispatcher(store, c, seat_adapter=public).dispatch(ident(1))['dispatch_evidence'] == 'privacy_refused'
    assert not public.sent
    assert Dispatcher(store, c, seat_adapter=public, allow_public_speech=True).preview(action, 'secret')[0] == 'completed'
    for delivery in ({'policy':'broadcast'}, {'policy':'devices','device_ids':['x']}):
        assert Dispatcher(store, c, seat_adapter=public).preview(dict(action, delivery=delivery), 'secret')[1] == 'target_refused'
    no_speech = dict(action, speech='none')
    assert Dispatcher(store, c).preview(no_speech)[1] == 'seat_unavailable'
    assert Dispatcher(store, c, seat_adapter=FakeSeat(target=Target(False, False, False))).preview(no_speech)[1] == 'seat_unavailable'
    assert Dispatcher(store, c, seat_adapter=FakeSeat()).preview(dict(no_speech, urgency='alarm'))[1] == 'target_refused'
    assert Dispatcher(store, c, seat_adapter=public).preview(action)[1] == 'speech_missing'


def test_lost_ack_and_inflight_recovery_are_terminal_unknown(tmp_path):
    revisions, store, path = rig(tmp_path); c = catalog(tmp_path)
    close(store, 1, 100)
    seat = FakeSeat(result=TimeoutError())
    result = Dispatcher(store, c, seat_adapter=seat).dispatch(ident(1))
    assert result['dispatch_outcome'] == 'unknown'
    close(store, 2, 120)
    store.claim(ident(2))  # crash after claim
    reopened = AdmissionStore(revisions, tmp_path / 'witness', policy=SourcePolicy('test', path), sound_available=lambda *_: True)
    d = Dispatcher(reopened, c, seat_adapter=seat)
    assert d.recover() == 1
    assert reopened.close(ident(2))['dispatch_outcome'] == 'unknown'
    with pytest.raises(AdmissionError): d.dispatch(ident(2))
    assert len(seat.sent) == 1


def crash_worker(db, witness, policy, catalog_path, queue):
    import os
    r = RevisionStore(db, 'test', timeout=15)
    s = AdmissionStore(r, witness, policy=SourcePolicy('test', policy), sound_available=lambda *_: True)
    class CrashSeat(FakeSeat):
        def send(self, *args):
            queue.put('effect-entered')
            queue.close(); queue.join_thread()
            os._exit(23)
    Dispatcher(s, Catalog(catalog_path), seat_adapter=CrashSeat()).dispatch(ident(1))


def test_process_dies_after_effect_boundary_and_restart_never_resends(tmp_path):
    revisions, store, path = rig(tmp_path); c = catalog(tmp_path)
    close(store, 1, 100)
    ctx = mp.get_context('fork'); q = ctx.Queue()
    p = ctx.Process(target=crash_worker, args=(revisions.path, str(tmp_path / 'witness'), str(path), str(c.directory), q))
    p.start(); assert q.get(timeout=10) == 'effect-entered'; p.join(15); assert p.exitcode == 23
    seat = FakeSeat()
    d = Dispatcher(AdmissionStore(revisions, tmp_path / 'witness'), c, seat_adapter=seat)
    assert d.recover() == 1
    assert store.close(ident(1))['dispatch_outcome'] == 'unknown'
    with pytest.raises(AdmissionError): d.dispatch(ident(1))
    assert not seat.sent


def blocking_dispatch_worker(db, witness, policy, catalog_path, entered, release):
    r = RevisionStore(db, 'test', timeout=15)
    s = AdmissionStore(r, witness, policy=SourcePolicy('test', policy), sound_available=lambda *_: True)
    class BlockingSeat(FakeSeat):
        def send(self, target, data, media_type, speech, urgency):
            entered.set()
            assert release.wait(10)
            return 'accepted'
    Dispatcher(s, Catalog(catalog_path), seat_adapter=BlockingSeat()).dispatch(ident(1))


def recovery_worker(db, witness, catalog_path, queue):
    r = RevisionStore(db, 'test', timeout=15)
    d = Dispatcher(AdmissionStore(r, witness), Catalog(catalog_path))
    queue.put(d.recover())


def test_concurrent_recovery_waits_for_live_effect(tmp_path):
    revisions, store, path = rig(tmp_path); c = catalog(tmp_path)
    close(store, 1, 100)
    ctx = mp.get_context('fork'); entered = ctx.Event(); release = ctx.Event(); q = ctx.Queue()
    args = (revisions.path, str(tmp_path / 'witness'), str(path), str(c.directory), entered, release)
    worker = ctx.Process(target=blocking_dispatch_worker, args=args)
    worker.start(); assert entered.wait(10)
    recoverer = ctx.Process(target=recovery_worker, args=(revisions.path, str(tmp_path / 'witness'), str(c.directory), q))
    recoverer.start()
    import queue
    with pytest.raises(queue.Empty): q.get(timeout=0.25)
    release.set(); worker.join(15); recoverer.join(15)
    assert worker.exitcode == recoverer.exitcode == 0
    assert q.get(timeout=2) == 0
    assert store.close(ident(1))['dispatch_evidence'] == 'transport_accepted'


def close_worker(db, witness, policy, n, queue):
    r = RevisionStore(db, 'test', timeout=15)
    s = AdmissionStore(r, witness, policy=SourcePolicy('test', policy), sound_available=lambda *_: True, clock=lambda: 106)
    try: queue.put(s.close(ident(n))['outcome'])
    except Exception as exc: queue.put('error:' + str(exc))


def test_multiprocess_policy_is_serialized(tmp_path):
    revisions, store, path = rig(tmp_path, burst=1, coalesce=0)
    store.admit(body(1), kind='raw', provenance='fixture'); store.admit(body(2), kind='raw', provenance='fixture')
    ctx = mp.get_context('fork'); q = ctx.Queue()
    processes = [ctx.Process(target=close_worker, args=(revisions.path, str(tmp_path / 'witness'), str(path), n, q)) for n in (1,2)]
    for p in processes: p.start()
    for p in processes: p.join(15); assert p.exitcode == 0
    assert sorted(q.get(timeout=2) for _ in processes) == ['burst_limited', 'matched']
