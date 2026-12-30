"""In-memory authority, writer and journal; no network or audio output."""
from dataclasses import replace
import json
import threading

import pytest
from earshot_notify.admission import AdmissionError, AdmissionStore
from earshot_notify.catalog import Catalog
from earshot_notify.dispatch import Dispatcher, Target
from earshot_notify.mapped_object import Binding, Route
from test_admission_store import Allow, body, ident, setup


class Authority:
    def __init__(self, *, public=False):
        self.lock = threading.Lock()
        self.epoch = 1
        self.allowed = True
        self.eligible = True
        self.exclusive = True
        self.public = public
        self.objects = []
        self.before_effect = None
        self.inside_effect = None
        self.lose_ack = False

    def prepare(self, action, route):
        with self.lock:
            return Binding('fixture-destination', str(self.epoch), route,
                           'alarm' if route is Route.ALARM_OBJECT else 'phone',
                           self.public, self.exclusive)

    def revoke(self):
        with self.lock:
            self.allowed = False
            self.epoch += 1

    def effect(self, envelope):
        if self.before_effect:
            self.before_effect()
        with self.lock:
            b = envelope.binding
            if (not self.allowed or not self.eligible or not self.exclusive or
                    b.identity != 'fixture-destination' or b.revision != str(self.epoch) or
                    b.public != self.public or b.exclusive is not True or
                    b.channel != ('alarm' if b.route is Route.ALARM_OBJECT else 'phone')):
                return 'refused'
            if self.inside_effect:
                self.inside_effect()
            self.objects.append(envelope)
            if self.lose_ack:
                raise TimeoutError('unknown')
            return 'accepted'


def rig(tmp_path, urgency='alarm', speech='none'):
    revisions, store = setup(tmp_path, policy=Allow())
    rule = {'id': 'r', 'match': {'type': 'example.done'}, 'action': {
        'sound_id': 'chime', 'speech': speech, 'urgency': urgency, 'delivery': {'policy': 'seat'}}}
    changes = json.dumps([{'id': 'c', 'operation': 'put_rule', 'target': 'r', 'value': rule}], separators=(',', ':'))
    intent = json.dumps({'operation':'propose', 'base_revision':1, 'changes_json':changes, 'author':'a', 'reason':'r'})
    revisions.reserve('proposal', intent)
    revisions.propose('proposal', 1, changes, 'a', 'r')
    intent = json.dumps({'operation':'approve', 'base_revision':1, 'proposal_revision':2,
                         'approved_change_ids':['c'], 'author':'a', 'reason':'r'})
    revisions.reserve('approval', intent)
    revisions.approve('approval', 1, 2, ['c'], 'a', 'r')
    store.admit(body(1), kind='raw', provenance='fixture')
    store.clock = lambda: 106
    assert store.close(ident(1))['outcome'] == 'matched'
    return revisions, store, Catalog(tmp_path / 'catalog'), rule['action']


@pytest.mark.parametrize('urgency,channel,route', [('normal', 'phone', Route.NORMAL_OBJECT),
                                                    ('alarm', 'alarm', Route.ALARM_OBJECT)])
def test_journaled_single_object_and_exact_binding(tmp_path, urgency, channel, route):
    _, store, catalog, action = rig(tmp_path, urgency)
    authority = Authority()
    result = Dispatcher(store, catalog, mapped_capability=authority).dispatch(ident(1))
    assert result['dispatch_outcome'] == 'completed'
    assert len(authority.objects) == 1
    e = authority.objects[0]
    asset = catalog.preview('chime')
    assert json.loads(e.action_json) == action
    assert (e.binding.route, e.urgency, e.speech_policy, e.speech) == (route, urgency, 'none', None)
    assert (e.sound_id, e.data, e.digest, e.media_type) == ('chime', asset.data, asset.digest, 'audio/wav')
    assert e.key.startswith(channel + '/') and e.key.endswith('.wav')
    with pytest.raises(AdmissionError):
        Dispatcher(store, catalog, mapped_capability=authority).dispatch(ident(1))
    assert len(authority.objects) == 1


@pytest.mark.parametrize('change', ['revoked', 'changed', 'ineligible', 'nonexclusive', 'authority', 'wrong_route'])
def test_refusals_have_zero_writes(tmp_path, change):
    _, store, catalog, _ = rig(tmp_path)
    authority = Authority()
    if change == 'nonexclusive': authority.exclusive = False
    if change == 'authority': authority.allowed = False
    if change == 'ineligible': authority.eligible = False
    if change == 'revoked': authority.before_effect = authority.revoke
    if change == 'changed': authority.before_effect = lambda: setattr(authority, 'epoch', 2)
    if change == 'wrong_route':
        original = authority.prepare
        authority.prepare = lambda a, r: replace(original(a, r), route=Route.NORMAL_OBJECT)
    result = Dispatcher(store, catalog, mapped_capability=authority).dispatch(ident(1))
    assert result['dispatch_outcome'] == 'failed'
    assert authority.objects == []


