from collections.abc import Mapping
from dataclasses import dataclass
from uuid import UUID

from .errors import ContractError
from .event import Event
from .jsonstrict import json_equal
from .snapshot import ApprovedSnapshot


@dataclass(frozen=True)
class Decision:
    outcome: str
    revision: int
    rule_id: str | None = None
    default_source: str | None = None
    selected_event_id: str | None = None
    speech_source_id: str | None = None
    action: object = None
    speech_text: str | None = None

    @property
    def dispatch(self):
        return self.outcome in ('matched', 'default')


def _matches(rule, event):
    m = rule['match']
    if not rule.get('enabled', True) or ('source' in m and m['source'] != event.source) or ('type' in m and m['type'] != event.type):
        return False
    for pred in m.get('data', ()):
        value = event.data
        for part in pred['path']:
            if not isinstance(value, Mapping) or part not in value:
                return False
            value = value[part]
        if not json_equal(value, pred['equals']):
            return False
    return True


def resolve(snapshot, event, *, sound_available, disabled_sources=frozenset()):
    if not isinstance(event, Event):
        raise TypeError('event must be Event')
    return resolve_occurrence(snapshot, event, (), sound_available=sound_available, disabled_sources=disabled_sources)


def resolve_occurrence(snapshot, raw, detections, *, sound_available, disabled_sources=frozenset()):
    if not isinstance(snapshot, ApprovedSnapshot):
        raise TypeError('snapshot must be ApprovedSnapshot')
    if raw is not None and not isinstance(raw, Event):
        raise TypeError('raw must be Event or None')
    detections = tuple(detections)
    if any(not isinstance(e, Event) for e in detections):
        raise TypeError('detections must contain Event objects')
    if raw is None:
        return Decision('missing_origin', snapshot.revision)
    if len({e.id for e in (raw, *detections)}) != 1 + len(detections):
        raise ContractError('/detections', 'duplicate_event_id')
    candidates = [e for e in (raw, *detections) if e.source not in disabled_sources]
    if not candidates:
        return Decision('source_disabled', snapshot.revision)
    matches = []
    for i, rule in enumerate(snapshot.rules):
        m = rule['match']
        n = len(m.get('data', ()))
        rank = (n + ('source' in m) + ('type' in m), n, int('source' in m), int('type' in m))
        for event in candidates:
            if _matches(rule, event):
                matches.append((tuple(-v for v in rank), i, UUID(event.id).int, rule, event))
    if matches:
        _, _, _, selected_rule, selected = min(matches, key=lambda v: v[:3])
        act = selected_rule['action']; rule_id = selected_rule['id']; default_source = None
        outcome = 'matched'
    else:
        default = next((d for d in snapshot.source_defaults if d['source'] == raw.source), None) if raw.source not in disabled_sources else None
        if default is None:
            return Decision('unmatched', snapshot.revision)
        act = default['action']; selected = raw; rule_id = None; default_source = raw.source
        outcome = 'default'
    available = sound_available(act['sound_id'])
    if not isinstance(available, bool):
        raise TypeError('sound_available must return bool')
    speech = None
    if not available:
        outcome = 'sound_unavailable'
    elif act['speech'] != 'none':
        speech = selected.data.get(act['speech'])
        if not isinstance(speech, str) or not speech.strip():
            outcome = 'speech_missing'; speech = None
    return Decision(outcome, snapshot.revision, rule_id, default_source, selected.id, selected.id, act, speech)
