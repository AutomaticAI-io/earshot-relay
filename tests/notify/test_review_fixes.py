"""Regression tests for the EARS-142 independent review findings (pass 1)."""
import copy

import pytest

from earshot_notify import ContractError, load_approved, parse_event, resolve, resolve_occurrence
from test_core import V, available, encode, event, snapshot


@pytest.mark.parametrize('bad', ['abc<def', 'bad|source', 'foo\\bar', 'a"b', 'x{y}', 'caf\u00e9',
                                 '1:abc', 'a[b]', 'http://foo/#a#b', 'https://example.com:abc', 'http://user@host/p',
                                 'http://u:p@host/', 'a%zz', 'http://[::g]/',
                                 'http://host:\u0661\u0662/', 'http://[::ffff:\u0661.\u0662.\u0663.\u0664]/'])
def test_source_refuses_non_uri_characters(bad):
    e = copy.deepcopy(V['valid_event']); e['source'] = bad
    with pytest.raises(ContractError) as err:
        parse_event(encode(e))
    assert err.value.path == '/source'
    m = copy.deepcopy(V['approved']); m['rules'][0]['match']['source'] = bad
    with pytest.raises(ContractError):
        load_approved(encode(m))


def test_source_accepts_uri_reference_forms():
    for good in ('urn:example:ci:build', 'https://ci.example/build?x=1#frag', '/relative/path', 'a%20b', "x!$&'()*+,;=@~",
                 'http://[::1]:8080/p', 'http://192.168.1.10/p', 'bloodbank://evt/messaging', './1:abc', 'https://h:/p', 'http://[V1.a]/', 'http://[v1.a]/'):
        e = copy.deepcopy(V['valid_event']); e['source'] = good
        assert parse_event(encode(e)).source == good


@pytest.mark.parametrize('bad', ['2026-12-21T14:00:00+01:60', '2026-12-21T14:00:00-24:00', '2026-12-21T14:00:00+99:00'])
def test_timestamp_refuses_out_of_range_offsets(bad):
    e = copy.deepcopy(V['valid_event']); e['time'] = bad
    with pytest.raises(ContractError) as err:
        parse_event(encode(e))
    assert err.value.path == '/time'


def test_timestamp_accepts_valid_offsets():
    for good in ('2026-12-21T14:00:00+23:59', '2026-12-21T14:00:00-05:30', '2026-12-21T14:00:00.123Z'):
        e = copy.deepcopy(V['valid_event']); e['time'] = good
        parse_event(encode(e))


def test_unknown_field_error_does_not_echo_the_key():
    leaked_field = 'caller-private-field-name'
    m = copy.deepcopy(V['approved']); m['rules'][0][leaked_field] = 1
    with pytest.raises(ContractError) as err:
        load_approved(encode(m))
    assert err.value.code == 'unknown_field'
    assert err.value.path == '/rules/0'
    assert leaked_field not in str(err.value) and leaked_field not in err.value.path


def test_duplicate_candidate_ids_refuse_before_ranking():
    raw = copy.deepcopy(V['valid_event']); raw['id'] = '00000000-0000-4000-8000-000000000030'
    a = copy.deepcopy(raw); a['id'] = '00000000-0000-4000-8000-000000000010'; a['data']['title'] = 'A'
    b = copy.deepcopy(raw); b['data']['title'] = 'B'
    b['id'] = '00000000-0000-4000-8000-00000000001A'.replace('1A', '10').upper()  # same UUID value as a, other spelling
    for detections in ([event(a), event(b)], [event(b), event(a)]):
        with pytest.raises(ContractError) as err:
            resolve_occurrence(snapshot(), event(raw), detections, sound_available=available)
        assert err.value.code == 'duplicate_event_id'
    same_as_raw = copy.deepcopy(raw)
    with pytest.raises(ContractError):
        resolve_occurrence(snapshot(), event(raw), [event(same_as_raw)], sound_available=available)


@pytest.mark.parametrize('proposal', [0, 1, 5, 6])
def test_proposal_revision_must_sit_between_base_and_revision(proposal):
    m = copy.deepcopy(V['approved'])  # revision 5, base 1
    m['proposal_revision'] = proposal
    with pytest.raises(ContractError):
        load_approved(encode(m))


