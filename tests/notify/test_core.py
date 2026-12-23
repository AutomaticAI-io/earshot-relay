import itertools
import json
from pathlib import Path

import pytest

from earshot_notify import ContractError, load_approved, parse_event, resolve, resolve_occurrence

V = json.loads((Path(__file__).parent / 'vectors.json').read_text())
def encode(x): return json.dumps(x)
def event(x=None): return parse_event(encode(x or V['valid_event']))
def snapshot(x=None): return load_approved(encode(x or V['approved']))
def available(_): return True


def test_vectors():
    with pytest.raises(ContractError): parse_event(encode(V['event']))
    result = resolve(snapshot(), event(), sound_available=available)
    assert (result.outcome, result.rule_id, result.speech_text, result.revision) == ('matched', 'build', 'Build complete', 5)
    assert resolve(snapshot(V['undo']), event(), sound_available=available).outcome == 'unmatched'
    assert resolve(snapshot(V['bootstrap']), event(), sound_available=available).outcome == 'unmatched'


def test_permutations_and_disabled():
    raw = dict(V['valid_event'], id='00000000-0000-4000-8000-000000000030')
    d1 = dict(raw, id='00000000-0000-4000-8000-000000000010')
    d2 = dict(raw, id='00000000-0000-4000-8000-000000000020')
    decisions = [resolve_occurrence(snapshot(), event(raw), [event(d) for d in ds], sound_available=available) for ds in itertools.permutations([d1, d2])]
    assert decisions[0] == decisions[1]
    assert decisions[0].selected_event_id == d1['id']
    assert resolve(snapshot(), event(), sound_available=available, disabled_sources={'urn:example:ci:build'}).outcome == 'source_disabled'
    assert resolve_occurrence(snapshot(), None, [], sound_available=available).outcome == 'missing_origin'


def test_fail_closed():
    e = dict(V['valid_event'], data={'result': {'ok': True}})
    assert resolve(snapshot(), event(e), sound_available=lambda _: False).outcome == 'sound_unavailable'
    assert resolve(snapshot(), event(e), sound_available=available).outcome == 'speech_missing'
    with pytest.raises(TypeError): resolve(snapshot(), event(), sound_available=lambda _: 1)
    with pytest.raises(ContractError): parse_event('{"id":1,"id":2}')
    with pytest.raises(ContractError): parse_event(encode(dict(V['valid_event'], data={'n': 1e101})))
