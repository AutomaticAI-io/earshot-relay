import ast
import copy
from dataclasses import replace
import itertools
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from earshot_notify import ApprovedSnapshot, ContractError, Event, load_approved, parse_event, resolve, resolve_occurrence
from earshot_notify.jsonstrict import loads
from test_core import V, available, encode, event, snapshot

ROOT = Path(__file__).resolve().parents[2]


def mutate_map(): return copy.deepcopy(V['approved'])
def mutate_event(): return copy.deepcopy(V['valid_event'])


def test_parser_only_construction_and_retained_identities():
    with pytest.raises(TypeError): Event('x', 'y', 'z', {}, 's', 'c', None)
    with pytest.raises(TypeError): ApprovedSnapshot(1, (), ())
    with pytest.raises(TypeError): replace(event(), source='forged')
    with pytest.raises(TypeError): replace(snapshot(), revision=999)
    e = mutate_event()
    e['correlationid'] = '550E8400-E29B-41D4-A716-446655440001'
    e['causationid'] = '550E8400-E29B-41D4-A716-446655440002'
    parsed = event(e)
    assert parsed.subject == e['subject']
    assert parsed.correlationid == e['correlationid'].lower()
    assert parsed.causationid == e['causationid'].lower()
    assert event().causationid is None


@pytest.mark.parametrize('value', ['0e500', '-0.0e-300', '0e101', '0e-101'])
def test_zero_any_exponent(value):
    assert loads(value, 100) == 0
    assert str(loads(value, 100)) == '0'


def test_snapshot_isolation():
    assert resolve(snapshot(), event(), sound_available=available).outcome == 'matched'
    assert resolve(snapshot(V['undo']), event(), sound_available=available).outcome == 'unmatched'
    assert resolve(snapshot(), event(), sound_available=available).outcome == 'matched'


def test_tie_and_specificity():
    s = mutate_map(); first = s['rules'][0]
    second = copy.deepcopy(first); second['id'] = 'second'
    s['rules'] = [first, second]
    assert resolve(snapshot(s), event(), sound_available=available).rule_id == 'build'
    less = copy.deepcopy(first); less['id'] = 'less'; less['match'] = {'type': first['match']['type']}
    s['rules'] = [less, first]
    assert resolve(snapshot(s), event(), sound_available=available).rule_id == 'build'


@pytest.mark.parametrize('predicate,actual,expected', [
    ('1', '1.0', True), ('-0', '0', True), ('true', '1', False),
    ('9007199254740992', '9007199254740993', False),
])
def test_numeric_predicates(predicate, actual, expected):
    s = mutate_map(); s['rules'][0]['match'] = {'data': [{'path':['n'], 'equals':None}]}
    raw_map = encode(s).replace('"equals": null', '"equals": ' + predicate)
    e = mutate_event(); e['data']['n'] = None
    raw_event = encode(e).replace('"n": null', '"n": ' + actual)
    result = resolve(load_approved(raw_map), parse_event(raw_event), sound_available=available)
    assert (result.outcome == 'matched') is expected


def test_path_missing_and_nonobject_are_not_null():
    s = mutate_map(); s['rules'][0]['match'] = {'data':[{'path':['x','y'], 'equals':None}]}
    for data in ({}, {'x': None}, {'x': 1}, {'x': []}):
        e = mutate_event(); e['data'] = data
        assert resolve(snapshot(s), event(e), sound_available=available).outcome == 'unmatched'


def test_speech_unavailable_precedes_missing_and_no_fallback():
    e = mutate_event(); del e['data']['title']
    calls = []
    def unavailable(sound):
        calls.append(sound)
        return False
    decision = resolve(snapshot(), event(e), sound_available=unavailable)
    assert decision.outcome == 'sound_unavailable'
    assert decision.rule_id == 'build' and decision.speech_text is None
    assert calls == ['example-a'] and not decision.dispatch


def test_default_selection_and_no_implicit_default():
    s = mutate_map(); s['rules'] = []
    assert resolve(snapshot(s), event(), sound_available=available).outcome == 'unmatched'
    s['source_defaults'] = [{'source': V['valid_event']['source'], 'action': V['approved']['rules'][0]['action']}]
    result = resolve(snapshot(s), event(), sound_available=available)
    assert result.outcome == 'default' and result.default_source == V['valid_event']['source']
    assert result.selected_event_id == event().id and result.rule_id is None


