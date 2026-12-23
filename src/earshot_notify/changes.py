"""Validate and materialize ordered sound-map proposal changes.

This module is a pure helper. It does not persist revisions, authorize changes,
validate catalog availability, or make a resulting map active.
"""

import json
from copy import deepcopy
from decimal import Decimal

from . import jsonstrict
from ._validation import fail, obj, source
from .snapshot import action, load_approved, rule, slug

_LIMIT = 1024 * 1024


def _encode(value):
    """Encode values obtained from the strict parser without rounding decimals."""
    if isinstance(value, dict):
        return '{' + ','.join(_encode(k) + ':' + _encode(v) for k, v in value.items()) + '}'
    if isinstance(value, list):
        return '[' + ','.join(_encode(v) for v in value) + ']'
    if isinstance(value, Decimal):
        return str(value)
    return json.dumps(value, ensure_ascii=True, separators=(',', ':'), allow_nan=False)


def validate_changes(changes_json):
    """Validate base-independent proposal change syntax; return parsed changes.

    Whether a delete exists and whether the complete resulting snapshot fits
    are determined only when applying the changes to the actual approved base.
    """
    changes = jsonstrict.loads(changes_json, _LIMIT)
    if not isinstance(changes, list) or not changes:
        fail('/changes', 'nonempty_required')
    seen_ids, seen_targets = set(), set()
    put_rules = 0
    for i, change in enumerate(changes):
        path = f'/changes/{i}'
        obj(change, path, ('id', 'operation', 'target', 'value'))
        slug(change['id'], path + '/id')
        if change['id'] in seen_ids:
            fail(path + '/id', 'duplicate')
        seen_ids.add(change['id'])
        op, target, value = change['operation'], change['target'], change['value']
        if op not in ('put_rule', 'delete_rule', 'put_default', 'delete_default'):
            fail(path + '/operation')
        if op.endswith('rule'):
            slug(target, path + '/target')
        else:
            source(target, path + '/target')
        if target in seen_targets:
            fail(path + '/target', 'duplicate')
        seen_targets.add(target)
        if op.startswith('delete'):
            if value is not None:
                fail(path + '/value')
        elif op == 'put_rule':
            put_rules += 1
            if put_rules > 1000:
                fail('/changes', 'too_many_rules')
            rule(value, path + '/value')
            if value['id'] != target:
                fail(path + '/target', 'target_mismatch')
        else:
            obj(value, path + '/value', ('source', 'action'))
            source(value['source'], path + '/value/source')
            action(value['action'], path + '/value/action')
            if value['source'] != target:
                fail(path + '/target', 'target_mismatch')
    return changes


def validate_selection(ids):
    if not isinstance(ids, (list, tuple)) or not ids:
        fail('/approved_change_ids', 'nonempty_required')
    for change_id in ids:
        slug(change_id, '/approved_change_ids')
    if len(set(ids)) != len(ids):
        fail('/approved_change_ids', 'duplicate')


def materialize(base_json, changes_json, selected_ids=None):
    """Materialize all or a selected subset against an approved base."""
    load_approved(base_json)
    base = jsonstrict.loads(base_json, _LIMIT)
    changes = validate_changes(changes_json)
    seen_ids = {change['id'] for change in changes}

    def apply(chosen):
        rules = deepcopy(base['rules'])
        defaults = deepcopy(base['source_defaults'])
        for i, change in enumerate(changes):
            if change['id'] not in chosen:
                continue
            op, target = change['operation'], change['target']
            entries, key = (rules, 'id') if op.endswith('rule') else (defaults, 'source')
            index = next((n for n, entry in enumerate(entries) if entry[key] == target), None)
            if op.startswith('delete'):
                if index is None:
                    fail(f'/changes/{i}/target', 'not_found')
                entries.pop(index)
            elif index is None:
                entries.append(deepcopy(change['value']))
            else:
                entries[index] = deepcopy(change['value'])
        # Reuse the approved-record validator for all snapshot bounds. The
        # synthetic metadata is never returned or persisted as a revision.
        synthetic = dict(base, revision=2, base_revision=1, state='approved',
                         restores_revision=1, rules=rules, source_defaults=defaults)
        synthetic.pop('proposal_revision', None)
        synthetic.pop('approved_change_ids', None)
        encoded = _encode(synthetic)
        load_approved(encoded)
        return rules, defaults

    all_result = apply(seen_ids)
    if selected_ids is None:
        result = all_result
    else:
        validate_selection(selected_ids)
        selected = set(selected_ids)
        if not selected <= seen_ids:
            fail('/approved_change_ids', 'not_found')
        result = apply(selected)
    return _encode({'rules': result[0], 'source_defaults': result[1]})
