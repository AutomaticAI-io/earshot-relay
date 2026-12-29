"""Read-only, metadata-only projection of the witnessed admission ledger.

This is an in-process interface, not an authorization boundary. Callers must
provide installation-scoped access control before exposing its results.
"""
import json

from ._validation import uuid
from .admission import AdmissionError, AdmissionStore, _store_connection
from .errors import ContractError

_DECISIONS = frozenset({'matched', 'default', 'missing_origin', 'source_disabled',
                        'unmatched', 'sound_unavailable', 'speech_missing',
                        'policy_refused', 'policy_unavailable', 'coalesced', 'burst_limited'})
_SILENT = _DECISIONS - {'matched', 'default'}
_TERMINALS = frozenset({'completed', 'failed', 'unknown', 'cancelled'})
_EVIDENCE = frozenset({'transport_accepted', 'sound_unavailable', 'sound_invalid',
                       'sound_unknown', 'seat_unavailable', 'target_refused',
                       'privacy_refused', 'speech_missing', 'adapter_refused', 'effect_unknown'})


def occurrence(store, occurrence_id):
    """Return one bounded projection, or None if this installation has no record.

    The UUID identifies the occurrence, not a device. No target identity is
    inferred from a transport acceptance, which also does not establish hearing.
    """
    if not isinstance(store, AdmissionStore):
        raise TypeError('AdmissionStore required')
    try:
        occurrence_id = uuid(occurrence_id, '/occurrence')
    except ContractError:
        raise AdmissionError('invalid') from None
    with store._locked(), _store_connection(store.revisions) as db:
        db.execute('BEGIN')
        store._verify(db)
        row = db.execute('SELECT revision,state,decision,late_count FROM admission_occurrences WHERE occurrence_id=?', (occurrence_id,)).fetchone()
        if row is None:
            return None
        revision, state, encoded, late_count = row
        outbox = db.execute('SELECT state FROM admission_outbox WHERE occurrence_id=?', (occurrence_id,)).fetchone()
        if (type(revision) is not int or revision < 1 or type(late_count) is not int or late_count < 0
                or state not in ('pending', 'closed')):
            raise AdmissionError('continuity_unavailable')
        try:
            decision = json.loads(encoded) if encoded is not None else None
        except (ValueError, TypeError):
            raise AdmissionError('continuity_unavailable') from None
        if state == 'pending':
            if decision is not None or outbox is not None:
                raise AdmissionError('continuity_unavailable')
            disposition, delivery, evidence = 'pending', 'not_decided', 'none'
        else:
            if not isinstance(decision, dict):
                raise AdmissionError('continuity_unavailable')
            disposition = decision.get('outcome')
            if not isinstance(disposition, str) or disposition not in _DECISIONS:
                disposition = 'unknown'
            terminal = decision.get('dispatch_outcome')
            if terminal is not None:
                if not isinstance(terminal, str) or terminal not in _TERMINALS or outbox is not None:
                    raise AdmissionError('continuity_unavailable')
                delivery = terminal
                value = decision.get('dispatch_evidence')
                evidence = value if isinstance(value, str) and value in _EVIDENCE else 'unknown'
            elif outbox is None:
                delivery, evidence = ('not_dispatched', 'decision') if disposition in _SILENT else ('unknown', 'unknown')
            elif outbox[0] in ('ready', 'inflight'):
                delivery, evidence = outbox[0], 'outbox'
            else:
                raise AdmissionError('continuity_unavailable')
        return {'occurrence_id': occurrence_id, 'revision': revision, 'state': state,
                'disposition': disposition, 'late_count': late_count,
                'delivery': {'state': delivery, 'evidence': evidence,
                             'device_identity': 'unknown', 'device_outcome': 'unknown'}}
