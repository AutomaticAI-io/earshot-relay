"""Independent repair boundary probes. Loaded only by the audited strict guard."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import json
from pathlib import Path
import threading
import time

import pytest
from starlette.testclient import TestClient
from earshot_relay.api import create_app
from earshot_relay.cli import main
from earshot_relay.control import ControlError
from earshot_relay.pairing import Pairing, VERSION, encode, fingerprint, proof_bytes
from tests.conftest import TOKEN
from tests.test_pairing import rig, claim, approved


def snapshot(directory):
    result = {}
    for p in sorted(directory.rglob('*')):
        stat = p.lstat()
        result[str(p.relative_to(directory))] = (
            stat.st_mode, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns,
            hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None)
    return result


@pytest.mark.parametrize('action', ['challenge', 'claim', 'redeem'])
def test_unknown_ref_has_no_filesystem_or_sql_write_effect(rig, monkeypatch, action):
    statements = []
    actual_connect = rig.relay.control.connect
    def observed_connect():
        db = actual_connect()
        db.set_trace_callback(statements.append)
        return db
    monkeypatch.setattr(rig.relay.control, 'connect', observed_connect)
    payload = {'version': VERSION, 'session': 'Z' * 43}
    if action == 'claim':
        payload.update(signing_key='A'*43, encryption_key='A'*43, signature='A'*86)
    elif action == 'redeem':
        payload.update(fingerprint='0000-'*7+'0000', signature='A'*86)
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as http:
        before = snapshot(rig.private)
        response = http.post('/v1/pairing/'+action, json=payload)
        after = snapshot(rig.private)
    assert response.status_code == 403
    assert before == after
    assert statements and not any(sql.lstrip().upper().startswith(
        ('BEGIN', 'INSERT', 'UPDATE', 'DELETE', 'CREATE', 'REPLACE', 'DROP', 'ALTER')) for sql in statements)
    assert not rig.writer.writes
    print(action + ': unknown ref =403; bytes/modes/inodes/mtime/ctime/entries unchanged; no write transaction')


@pytest.mark.parametrize('action', ['challenge', 'claim', 'redeem'])
def test_public_precheck_is_not_authority_after_revoke(rig, monkeypatch, action):
    ref, sign, _, transcript = approved(rig)
    original = Pairing.require_session
    revoked = []
    def revoke_after_precheck(pairing, candidate_ref):
        original(pairing, candidate_ref)
        rig.pairing.revoke(TOKEN, 'speaker')
        revoked.append(True)
    monkeypatch.setattr(Pairing, 'require_session', revoke_after_precheck)
    payload = {'version': VERSION, 'session': ref}
    if action == 'claim':
        payload.update(signing_key=transcript['signing_key'], encryption_key=transcript['encryption_key'],
                       signature=encode(sign.sign(proof_bytes('claim', transcript))))
    elif action == 'redeem':
        payload.update(fingerprint=fingerprint(transcript), signature=encode(sign.sign(proof_bytes('redeem', transcript))))
    with TestClient(create_app(rig.relay, mcp=False), base_url=rig.settings.public_url) as http:
        response = http.post('/v1/pairing/'+action, json=payload)
    assert revoked == [True] and response.status_code == 403
    with closing(rig.control.connect()) as db:
        assert db.execute('SELECT COUNT(*) FROM pairing_devices').fetchone()[0] == 0
        row = db.execute('SELECT state,envelope FROM pairing_sessions WHERE ref=?',(ref,)).fetchone()
        assert tuple(row) == ('revoked', None)
    assert not rig.writer.writes
    print(action + ': revoke between read precheck and transaction =403; no enrollment/no envelope/no PUT')


@pytest.mark.parametrize('lock_mode', ['EXCLUSIVE', 'IMMEDIATE'])
def test_known_session_blocked_db_stays_off_loop(rig, monkeypatch, lock_mode):
    ref = rig.pairing.start(TOKEN, 'speaker', ['phone'])['session']
    actual_connect = rig.relay.control.connect
    entered = threading.Event()
    threads = []
    def observed_connect():
        threads.append(threading.current_thread().name)
        db = actual_connect()
        entered.set()
        return db
    monkeypatch.setattr(rig.relay.control, 'connect', observed_connect)
    with TestClient(create_app(rig.relay,mcp=False), base_url=rig.settings.public_url) as http:
        with closing(rig.control.connect()) as lock:
            lock.execute('BEGIN '+lock_mode)
            with ThreadPoolExecutor(max_workers=2) as pool:
                request = pool.submit(http.post, '/v1/pairing/challenge', json={'version':VERSION,'session':ref})
                try:
                    assert entered.wait(2)
                    start = time.monotonic()
                    health = pool.submit(http.get, '/healthz').result(timeout=.2)
                    elapsed = time.monotonic()-start
                    assert health.status_code == 200
                    assert not request.done()
                finally:
                    lock.rollback()
                assert request.result(timeout=3).status_code == 200
    assert threads and all(t.startswith('AnyIO worker thread') for t in threads)
    print(f'{lock_mode}: known-session challenge blocked until release; health={elapsed:.4f}s; recovers 200')


@pytest.mark.parametrize('name', ['agent-kit.json','examples.json'])
@pytest.mark.parametrize('body', [
    b'{"deep":'+b'['*16000+b'0'+b']'*16000+b'}',
    b'{"deep":'+b'{"x":'*64+b'0'+b'}'*64+b'}',
    b'\xff\xfe\x00', b'{"number":'+b'9'*20000+b'}'])
def test_json_refusal_preserves_all_file_metadata(tmp_path, capsys, name, body):
    kit = tmp_path/'kit'
    skills = tmp_path/'skills'
    skills.mkdir()
    args = ['agent-kit','generate','--endpoint','https://relay.example.invalid',
            '--workspace','home','--channel','phone','--normal-channel','phone','--output',str(kit)]
    assert main(args) == 0
    capsys.readouterr()
    (kit/name).write_bytes(body)
    if name == 'examples.json':
        manifest = json.loads((kit/'agent-kit.json').read_text())
        manifest['sha256'][name] = hashlib.sha256(body).hexdigest()
        (kit/'agent-kit.json').write_text(json.dumps(manifest))
    before = snapshot(tmp_path)
    for command in (['agent-kit','inspect','--kit',str(kit)],
                    ['agent-kit','install','--kit',str(kit),'--skills-dir',str(skills)]):
        assert main(command) == 1
        captured = capsys.readouterr()
        assert captured.out == ''
        assert captured.err == 'earshot-relay: agent kit operation refused; check arguments, provenance, and unchanged local files\n'
        assert snapshot(tmp_path) == before
    print(f'{name} body={len(body)}: parser/depth refusal normalized; all metadata and bytes unchanged')