def test_privacy_and_unavailable_speech_refused(tmp_path):
    _, store, catalog, _ = rig(tmp_path, speech='title')
    public = Authority(public=True)
    result = Dispatcher(store, catalog, mapped_capability=public).dispatch(ident(1))
    assert result['dispatch_evidence'] == 'privacy_refused' and not public.objects
    action = {'sound_id': 'chime', 'urgency': 'alarm', 'speech': 'title'}
    assert Dispatcher(store, catalog, mapped_capability=public, allow_public_speech=True).preview(action, 'text') == ('failed', 'adapter_refused')
    assert not public.objects


def test_revocation_waits_for_write_inside_same_fence(tmp_path):
    _, store, catalog, _ = rig(tmp_path)
    authority = Authority()
    entered, release, revoke_started, revoke_done = (threading.Event() for _ in range(4))
    def inside():
        entered.set()
        assert release.wait(5)
    authority.inside_effect = inside
    results = []
    worker = threading.Thread(target=lambda: results.append(Dispatcher(store, catalog, mapped_capability=authority).dispatch(ident(1))))
    worker.start()
    assert entered.wait(5)
    def revoke():
        revoke_started.set()
        authority.revoke()
        revoke_done.set()
    revoker = threading.Thread(target=revoke)
    revoker.start()
    assert revoke_started.wait(5)
    assert not revoke_done.wait(.1)
    release.set()
    worker.join(5); revoker.join(5)
    assert not worker.is_alive() and not revoker.is_alive()
    assert results[0]['dispatch_outcome'] == 'completed' and len(authority.objects) == 1
    assert revoke_done.is_set()
    action = {'sound_id': 'chime', 'speech': 'none', 'urgency': 'alarm'}
    assert Dispatcher(store, catalog, mapped_capability=authority).preview(action)[0] == 'failed'
    assert len(authority.objects) == 1


@pytest.mark.parametrize('mutation,expected', [('missing', 'sound_unavailable'), ('digest', 'sound_invalid'), ('error', 'sound_unknown')])
def test_bad_catalog_never_reaches_capability(tmp_path, mutation, expected):
    _, store, catalog, _ = rig(tmp_path)
    authority = Authority()
    if mutation == 'missing':
        with catalog._connect() as db: db.execute("delete from sounds where id='chime'")
    elif mutation == 'digest':
        with catalog._connect() as db: db.execute("update sounds set digest='bad' where id='chime'")
    else:
        catalog.preview = lambda sound: (_ for _ in ()).throw(OSError('fixture'))
    result = Dispatcher(store, catalog, mapped_capability=authority).dispatch(ident(1))
    assert result['dispatch_evidence'] == expected
    assert not authority.objects


def test_no_capability_or_false_capability_never_writes(tmp_path):
    _, store, catalog, _ = rig(tmp_path)
    action = {'sound_id': 'chime', 'speech': 'none', 'urgency': 'alarm'}
    assert Dispatcher(store, catalog).preview(action) == ('failed', 'seat_unavailable')
    assert Dispatcher(store, catalog, mapped_capability=False).preview(action) == ('failed', 'target_refused')


def test_lost_ack_is_terminal_unknown_after_restart(tmp_path):
    revisions, store, catalog, _ = rig(tmp_path)
    authority = Authority(); authority.lose_ack = True
    assert Dispatcher(store, catalog, mapped_capability=authority).dispatch(ident(1))['dispatch_outcome'] == 'unknown'
    reopened = AdmissionStore(revisions, tmp_path / 'witness', policy=Allow(), sound_available=lambda *_: True)
    d = Dispatcher(reopened, catalog, mapped_capability=authority)
    assert d.recover() == 0
    assert reopened.close(ident(1))['dispatch_outcome'] == 'unknown'
    with pytest.raises(AdmissionError): d.dispatch(ident(1))
    assert len(authority.objects) == 1


def test_static_alarm_flag_never_enables_legacy_path(tmp_path):
    _, store, catalog, _ = rig(tmp_path)
    class Seat:
        def prepare(self, action): return Target(True, False, True)
        def send(self, *args): raise AssertionError('unexpected effect')
    assert Dispatcher(store, catalog, seat_adapter=Seat()).dispatch(ident(1))['dispatch_outcome'] == 'failed'
