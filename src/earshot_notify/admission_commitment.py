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
    if value is None:
        return 'null'
    if value is True:
        return 'true'
    if value is False:
        return 'false'
    if isinstance(value, Decimal):
        return _number(value)
    if isinstance(value, str):
        return _string(value)
    if isinstance(value, list):
        return '[' + ','.join(_serialize(item) for item in value) + ']'
    if isinstance(value, dict):
        return '{' + ','.join(_string(key) + ':' + _serialize(value[key])
                              for key in sorted(value)) + '}'
    raise TypeError('unsupported JSON value')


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
