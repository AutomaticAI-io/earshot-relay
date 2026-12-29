import json
import sqlite3

import pytest
from starlette.testclient import TestClient

from earshot_maps.map_api import host_app
from earshot_maps.map_config import open_service
from earshot_maps.map_consent import issue
from earshot_notify.admission import AdmissionStore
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
