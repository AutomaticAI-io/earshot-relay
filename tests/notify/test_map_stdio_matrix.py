import json
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from earshot_maps.map_api import host_app
from earshot_maps.map_consent import issue
from earshot_relay.api import create_app
from tests.notify.test_map_entrances import configured, _dir, _server, proposal, WRITER
from tests.conftest import TOKEN


@pytest.mark.parametrize('kind', ['host', 'relay'])
def test_stdio_full_mutation_matrix(tmp_path, make_relay, kind):
    installation = 'review-' + kind
    token = WRITER if kind == 'host' else TOKEN
    service, key, _ = configured(_dir(tmp_path, 'map'), installation, writer=token)
    app = host_app(service) if kind == 'host' else create_app(make_relay(), map_service=service)
    server, thread, url = _server(app)
    env = {'PATH': os.environ.get('PATH', ''),
           'PYTHONPATH': str(Path(__file__).resolve().parents[2] / 'src'),
           'TMPDIR': str(tmp_path)}
    if kind == 'host':
        env['EARSHOT_MAP_TOKEN_PROCESS'] = token
        command = [sys.executable, '-m', 'earshot_maps.map_cli', 'mcp', '--url', url,
                   '--token-env', 'EARSHOT_MAP_TOKEN_PROCESS']
    else:
        env.update(EARSHOT_MAP_CONFIG=str(tmp_path / 'map' / 'map.json'),
                   EARSHOT_API_URL=url, EARSHOT_API_TOKEN=token)
        command = [sys.executable, '-m', 'earshot_relay', 'mcp']
    proc = subprocess.Popen(command, env=env, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    lines = queue.Queue()
    threading.Thread(target=lambda: [lines.put(line) for line in proc.stdout], daemon=True).start()
    next_id = 0

    def request(method, params):
        nonlocal next_id
        next_id += 1
        proc.stdin.write(json.dumps({'jsonrpc': '2.0', 'id': next_id,
                                     'method': method, 'params': params}) + '\n')
        proc.stdin.flush()
        return json.loads(lines.get(timeout=15))

    def tool(name, **kwargs):
        args = {'installation': installation, 'map_name': 'main', **kwargs}
        result = request('tools/call', {'name': 'map_' + name, 'arguments': args})['result']
        assert not result['isError'], result
        return json.loads(result['content'][0]['text'])

    def submit(sid, operation, intent, proof=None):
        return tool('submit', submission_id=sid, operation=operation, intent=intent, proof=proof)

    try:
        request('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {},
                               'clientInfo': {'name': 'review', 'version': '0'}})
        assert tool('active')['revision']['revision'] == 1
        assert submit('p1', 'propose', proposal())['revision'] == 2
        assert tool('active')['revision']['revision'] == 1
        assert tool('history')['active_revision'] == 1
        approved = {'base_revision': 1, 'proposal_revision': 2,
                    'approved_change_ids': ['first'], 'author': 'review', 'reason': 'subset'}
        binding = {'operation': 'approve', 'submission_id': 'a1', 'base_revision': 1,
                   'proposal_revision': 2, 'approved_change_ids': ['first']}
        assert submit('a1', 'approve', approved,
                      issue(key, installation, 'main', binding))['revision'] == 3
        assert tool('reconcile', submission_id='a1')['status'] == 'applied'
        active = tool('active')['revision']
        assert [r['id'] for r in active['rules']] == ['build']
        assert active['source_defaults'] == []
        deletion = {'base_revision': 3, 'changes_json': json.dumps([
            {'id': 'delete', 'operation': 'delete_rule', 'target': 'build', 'value': None}]),
            'author': 'review', 'reason': 'delete'}
        assert submit('p2', 'propose', deletion)['revision'] == 4
        assert submit('r2', 'reject', {'proposal_revision': 4, 'author': 'review',
                                      'reason': 'reject'})['revision'] == 5
        assert tool('active')['revision']['revision'] == 3
        undo = {'base_revision': 3, 'restores_revision': 1, 'author': 'review',
                'reason': 'undo'}
        undo_binding = {'operation': 'undo', 'submission_id': 'u', 'base_revision': 3,
                        'restores_revision': 1}
        assert submit('u', 'undo', undo,
                      issue(key, installation, 'main', undo_binding))['revision'] == 6
        assert tool('active')['revision']['rules'] == []
        default_change = proposal()
        default_change['base_revision'] = 6
        default_change['changes_json'] = json.dumps(json.loads(default_change['changes_json'])[1:])
        assert submit('p3', 'propose', default_change)['revision'] == 7
        approve_default = {'base_revision': 6, 'proposal_revision': 7,
                           'approved_change_ids': ['second'], 'author': 'review', 'reason': 'default'}
        binding = {'operation': 'approve', 'submission_id': 'a3', 'base_revision': 6,
                   'proposal_revision': 7, 'approved_change_ids': ['second']}
        assert submit('a3', 'approve', approve_default,
                      issue(key, installation, 'main', binding))['revision'] == 8
        assert [d['source'] for d in tool('active')['revision']['source_defaults']] == ['urn:example']
        remove_default = {'base_revision': 8, 'changes_json': json.dumps([
            {'id': 'remove', 'operation': 'delete_default', 'target': 'urn:example', 'value': None}]),
            'author': 'review', 'reason': 'remove'}
        assert submit('p4', 'propose', remove_default)['revision'] == 9
        binding = {'operation': 'approve', 'submission_id': 'a4', 'base_revision': 8,
                   'proposal_revision': 9, 'approved_change_ids': ['remove']}
        assert submit('a4', 'approve', {'base_revision': 8, 'proposal_revision': 9,
            'approved_change_ids': ['remove'], 'author': 'review', 'reason': 'remove'},
            issue(key, installation, 'main', binding))['revision'] == 10
        assert tool('active')['revision']['source_defaults'] == []
        assert [r['state'] for r in tool('history')['revisions']] == [
            'approved', 'proposed', 'approved', 'proposed', 'rejected', 'approved',
            'proposed', 'approved', 'proposed', 'approved']
    finally:
        proc.stdin.close()
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(5)
        server.should_exit = True
        thread.join(10)
