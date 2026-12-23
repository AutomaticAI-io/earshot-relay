import copy
import json
from decimal import Decimal

import pytest

from earshot_notify import ContractError, load_approved, parse_event, resolve, resolve_occurrence
from earshot_notify.jsonstrict import loads, json_equal
from test_core import V, available, encode, event, snapshot


def test_decimal_domain_and_exact_comparison():
    assert json_equal(loads('1', 100), loads('1.0', 100))
    assert json_equal(loads('-0', 100), loads('0', 100))
    assert not json_equal(loads('true', 100), loads('1', 100))
    assert not json_equal(loads('9007199254740992', 100), loads('9007199254740993', 100))
    assert isinstance(loads('1', 100), Decimal)
    for value in ('1e101', '1e-101', 'NaN', 'Infinity', '1' * 101):
        with pytest.raises(ContractError): loads(value, 1000)


def test_strict_json_and_size():
    for value in (b'\xff', '{"a":{"x":1,"x":2}}', '"\\ud800"'):
        with pytest.raises(ContractError): loads(value, 100)
    with pytest.raises(ContractError): parse_event(' ' * 65537)
    with pytest.raises(ContractError): load_approved(' ' * 1048577)


def test_invalid_snapshots():
    samples = []
    def variant(**kwargs):
        x = copy.deepcopy(V['approved']); x.update(kwargs); samples.append(x)
    variant(version='sound-map.v2'); variant(state='proposed'); variant(state='rejected')
    variant(extra=True); variant(restores_revision=1)
    x = copy.deepcopy(V['approved']); x['rules'].append(copy.deepcopy(x['rules'][0])); samples.append(x)
    x = copy.deepcopy(V['approved']); x['rules'][0]['match']['data'] *= 17; samples.append(x)
    x = copy.deepcopy(V['approved']); x['rules'][0]['action']['delivery']['device_ids'] *= 65; samples.append(x)
    x = copy.deepcopy(V['approved']); x['author'] = 'x' * 257; samples.append(x)
    for x in samples:
        with pytest.raises(ContractError): load_approved(encode(x))


def test_speech_and_callback():
    calls = []
    def callback(sound): calls.append(sound); return True
    result = resolve(snapshot(), event(), sound_available=callback)
    assert result.dispatch and calls == ['example-a']
    calls.clear()
    assert not resolve(snapshot(V['bootstrap']), event(), sound_available=callback).dispatch
    assert not calls
    def broken(_): raise RuntimeError('failure')
    with pytest.raises(RuntimeError): resolve(snapshot(), event(), sound_available=broken)
    with pytest.raises(TypeError): resolve({}, event(), sound_available=callback)
    with pytest.raises(TypeError): resolve(snapshot(), {}, sound_available=callback)


@pytest.mark.parametrize('speech', ['', ' \n\t', None, 17])
def test_empty_or_invalid_selected_speech_refuses_without_fallback(speech):
    x = copy.deepcopy(V['valid_event'])
    x['data']['title'] = speech
    result = resolve(snapshot(), event(x), sound_available=available)
    assert result.outcome == 'speech_missing'
    assert result.speech_text is None
    assert not result.dispatch


def test_defaults_and_mixed_sources():
    x = copy.deepcopy(V['approved']); x['rules'] = []
    x['source_defaults'] = [{'source': V['valid_event']['source'], 'action': V['approved']['rules'][0]['action']}]
    assert resolve(snapshot(x), event(), sound_available=available).outcome == 'default'
    detection = dict(V['valid_event'], source='urn:other', id='00000000-0000-4000-8000-000000000010')
    result = resolve_occurrence(snapshot(x), event(), [event(detection)], sound_available=available, disabled_sources={V['valid_event']['source']})
    assert result.outcome == 'unmatched'


def test_missing_intermediate_is_not_null():
    x = copy.deepcopy(V['approved']); x['rules'][0]['match']['data'] = [{'path': ['missing', 'leaf'], 'equals': None}]
    assert resolve(snapshot(x), event(), sound_available=available).outcome == 'unmatched'
