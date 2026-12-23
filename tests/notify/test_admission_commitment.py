import hashlib
import json

import pytest

from earshot_notify.admission_commitment import ALGORITHM, canonical_event, commitment
from earshot_notify.errors import ContractError

RAW = b'''{"id":"550E8400-E29B-41D4-A716-446655440000","source":"urn:x","type":"test","time":"2020-01-01T00:00:00Z","subject":"x","correlationid":"550E8400-E29B-41D4-A716-446655440001","data":{"n":1200,"z":-0.0,"small":0.01},"x":{"b":1.0,"a":"x\\n\\\\\\\""}}'''
CANONICAL = b'''{"correlationid":"550e8400-e29b-41d4-a716-446655440001","data":{"n":1.2e3,"small":1e-2,"z":0},"id":"550e8400-e29b-41d4-a716-446655440000","source":"urn:x","subject":"x","time":"2020-01-01T00:00:00Z","type":"test","x":{"a":"x\\u000a\\\\\\\"","b":1}}'''


def test_exact_canonical_bytes_and_sha256():
    assert canonical_event(RAW) == CANONICAL
    assert hashlib.sha256(CANONICAL).hexdigest() == '7d9f6e713b4a8872ee6df219a3576fcc29520cf2094e18e0838464f607a7e081'
    assert commitment(RAW) == (ALGORITHM, '7d9f6e713b4a8872ee6df219a3576fcc29520cf2094e18e0838464f607a7e081')


def test_reordered_numbers_and_uuid_spelling_are_equal():
    alternate = b'''{"x":{"a":"x\\n\\\\\\\"","b":1e0},"data":{"z":0,"small":1e-2,"n":1.2e3},"id":"550e8400-e29b-41d4-a716-446655440000","source":"urn:x","type":"test","time":"2020-01-01T00:00:00Z","subject":"x","correlationid":"550e8400-e29b-41d4-a716-446655440001"}'''
    assert commitment(RAW) == commitment(alternate)


@pytest.mark.parametrize('field,value', [('time', '2021-01-01T00:00:00Z'), ('source', 'urn:y'), ('x', {'b': 1, 'a': 'changed'})])
def test_complete_input_changes_commitment(field, value):
    event = json.loads(RAW)
    event[field] = value
    assert commitment(RAW) != commitment(json.dumps(event).encode())


def test_detection_identity_path_normalized_only_when_classified():
    event = json.loads(RAW)
    event['data']['source_event_id'] = '550E8400-E29B-41D4-A716-446655440002'
    upper = json.dumps(event).encode()
    event['data']['source_event_id'] = event['data']['source_event_id'].lower()
    lower = json.dumps(event).encode()
    assert commitment(upper, detection=True) == commitment(lower, detection=True)
    assert commitment(upper) != commitment(lower)


@pytest.mark.parametrize('raw', [b'{}', b'{"id": 1, "id": 2}', b'x' * 65537])
def test_invalid_event_refused(raw):
    with pytest.raises(ContractError):
        commitment(raw)
