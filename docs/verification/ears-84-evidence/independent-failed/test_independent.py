"""Reviewer-owned real-boundary probes; no provider runtime or operational calls."""
import ast
from contextlib import closing
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519, x25519
from starlette.testclient import TestClient

from earshot_relay.agent_kit import SKILL_NAME
from earshot_relay.api import create_app
from earshot_relay.cli import main
from earshot_relay.control import Control, ControlError
from earshot_relay.pairing import (Pairing, VERSION, encode, fingerprint, open_envelope,
                                  proof_bytes, test_proof as device_proof, report_proof)
from tests.conftest import TOKEN, BEACON_TOKEN, base_env
from tests.test_pairing import rig, claim, enrolled, approved

ROOT = Path(__file__).parent / 'tree'


def actual_producer_functions():
    # Execute only exact pure functions from the landed artifact: never import its
    # administration runtime, main, Backend, ctypes, subprocess, or apply.
    path = ROOT / 'tools/provision/minio_setup.py'
    source = path.read_text()
    fixture = (ROOT / 'tests/fixtures/ears65_handoff_contract.py').read_text()
    functions = ('endpoint_url', 'expected_handoffs')
    chosen = []
    for name in functions:
        node = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == name)
        fixture_node = next(n for n in ast.parse(fixture).body if isinstance(n, ast.FunctionDef) and n.name == name)
        assert ast.get_source_segment(source, node) == ast.get_source_segment(fixture, fixture_node)
        chosen.append(node)
    def forbidden(*a, **kw):
        raise AssertionError('provider apply is forbidden in independent review')
    from urllib.parse import urlsplit
    scope = {'urlsplit': urlsplit, 'Refusal': RuntimeError, 'apply': forbidden}
    exec(compile(ast.Module(body=chosen, type_ignores=[]), str(path), 'exec'), scope)
    assert set(scope) == {'urlsplit', 'Refusal', 'apply', '__builtins__', *functions}
    print('ACTUAL PRODUCER ' + hashlib.sha256(path.read_bytes()).hexdigest() + '; 2/2 exact pure functions; no runtime imported')
    return scope


def owner_cli(args):
    rd, wr = os.pipe()
    try:
        os.write(wr, (TOKEN + '\n').encode())
    finally:
        os.close(wr)
    try:
        return main(['admin', *args, '--owner-fd', str(rd)])
    finally:
        os.close(rd)


@pytest.mark.parametrize('endpoint', ['https://storage.example.invalid:443', 'http://127.0.0.1:80',
                                     'http://[::1]:80', 'https://storage.example.invalid:9443'])
def test_actual_producer_cli_http_redemption(rig, monkeypatch, capsys, endpoint):
    producer = actual_producer_functions()
    endpoint = producer['endpoint_url'](endpoint)
    settings = replace(rig.settings, s3_endpoint=endpoint, control_db=str(rig.private / 'actual.db'))
    contract = json.loads(json.dumps(rig.control.contract))
    contract['workspace']['endpoint'] = endpoint
    pairing = Pairing(Control.initialize(settings.control_db, settings, contract, TOKEN))
    ref, sign, enc, transcript = claim(pairing)
    handoff = producer['expected_handoffs']({'workspace': 'ws', 'bucket': settings.bucket}, endpoint,
               {'identities': {'reader-speaker': {'reader': True, 'channels': ['phone'],
                 'access_key': 'review-reader-key', 'secret_key': 'review-reader-secret'}}})['reader-speaker.json']
    path = rig.private / 'actual-reader.json'
    path.write_text(json.dumps(handoff))
    path.chmod(0o600)
    original = path.read_bytes()
    for k, v in base_env(endpoint, str(settings.data_dir), EARSHOT_RELAY_CHANNELS='phone,other,alarm',
                        EARSHOT_RELAY_CONTROL_DB=str(settings.control_db), EARSHOT_RELAY_PUBLIC_URL=settings.public_url).items():
        monkeypatch.setenv(k, v)
    capsys.readouterr()
    assert owner_cli(['pair-approve', '--session='+ref, '--fingerprint', fingerprint(transcript),
                      '--reader-handoff', str(path)]) == 0
    captured = capsys.readouterr()
    assert captured.out == captured.err == ''
    from earshot_relay.service import Relay
    relay = Relay(settings, rig.store, rig.writer)
    with TestClient(create_app(relay, mcp=False), base_url=settings.public_url) as http:
        payload = {'version': VERSION, 'session': ref, 'fingerprint': fingerprint(transcript),
                   'signature': encode(sign.sign(proof_bytes('redeem', transcript)))}
        response = http.post('/v1/pairing/redeem', json=payload)
        assert response.status_code == 200
        assert response.headers['cache-control'] == 'no-store'
        decrypted = open_envelope(enc, transcript, response.json())
        assert decrypted == {'reader': handoff, 'enrollment': ref, 'test_protocol': 'speaker-test.v1'}
        assert http.post('/v1/pairing/redeem', json=payload).status_code == 403
    assert path.read_bytes() == original
    for db_file in rig.private.glob('actual.db*'):
        assert b'review-reader-secret' not in db_file.read_bytes()
        assert b'review-reader-key' not in db_file.read_bytes()
    assert not rig.writer.writes
    print(endpoint + ': owner CLI=0; HTTP redemption=200; exact reader decrypted; replay=403; no plaintext DB/writes')


