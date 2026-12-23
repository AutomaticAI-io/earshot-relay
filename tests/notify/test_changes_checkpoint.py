"""Pure materialization checkpoint; no storage or approval is implemented here."""
import json
from decimal import Decimal

import pytest

from earshot_notify import ContractError
from earshot_notify.changes import materialize
from earshot_notify.jsonstrict import loads


def encode(value):
    return json.dumps(value, separators=(',', ':'))


BASE = {
    'version': 'sound-map.v1', 'revision': 1, 'base_revision': 0,
    'author': 'operator', 'reason': 'bootstrap', 'state': 'approved',
    'created_at': '2026-12-21T12:00:00Z', 'rules': [], 'source_defaults': [],
}


def rule(name):
    return {'id': name, 'match': {'type': 'example.event'},
            'action': {'sound_id': 'tone', 'speech': 'none', 'urgency': 'normal'}}


def change(name, target, operation='put_rule', value=None):
    if operation == 'put_rule' and value is None:
        value = rule(target)
    return {'id': name, 'operation': operation, 'target': target, 'value': value}


def result(base, changes, selected=None):
    return loads(materialize(encode(base), encode(changes), selected), 1048576)


def test_partial_selection_uses_proposal_order_and_leaves_others_inactive():
    changes = [change('c1', 'one'), change('c2', 'two'), change('c3', 'three')]
    snapshot = result(BASE, changes, ['c3', 'c1'])
    assert [r['id'] for r in snapshot['rules']] == ['one', 'three']
    assert snapshot['source_defaults'] == []


def test_replace_in_place_append_and_delete_with_default_unchanged():
    base = dict(BASE, revision=3, base_revision=1, restores_revision=1,
                rules=[rule('one'), rule('two'), rule('three')],
                source_defaults=[{'source': 'urn:source', 'action': rule('x')['action']}])
    replacement = rule('two'); replacement['action']['sound_id'] = 'replacement'
    changes = [change('c1', 'two', value=replacement), change('c2', 'four'),
               change('c3', 'one', 'delete_rule')]
    snapshot = result(base, changes)
    assert [r['id'] for r in snapshot['rules']] == ['two', 'three', 'four']
    assert snapshot['rules'][0]['action']['sound_id'] == 'replacement'
    assert snapshot['source_defaults'] == base['source_defaults']


def test_default_put_and_delete():
    default = {'source': 'urn:source', 'action': rule('x')['action']}
    put = {'id': 'c1', 'operation': 'put_default', 'target': 'urn:source', 'value': default}
    assert result(BASE, [put])['source_defaults'] == [default]
    base = dict(BASE, revision=3, base_revision=1, restores_revision=1, source_defaults=[default])
    delete = {'id': 'c2', 'operation': 'delete_default', 'target': 'urn:source', 'value': None}
    assert result(base, [delete])['source_defaults'] == []


@pytest.mark.parametrize('changes,selection', [
    ([], None),
    ([change('c1', 'one'), change('c1', 'two')], None),
    ([change('c1', 'one'), change('c2', 'one')], None),
    ([change('c1', 'one', value=rule('two'))], None),
    ([change('c1', 'one', 'delete_rule')], None),
    ([change('c1', 'one', 'delete_rule', rule('one'))], None),
    ([dict(change('c1', 'one'), extra=True)], None),
    ([change('c1', 'one')], []),
    ([change('c1', 'one')], ['c1', 'c1']),
    ([change('c1', 'one')], ['unknown']),
    ([change('c1', 'one'), change('c2', 'missing', 'delete_rule')], ['c1']),
])
def test_refusals(changes, selection):
    with pytest.raises(ContractError):
        result(BASE, changes, selection)


def test_exact_decimal_preserved():
    # Encode manually: the stdlib JSON encoder cannot serialize Decimal.
    changes = '[{"id":"c1","operation":"put_rule","target":"one","value":{"id":"one","match":{"data":[{"path":["n"],"equals":9007199254740993}]},"action":{"sound_id":"tone","speech":"none","urgency":"normal"}}}]'
    snapshot = loads(materialize(encode(BASE), changes), 1048576)
    assert snapshot['rules'][0]['match']['data'][0]['equals'] == Decimal('9007199254740993')
