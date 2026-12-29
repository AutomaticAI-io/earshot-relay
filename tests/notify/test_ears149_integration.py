import io
import json
import sqlite3
import sys
import types
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from earshot_maps.map_api import host_app
from earshot_maps.map_config import open_service
from earshot_maps.map_consent import issue
from earshot_notify.admission import AdmissionStore
from earshot_notify.catalog import Catalog, CatalogUnresolvedError
from earshot_notify.event_config import open_events
from earshot_notify.dispatch import Dispatcher
from earshot_notify.journal import occurrence
from earshot_relay.api import create_app
from tests.notify.test_admission_store import Allow, body, ident
from tests.notify.test_dispatch_policy import FakeSeat, catalog
from tests.notify.test_map_entrances import configured, headers, path, submit, WRITER, READER


def rig(tmp_path):
    c = catalog(tmp_path)
    service, key, db = configured(tmp_path, 'test', sound_available=lambda installation, sound: installation == 'test' and c.sound_available(sound))
    config_path = tmp_path / 'map.json'
    data = json.loads(config_path.read_text())
    data['principals'][0]['operations'].append('journal')
    config_path.write_text(json.dumps(data))
    service = open_service(str(config_path), {'EARSHOT_MAP_TOKEN_AGENT': WRITER, 'EARSHOT_MAP_TOKEN_READER': READER})
    policy_path = tmp_path / 'policy.json'
    policy_path.write_text(json.dumps({'version': 'notification-policy.v1', 'installation': 'test',
        'sources': {'urn:test': {'enabled': True, 'burst': 10, 'window_seconds': 60, 'coalesce_seconds': 0}}}))
    event_config = tmp_path / 'events.json'
    event_config.write_text(json.dumps({'installation': 'test', 'database': str(db),
        'witness': str(tmp_path / 'witness'), 'grants': {}, 'policy': str(policy_path), 'catalog': str(c.directory)}))
    events = open_events(event_config, revisions=service.store, initialize=True)
    events.store.clock = lambda: 100
    return service, key, c, events


def approve_rule(client, key, sound='ding'):
    change = {'id': 'c', 'operation': 'put_rule', 'target': 'r', 'value': {
        'id': 'r', 'match': {'type': 'example.done'},
        'action': {'sound_id': sound, 'speech': 'none', 'urgency': 'normal'}}}
    proposal = {'base_revision': 1, 'changes_json': json.dumps([change]), 'author': 'agent', 'reason': 'draft'}
    assert submit(client, 'test', WRITER, 'p', 'propose', proposal).json()['revision'] == 2
    intent = {'base_revision': 1, 'proposal_revision': 2, 'approved_change_ids': ['c'], 'author': 'agent', 'reason': 'approve'}
    binding = {'operation': 'approve', 'submission_id': 'a', 'base_revision': 1,
               'proposal_revision': 2, 'approved_change_ids': ['c']}
    return submit(client, 'test', WRITER, 'a', 'approve', intent, issue(key, 'test', 'main', binding)).json()