def test_no_bearer_or_wrong_signer_can_spend_one_shot(rig):
    ref, sign, _, _ = enrolled(rig)
    request_id = 'e' * 32
    fields = {'version':'speaker-test.v1', 'device':'speaker', 'enrollment':ref, 'request_id':request_id}
    thief = ed25519.Ed25519PrivateKey.generate()
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as http:
        for bearer in (TOKEN, BEACON_TOKEN, rig.value['access_key'], rig.value['secret_key'], ref):
            response = http.post('/v1/speaker-test/send', json={**fields, 'signature': 'not-a-proof'},
                                 headers={'Authorization':'Bearer '+bearer})
            assert response.status_code == 403
        for bearer in (rig.value['access_key'], rig.value['secret_key'], ref):
            assert http.post('/v1/messages', json={'text':'unauthorized'},
                             headers={'Authorization':'Bearer '+bearer}).status_code == 401
        assert http.post('/v1/speaker-test/send', json={**fields, 'signature':
            encode(thief.sign(device_proof('send','speaker',ref,request_id)))}).status_code == 403
        assert not rig.writer.writes
        response = http.post('/v1/speaker-test/send', json={**fields, 'signature':
            encode(sign.sign(device_proof('send','speaker',ref,request_id)))})
        assert response.status_code == 200 and response.json()['state'] == 'stored'
        assert len(rig.writer.writes) == 1
    print('Owner/beacon/reader/session bearers and wrong signer cannot spend test; legitimate signer writes once')


def test_http_redemption_update_failure_rolls_back_enrollment(rig):
    ref, sign, enc, transcript = approved(rig)
    with closing(rig.control.connect()) as db:
        db.execute("CREATE TRIGGER refuse_consume BEFORE UPDATE OF state ON pairing_sessions WHEN NEW.state='consumed' BEGIN SELECT RAISE(ABORT,'fixture'); END")
    payload = {'version': VERSION, 'session': ref, 'fingerprint': fingerprint(transcript),
               'signature': encode(sign.sign(proof_bytes('redeem', transcript)))}
    with TestClient(create_app(rig.relay,mcp=False),base_url=rig.settings.public_url) as http:
        assert http.post('/v1/pairing/redeem',json=payload).status_code == 403
        with closing(rig.control.connect()) as db:
            assert db.execute('SELECT COUNT(*) FROM pairing_devices').fetchone()[0] == 0
            row = db.execute('SELECT state,envelope FROM pairing_sessions WHERE ref=?',(ref,)).fetchone()
            assert row['state'] == 'approved' and row['envelope']
            db.execute('DROP TRIGGER refuse_consume')
        response = http.post('/v1/pairing/redeem',json=payload)
        assert response.status_code == 200
        assert open_envelope(enc, transcript, response.json())['reader'] == rig.value
        assert http.post('/v1/pairing/redeem',json=payload).status_code == 403
    print('Redemption commit failure: 403, no device, approved retained; subsequent consumption once only')


def test_http_post_put_state_failure_never_redispatches(rig):
    ref, sign, _, _ = enrolled(rig)
    request_id = 'f' * 32
    payload = {'version':'speaker-test.v1', 'device':'speaker', 'enrollment':ref, 'request_id':request_id,
               'signature':encode(sign.sign(device_proof('send','speaker',ref,request_id)))}
    with closing(rig.control.connect()) as db:
        db.execute("CREATE TRIGGER refuse_stored BEFORE UPDATE OF state ON pairing_tests WHEN NEW.state='stored' BEGIN SELECT RAISE(ABORT,'fixture'); END")
    with TestClient(create_app(rig.relay,mcp=False),base_url=rig.settings.public_url) as http:
        assert http.post('/v1/speaker-test/send',json=payload).status_code == 403
        assert len(rig.writer.writes) == 1
        with closing(rig.control.connect()) as db:
            db.execute('DROP TRIGGER refuse_stored')
        response = http.post('/v1/speaker-test/send',json=payload)
        assert response.status_code == 200 and response.json()['state'] == 'attempted'
        assert response.json()['status'] == 'unknown' and len(rig.writer.writes) == 1
        rig.pairing.revoke(TOKEN,'speaker')
        assert http.post('/v1/speaker-test/send',json=payload).status_code == 403
    print('After-PUT SQLite failure: generic403; retry attempted/unknown; writer calls1; revoke still refuses')


