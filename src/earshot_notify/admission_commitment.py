"""Canonical full-event equality commitments; not a source authenticator.

This module has no transport, storage or runtime activation side effects.
"""
from decimal import Decimal
from hashlib import sha256

from . import jsonstrict
from ._validation import uuid
from .event import parse_event

ALGORITHM = 'sha256-normalized-json-v1'


def _string(value):
    pieces = ['"']
    for c in value:
        if c == '"':
            pieces.append('\\"')
        elif c == '\\':
            pieces.append('\\\\')
        elif ord(c) < 32:
            pieces.append('\\u%04x' % ord(c))
        else:
            pieces.append(c)
    pieces.append('"')
    return ''.join(pieces)


def _number(value):
    if not value:
        return '0'
    sign, digits, exponent = value.as_tuple()
    coefficient = ''.join(map(str, digits))
    adjusted = len(coefficient) + exponent - 1
    coefficient = coefficient.rstrip('0')
    number = ('-' if sign else '') + coefficient[0]
    if len(coefficient) > 1:
        number += '.' + coefficient[1:]
    if adjusted:
        number += 'e' + str(adjusted)
    return number


def _serialize(value):
    # Keep traversal independent of Python's call stack: extensions may be
    # much deeper than the separately bounded `data` object.
    output = []
    stack = [('value', value)]
    while stack:
        kind, current = stack.pop()
        if kind == 'literal':
            output.append(current)
        elif current is None:
            output.append('null')
        elif current is True:
            output.append('true')
        elif current is False:
            output.append('false')
        elif isinstance(current, Decimal):
            output.append(_number(current))
        elif isinstance(current, str):
            output.append(_string(current))
        elif isinstance(current, list):
            output.append('[')
            stack.append(('literal', ']'))
            for index in range(len(current) - 1, -1, -1):
                stack.append(('value', current[index]))
                if index:
                    stack.append(('literal', ','))
        elif isinstance(current, dict):
            output.append('{')
            stack.append(('literal', '}'))
            keys = sorted(current)
            for index in range(len(keys) - 1, -1, -1):
                key = keys[index]
                stack.append(('value', current[key]))
                stack.append(('literal', ':'))
                stack.append(('literal', _string(key)))
                if index:
                    stack.append(('literal', ','))
        else:
            raise TypeError('unsupported JSON value')
    return ''.join(output)


def canonical_event(raw, *, detection=False):
    """Validate and serialize the complete event; detection is a trusted classification.

    Only validated target-watch detections normalize data.source_event_id; callers
    must independently validate its equality with causationid before admission.
    """
    if not isinstance(raw, bytes):
        raise TypeError('event input must be bytes')
    parse_event(raw)
    value = jsonstrict.loads(raw, 65536)
    for field in ('id', 'correlationid', 'causationid'):
        if value.get(field) is not None:
            value[field] = uuid(value[field], '/' + field)
    if detection:
        value['data']['source_event_id'] = uuid(
            value['data'].get('source_event_id'), '/data/source_event_id')
    return _serialize(value).encode('utf-8')


def commitment(raw, *, detection=False):
    """Return the versioned SHA-256 equality commitment for a validated event."""
    return ALGORITHM, sha256(canonical_event(raw, detection=detection)).hexdigest()