@pytest.mark.parametrize('kind', ['host', 'relay'])
def test_authenticated_door_scope_no_leak_restart_and_map_pin(tmp_path, make_relay, kind):
    service, key, c, events = rig(tmp_path)
    app = host_app(service, events) if kind == 'host' else create_app(make_relay(), mcp=False, map_service=service, event_service=events)
    url = path('test') + '/occurrences/' + ident(1)
    with TestClient(app) as client:
        assert approve_rule(client, key)['revision'] == 3
        events.store.admit(body(1, title='never-project-this'), kind='raw', provenance='private provenance')
        # Actual map service approval commits after admission; this occurrence stays pinned to revision 3.
        binding = {'operation': 'undo', 'submission_id': 'undo', 'base_revision': 3, 'restores_revision': 1}
        intent = {'base_revision': 3, 'restores_revision': 1, 'author': 'agent', 'reason': 'restore'}
        assert submit(client, 'test', WRITER, 'undo', 'undo', intent, issue(key, 'test', 'main', binding)).json()['revision'] == 4
        events.store.clock = lambda: 106
        assert events.store.close(ident(1))['outcome'] == 'matched'
        events.store = AdmissionStore(service.store, tmp_path / 'witness', policy=Allow(), sound_available=lambda i, s: c.sound_available(s))
        seat = FakeSeat()
        assert Dispatcher(events.store, c, seat_adapter=seat).dispatch(ident(1))['dispatch_outcome'] == 'completed'
        r = client.get(url, headers=headers(WRITER))
        assert r.status_code == 200 and r.headers['cache-control'] == 'no-store'
        assert r.json()['revision'] == 3 and r.json()['delivery']['evidence'] == 'transport_accepted'
        assert r.json()['delivery']['device_identity'] == r.json()['delivery']['device_outcome'] == 'unknown'
        assert 'never-project-this' not in r.text and 'private provenance' not in r.text
        assert client.get(url, headers=headers(READER)).status_code == 403
        assert client.get(url, headers=headers('wrong')).status_code == 403
        assert client.get(url.replace('/test/', '/other/'), headers=headers(WRITER)).status_code == 403
        assert client.get(url.replace(ident(1), ident(2)), headers=headers(WRITER)).status_code == 404
        assert client.get(url.replace(ident(1), 'invalid'), headers=headers(WRITER)).status_code == 400
        schema = app.openapi()
        assert schema['paths']['/v1/maps/{installation}/{map_name}/occurrences/{occurrence_id}']['get']['security']
        (tmp_path / 'witness').rename(tmp_path / 'missing-witness')
        try:
            assert client.get(url, headers=headers(WRITER)).status_code == 503
        finally:
            (tmp_path / 'missing-witness').rename(tmp_path / 'witness')


@pytest.mark.parametrize('mutation,evidence', [('deleted','sound_unavailable'), ('corrupt','sound_invalid'), ('unavailable','sound_unknown')])
def test_real_catalog_rechecked_after_map_service_approval_and_restart(tmp_path, mutation, evidence):
    service, key, c, events = rig(tmp_path)
    with TestClient(host_app(service, events)) as client:
        assert approve_rule(client, key)['status'] == 'applied'
        events.store.admit(body(1), kind='raw', provenance='fixture')
        events.store.clock = lambda: 106
        assert events.store.close(ident(1))['outcome'] == 'matched'
        if mutation == 'unavailable':
            c.path.unlink()
        else:
            with sqlite3.connect(c.path) as db:
                if mutation == 'deleted': db.execute("DELETE FROM sounds WHERE id='ding'")
                else: db.execute("UPDATE sounds SET payload=? WHERE id='ding'", (b'invalid',))
        events.store = AdmissionStore(service.store, tmp_path / 'witness')
        seat = FakeSeat()
        result = Dispatcher(events.store, c, seat_adapter=seat).dispatch(ident(1))
        assert result['dispatch_evidence'] == evidence and not seat.sent
        projected = client.get(path('test') + '/occurrences/' + ident(1), headers=headers(WRITER))
        assert projected.json()['delivery']['evidence'] == evidence
        assert projected.json()['delivery']['state'] == 'failed'