def test_candidate_winner_all_arrivals_and_speech_source():
    raw = mutate_event(); raw['id'] = '00000000-0000-4000-8000-000000000030'
    d1 = copy.deepcopy(raw); d1['id'] = '00000000-0000-4000-8000-000000000010'; d1['data']['title'] = 'D1'
    d2 = copy.deepcopy(raw); d2['id'] = '00000000-0000-4000-8000-000000000020'; d2['data']['title'] = 'D2'
    decisions = []
    for arrival in itertools.permutations([raw, d1, d2]):
        candidates = [event(x) for x in arrival if x is not raw]
        decisions.append(resolve_occurrence(snapshot(), event(raw), candidates, sound_available=available))
    assert all(d == decisions[0] for d in decisions)
    assert (decisions[0].selected_event_id, decisions[0].speech_source_id, decisions[0].speech_text) == (d1['id'], d1['id'], 'D1')
    del d1['data']['title']
    assert resolve_occurrence(snapshot(), event(raw), [event(d1), event(d2)], sound_available=available).outcome == 'speech_missing'


@pytest.mark.parametrize('raw_disabled,detection_disabled,expected', [
    (False, False, 'matched'), (True, False, 'matched'),
    (False, True, 'matched'), (True, True, 'source_disabled'),
])
def test_mixed_disabled_sources(raw_disabled, detection_disabled, expected):
    raw = mutate_event(); detection = copy.deepcopy(raw); detection['source'] = 'urn:detection'; detection['id'] = '00000000-0000-4000-8000-000000000010'
    s = mutate_map(); s['rules'][0]['match'].pop('source')
    disabled = {x for flag, x in [(raw_disabled, raw['source']), (detection_disabled, detection['source'])] if flag}
    second = copy.deepcopy(detection); second['id'] = '00000000-0000-4000-8000-000000000020'
    decisions = []
    for order in itertools.permutations([raw, detection, second]):
        detections = [event(item) for item in order if item is not raw]
        decisions.append(resolve_occurrence(snapshot(s), event(raw), detections, sound_available=available, disabled_sources=disabled))
    assert all(d == decisions[0] for d in decisions)
    assert decisions[0].outcome == expected


@pytest.mark.parametrize('case', ['proposed','rejected','version','unknown','duplicate_rule','duplicate_key','size','rules','predicates','devices','string','undo_changes'])
def test_bad_snapshots(case):
    s = mutate_map()
    if case in ('proposed','rejected'): s['state'] = case
    elif case == 'version': s['version'] = 'sound-map.v2'
    elif case == 'unknown': s['unknown'] = 1
    elif case == 'duplicate_rule': s['rules'].append(copy.deepcopy(s['rules'][0]))
    elif case == 'rules': s['rules'] = [copy.deepcopy(s['rules'][0]) for _ in range(1001)]
    elif case == 'predicates': s['rules'][0]['match']['data'] *= 17
    elif case == 'devices': s['rules'][0]['action']['delivery']['device_ids'] = [f'00000000-0000-4000-8000-{i:012d}' for i in range(65)]
    elif case == 'string': s['author'] = 'x'*257
    elif case == 'undo_changes':
        s = copy.deepcopy(V['undo']); s['changes'] = []
    raw = encode(s)
    if case == 'duplicate_key': raw = raw.replace('"result", "ok"', '"result", "ok"') .replace('"equals": true', '"equals": true, "equals": false')
    if case == 'size': raw = ' ' * (1048576 + 1)
    with pytest.raises(ContractError): load_approved(raw)


@pytest.mark.parametrize('case', ['verbatim','uuid','size','depth'])
def test_bad_events(case):
    e = mutate_event()
    if case == 'verbatim': e = V['event']
    if case == 'uuid': e['id'] = 'invalid'
    if case == 'depth':
        nested = {}
        for _ in range(16): nested = {'x':nested}
        e['data'] = nested
    raw = encode(e) if case != 'size' else ' ' * 65537
    with pytest.raises(ContractError): parse_event(raw)


def test_subprocess_runtime_import_isolation():
    code = "import sys; import earshot_relay.api, earshot_relay.cli, earshot_relay.mcp_server; assert not any(name == 'earshot_notify' or name.startswith('earshot_notify.') for name in sys.modules)"
    subprocess.run([sys.executable, '-c', code], cwd=ROOT, check=True, env=os.environ.copy())


def test_relay_static_import_isolation():
    # EARS-146 permits one explicit integration seam: the API creates an
    # optional event door. No other relay component depends on notify.
    for path in (ROOT / 'src' / 'earshot_relay').rglob('*.py'):
        if path.name == 'api.py':
            continue
        assert 'earshot_notify' not in path.read_text(), path


def test_notify_static_stdlib_only():
    # The HTTP and CLI transport adapters need FastAPI/httpx. Keep the
    # pre-existing admission/resolver core independent of those dependencies.
    adapters = {'event_http.py', 'event_cli.py'}
    for path in (ROOT / 'src' / 'earshot_notify').rglob('*.py'):
        if path.name in adapters:
            continue
        tree = ast.parse(path.read_text(), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split('.')[0] in sys.stdlib_module_names, (path, alias.name)
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                assert node.module.split('.')[0] in sys.stdlib_module_names, (path, node.module)
            elif isinstance(node, ast.ImportFrom) and node.level:
                assert not (node.module or '').startswith('earshot_relay'), path