def test_proposal_revision_valid_range_accepted():
    for proposal in (2, 3, 4):
        m = copy.deepcopy(V['approved']); m['proposal_revision'] = proposal
        assert load_approved(encode(m)).revision == 5


def test_undo_cannot_restore_a_revision_after_its_base():
    u = copy.deepcopy(V['undo'])  # revision 6, base 5, restores 1
    assert load_approved(encode(u)).revision == 6
    u['restores_revision'] = 5
    assert load_approved(encode(u)).revision == 6
    u['base_revision'] = 3; u['restores_revision'] = 4
    with pytest.raises(ContractError):
        load_approved(encode(u))


def test_disabled_rule_only_match_is_unmatched():
    m = copy.deepcopy(V['approved']); m['rules'][0]['enabled'] = False
    assert resolve(snapshot(m), event(), sound_available=available).outcome == 'unmatched'


def test_disabled_more_specific_rule_loses_to_enabled_rule():
    m = copy.deepcopy(V['approved'])
    specific = m['rules'][0]; specific['enabled'] = False
    broad = copy.deepcopy(specific); broad['id'] = 'broad'; broad['enabled'] = True
    broad['match'] = {'type': specific['match']['type']}
    m['rules'] = [specific, broad]
    result = resolve(snapshot(m), event(), sound_available=available)
    assert (result.outcome, result.rule_id) == ('matched', 'broad')


def test_leap_second_timestamp_accepted():
    for good in ('2016-12-31T23:59:60Z', '2016-12-31T18:59:60-05:00', '2015-06-30T23:59:60Z'):
        e = copy.deepcopy(V['valid_event']); e['time'] = good
        parse_event(encode(e))
    for bad in ('2016-12-31T23:59:61Z', '2026-01-01T12:34:60Z', '2016-12-30T23:59:60Z', '2016-12-31T23:59:60+01:00'):
        e = copy.deepcopy(V['valid_event']); e['time'] = bad
        with pytest.raises(ContractError):
            parse_event(encode(e))


@pytest.mark.parametrize('value', ['0e9999999999999999999', '-0.000E+99999999999999999999999', '0.0e-99999999999999999999'])
def test_zero_with_unbounded_exponent_is_zero(value):
    from earshot_notify.jsonstrict import loads
    assert loads(value, 1000) == 0


def test_device_ids_are_normalized_lowercase_in_decision():
    m = copy.deepcopy(V['approved'])
    m['rules'][0]['action']['delivery']['device_ids'] = ['ABCDEF00-0000-4000-8000-00000000000A']
    result = resolve(snapshot(m), event(), sound_available=available)
    assert tuple(result.action['delivery']['device_ids']) == ('abcdef00-0000-4000-8000-00000000000a',)


def _rule(rule_id, match):
    r = copy.deepcopy(V['approved']['rules'][0]); r['id'] = rule_id; r['match'] = match
    return r


@pytest.mark.parametrize('order', [0, 1])
def test_equal_total_more_predicates_wins(order):
    src, typ = V['valid_event']['source'], V['valid_event']['type']
    pred = [{'path': ['result', 'ok'], 'equals': True}]
    a = _rule('source-type', {'source': src, 'type': typ})          # (2,0,1,1)
    b = _rule('type-pred', {'type': typ, 'data': pred})              # (2,1,0,1)
    m = copy.deepcopy(V['approved']); m['rules'] = [a, b] if order == 0 else [b, a]
    assert resolve(snapshot(m), event(), sound_available=available).rule_id == 'type-pred'


@pytest.mark.parametrize('order', [0, 1])
def test_equal_total_and_predicates_source_presence_wins(order):
    src, typ = V['valid_event']['source'], V['valid_event']['type']
    pred = [{'path': ['result', 'ok'], 'equals': True}]
    a = _rule('source-pred', {'source': src, 'data': pred})          # (2,1,1,0)
    b = _rule('type-pred', {'type': typ, 'data': pred})              # (2,1,0,1)
    m = copy.deepcopy(V['approved']); m['rules'] = [a, b] if order == 0 else [b, a]
    assert resolve(snapshot(m), event(), sound_available=available).rule_id == 'source-pred'


def test_timestamp_refuses_non_ascii_digits():
    e = copy.deepcopy(V['valid_event']); e['time'] = '2026-12-21T14:00:00+\u0660\u0661:00'
    with pytest.raises(ContractError):
        parse_event(encode(e))