@pytest.mark.parametrize('mutation,evidence', [('deleted', 'sound_unavailable'), ('corrupt', 'sound_invalid'), ('unavailable', 'sound_unavailable')])
def test_seeded_starter_rechecked_after_actual_event_restart(tmp_path, monkeypatch, mutation, evidence):
    service, key, c, events = rig(tmp_path)
    with TestClient(host_app(service, events)) as client:
        assert approve_rule(client, key, sound='chime')['status'] == 'applied'
        events.store.admit(body(1), kind='raw', provenance='fixture')
        events.store.clock = lambda: 106
        assert events.store.close(ident(1))['outcome'] == 'matched'
        if mutation == 'deleted':
            with sqlite3.connect(c.path) as db:
                db.execute("DELETE FROM sounds WHERE id='chime'")
        elif mutation == 'corrupt':
            with sqlite3.connect(c.path) as db:
                db.execute("UPDATE sounds SET digest=? WHERE id='chime'", ('0' * 64,))
        else:
            from earshot_notify import catalog as module
            real_files = module.resources.files
            class MissingAsset:
                def joinpath(self, *args): return self
                def open(self, *args): raise FileNotFoundError()
            monkeypatch.setattr(module.resources, 'files', lambda package: MissingAsset())
        restarted = open_events(tmp_path / 'events.json', revisions=service.store)
        seat = FakeSeat()
        result = Dispatcher(restarted.store, restarted.catalog, seat_adapter=seat).dispatch(ident(1))
        assert result['dispatch_evidence'] == evidence and not seat.sent
        assert occurrence(restarted.store, ident(1))['delivery']['evidence'] == evidence
        if mutation == 'unavailable':
            monkeypatch.setattr(module.resources, 'files', real_files)


@pytest.fixture
def prior_catalog():
    # Exact file from 80cf85f, git blob bd995ae1ba89b8da7846290dbb309eb51b3f413f.
    source = (Path(__file__).parent / 'fixtures' / 'ears149_prior_catalog.py.txt').read_bytes()
    module = types.ModuleType('earshot_notify.ears149_prior_catalog')
    module.__package__ = 'earshot_notify'
    sys.modules[module.__name__] = module
    try:
        exec(compile(source, 'prior-catalog.py', 'exec'), module.__dict__)
        yield module
    finally:
        del sys.modules[module.__name__]