def test_expiry_before_handoff_read_and_pending_revocation(rig, monkeypatch):
    now = [10000.0]
    rig.pairing.clock = lambda: now[0]
    ref, sign, _, transcript = claim(rig.pairing)
    now[0] = transcript['expires_at']
    def forbidden(*a, **kw):
        raise AssertionError('expired approval must not read reader handoff')
    monkeypatch.setattr('earshot_relay.pairing.read_handoff', forbidden)
    with pytest.raises(ControlError):
        rig.pairing.approve(TOKEN,ref,fingerprint(transcript),rig.handoff)
    now[0] = 20000.0
    new_ref = rig.pairing.start(TOKEN,'speaker',['phone'])['session']
    rig.pairing.revoke(TOKEN,'speaker')
    restarted = Pairing(Control(rig.settings.control_db,rig.settings),clock=lambda:20000.0)
    for candidate_ref in (ref,new_ref):
        with pytest.raises(ControlError):
            restarted.discover(candidate_ref)
    assert not rig.writer.writes
    print('Expiry checked before handoff read; pending revoke persisted on reopened control')


def test_agent_kit_deep_manifest_is_normalized_refusal(tmp_path,capsys):
    kit = tmp_path/'deep-kit'
    kit.mkdir()
    (kit/'SKILL.md').write_text('data')
    (kit/'examples.json').write_text('{}')
    (kit/'agent-kit.json').write_text('['*16000+'0'+']'*16000)
    # The artifact is only 32001 bytes, well below the accepted per-file cap.
    assert main(['agent-kit','inspect','--kit',str(kit)]) == 1
    assert capsys.readouterr().out == ''


def test_test_send_selects_documented_first_channel_name(rig):
    # Explicit documented order: lexicographically sorted normal channel names.
    contract = json.loads(json.dumps(rig.control.contract))
    contract['channels'] = [{'id':'aa','name':'phone','workspace_id':'ws'},
                            {'id':'zz','name':'other','workspace_id':'ws'}]
    settings = replace(rig.settings,control_db=str(rig.private/'order.db'))
    control = Control.initialize(settings.control_db,settings,contract,TOKEN)
    pairing = Pairing(control)
    ref = pairing.start(TOKEN,'speaker',['aa','zz'])['session']
    sign, enc = ed25519.Ed25519PrivateKey.generate(), x25519.X25519PrivateKey.generate()
    transcript = dict(pairing.discover(ref),signing_key=encode(sign.public_key().public_bytes_raw()),
                      encryption_key=encode(enc.public_key().public_bytes_raw()))
    pairing.claim(ref,transcript['signing_key'],transcript['encryption_key'],
                  encode(sign.sign(proof_bytes('claim',transcript))))
    rig.handoff.write_text(json.dumps(dict(rig.value,channels=['phone','other'])))
    pairing.approve(TOKEN,ref,fingerprint(transcript),rig.handoff)
    pairing.redeem(ref,fingerprint(transcript),encode(sign.sign(proof_bytes('redeem',transcript))))
    from earshot_relay.service import Relay
    relay = Relay(settings,rig.store,rig.writer)
    request_id = '1'*32
    payload = {'version':'speaker-test.v1','device':'speaker','enrollment':ref,'request_id':request_id,
               'signature':encode(sign.sign(device_proof('send','speaker',ref,request_id)))}
    with TestClient(create_app(relay,mcp=False),base_url=settings.public_url) as http:
        response = http.post('/v1/speaker-test/send',json=payload)
        assert response.status_code == 200 and response.json()['state']=='stored'
    assert len(rig.writer.writes)==1
    actual_key = rig.writer.writes[0][0]
    print('CHANNEL_ORDER actual='+actual_key+'; documented first channel name=other; IDs aa=phone zz=other')
    assert actual_key.startswith('other/'), 'one-shot test wrote to ID-first rather than documented name-first channel'