@pytest.mark.parametrize('damaged', [False, True])
def test_pre_marker_collision_pinned_restart_binding_continuity(tmp_path, prior_catalog, damaged):
    c = prior_catalog.Catalog(tmp_path / 'catalog')
    replacement = c.preview('chime').data
    with sqlite3.connect(c.path) as db:
        db.execute("DELETE FROM starter_bindings WHERE asset_id='school-bell-v2'")
        db.execute("DELETE FROM sounds WHERE id='school-bell-v2'")
    c.upload('school-bell-v2', 'occupied', io.BytesIO(replacement), 'audio/wav')
    c.upload('school-bell-v2-1', 'occupied fallback', io.BytesIO(replacement), 'audio/wav')
    c = prior_catalog.Catalog(c.directory)
    sound = 'school-bell-v2-2'
    original = c.preview(sound)
    assert original.status == 'available' and original.data != replacement
    service, key, dbpath = configured(tmp_path, 'test')
    map_config = tmp_path / 'map.json'
    conf = json.loads(map_config.read_text())
    conf['principals'][0]['operations'].append('journal')
    map_config.write_text(json.dumps(conf))
    service = open_service(map_config, {'EARSHOT_MAP_TOKEN_AGENT': WRITER, 'EARSHOT_MAP_TOKEN_READER': READER})
    policy = tmp_path / 'policy.json'
    policy.write_text(json.dumps({'version': 'notification-policy.v1', 'installation': 'test',
        'sources': {'urn:test': {'enabled': True, 'burst': 10, 'window_seconds': 60, 'coalesce_seconds': 0}}}))
    config = tmp_path / 'events.json'
    config.write_text(json.dumps({'installation': 'test', 'database': str(dbpath), 'witness': str(tmp_path / 'witness'),
                                  'grants': {}, 'policy': str(policy), 'catalog': str(c.directory)}))
    store = AdmissionStore.initialize(service.store, tmp_path / 'witness', policy=Allow(),
                                      sound_available=lambda _, name: c.sound_available(name), clock=lambda: 100)
    service.store.sound_available = lambda _, name: c.sound_available(name)
    with TestClient(host_app(service)) as client:
        assert approve_rule(client, key, sound=sound)['status'] == 'applied'
    store.admit(body(1), kind='raw', provenance='fixture')
    store.clock = lambda: 106
    assert store.close(ident(1))['outcome'] == 'matched'
    if damaged:
        with sqlite3.connect(c.path) as db:
            db.execute("DELETE FROM starter_bindings WHERE asset_id='school-bell-v2'")
            db.execute('DELETE FROM sounds WHERE id=?', (sound,))
    restarted = open_events(config, revisions=service.store)
    seat = FakeSeat()
    if damaged:
        with pytest.raises(CatalogUnresolvedError):
            restarted.catalog.upload(sound, 'wrong', io.BytesIO(replacement), 'audio/wav')
        assert restarted.catalog.check('school-bell-v2').status == 'unknown'
        assert not service.store.sound_available('test', 'school-bell-v2')
        with TestClient(host_app(service, restarted)) as client:
            change = {'id': 'c2', 'operation': 'put_rule', 'target': 'r2', 'value': {
                'id': 'r2', 'match': {'type': 'other.done'},
                'action': {'sound_id': 'school-bell-v2', 'speech': 'none', 'urgency': 'normal'}}}
            proposed = submit(client, 'test', WRITER, 'p2', 'propose',
                              {'base_revision': 3, 'changes_json': json.dumps([change]), 'author': 'agent', 'reason': 'draft'}).json()
            proposal = proposed['revision']
            intent = {'base_revision': 3, 'proposal_revision': proposal, 'approved_change_ids': ['c2'], 'author': 'agent', 'reason': 'approve'}
            binding = {'operation': 'approve', 'submission_id': 'a2', 'base_revision': 3,
                       'proposal_revision': proposal, 'approved_change_ids': ['c2']}
            response = submit(client, 'test', WRITER, 'a2', 'approve', intent, issue(key, 'test', 'main', binding)).json()
            assert response['status'] == 'not-applied'
        again = open_events(config, revisions=service.store)
        with pytest.raises(CatalogUnresolvedError):
            again.catalog.upload('arbitrary-new-id', 'wrong', io.BytesIO(replacement), 'audio/wav')
        result = Dispatcher(again.store, again.catalog, seat_adapter=seat).dispatch(ident(1))
        assert result['dispatch_evidence'] == 'sound_unknown' and not seat.sent
    else:
        assert restarted.catalog.preview('school-bell-v2').data == replacement
        assert restarted.catalog.preview('school-bell-v2-1').data == replacement
        assert restarted.catalog.preview(sound).data == original.data
        assert restarted.catalog.upload('legitimate', 'new', io.BytesIO(replacement), 'audio/wav').data == replacement
        with sqlite3.connect(c.path) as db:
            assert db.execute("SELECT sound_id FROM starter_seeds WHERE asset_id='school-bell-v2'").fetchone() == (sound,)
        result = Dispatcher(restarted.store, restarted.catalog, seat_adapter=seat).dispatch(ident(1))
        assert result['dispatch_outcome'] == 'completed' and len(seat.sent) == 1 and seat.sent[0][0] == original.data


def test_mismatched_event_store_refused_before_projection(tmp_path):
    service, _, _, events = rig(tmp_path)
    other_path = tmp_path / 'other'
    other_path.mkdir()
    _, _, _, other = rig(other_path)
    other.store.admit(body(1), kind='raw', provenance='fixture')
    with TestClient(host_app(service, other)) as client:
        response = client.get(path('test') + '/occurrences/' + ident(1), headers=headers(WRITER))
        assert response.status_code == 503
        assert client.get(path('test') + '/occurrences/' + ident(1), headers=headers(READER)).status_code == 403


def test_map_service_refuses_missing_catalog_asset_activation(tmp_path):
    service, key, _, events = rig(tmp_path)
    with TestClient(host_app(service, events)) as client:
        result = approve_rule(client, key, sound='missing')
        assert result['status'] == 'not-applied'
        assert client.get(path('test') + '/active', headers=headers(WRITER)).json()['revision']['revision'] == 1
