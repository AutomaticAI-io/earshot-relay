"""At-most-once notification dispatch on the witnessed admission outbox.

Adapters are trusted installation-owned capabilities. Their prepare() is pure
preflight; only send() may cause an external effect. No adapter is installed by
this module, and importing it never starts a worker.
"""
from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import os

from .admission import AdmissionError, AdmissionStore
from .mapped_object import MappedObjectAdapter


@dataclass(frozen=True)
class Target:
    # Target references stay in the adapter, not the durable notification journal.
    exclusive: bool
    public: bool
    alarm_safe: bool


class Dispatcher:
    def __init__(self, store, catalog, *, seat_adapter=None, mapped_capability=None, allow_public_speech=False):
        if not isinstance(store, AdmissionStore) or type(allow_public_speech) is not bool:
            raise TypeError('invalid dispatcher configuration')
        self.store = store
        self.catalog = catalog
        self.seat_adapter = seat_adapter
        self.mapped_adapter = MappedObjectAdapter(mapped_capability) if mapped_capability is not None else None
        self.allow_public_speech = allow_public_speech

    @contextmanager
    def _effect_lock(self):
        # All processes for this installation must use this stable lock for
        # claims, recovery and the complete external effect. Process death releases
        # it; a contender must not turn a live claimant into unknown.
        fd = os.open(self.store.witness + '.dispatch.lock', os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

    def _recover_locked(self):
        with self.store._transaction() as db:
            rows = db.execute("SELECT occurrence_id FROM admission_outbox WHERE state='inflight'").fetchall()
        for (occurrence,) in rows:
            self.store.finish(occurrence, 'unknown', evidence='effect_unknown')
        return len(rows)

    def recover(self):
        with self._effect_lock():
            return self._recover_locked()

    def _prepare(self, action, speech):
        delivery = action.get('delivery', {'policy': 'seat'})
        if delivery.get('policy') != 'seat':
            return None, 'target_refused'
        if self.seat_adapter is None:
            return None, 'seat_unavailable'
        try:
            target = self.seat_adapter.prepare(action)
        except Exception:
            return None, 'seat_unavailable'
        if not isinstance(target, Target) or target.exclusive is not True or type(target.public) is not bool or type(target.alarm_safe) is not bool:
            return None, 'seat_unavailable'
        # A static flag does not bind an exclusive reader or the producer's
        # authority through the write. Until a fenced destination capability is
        # implemented, no mapped alarm may cross this boundary.
        if action['urgency'] == 'alarm':
            return None, 'target_refused'
        if speech is not None and target.public and not self.allow_public_speech:
            return None, 'privacy_refused'
        return target, None

    def _send(self, action, speech):
        mode = action.get('speech')
        if mode not in ('none', 'title', 'summary') or (mode != 'none' and
                (not isinstance(speech, str) or not speech.strip())) or (mode == 'none' and speech is not None):
            return 'failed', 'speech_missing'
        if self.mapped_adapter is not None:
            return self._send_mapped(action, speech)
        target, refusal = self._prepare(action, speech)
        if refusal:
            return 'failed', refusal
        # Fetch and validate bytes after selection and immediately before the
        # effect; the adapter must send these exact bytes, not re-resolve an ID.
        try:
            asset = self.catalog.preview(action['sound_id'])
            status = asset.status
            if status != 'available' or not isinstance(asset.data, bytes) or not asset.data:
                return 'failed', {'unavailable': 'sound_unavailable', 'invalid': 'sound_invalid'}.get(status, 'sound_unknown')
        except Exception:
            return 'failed', 'sound_unknown'
        try:
            result = self.seat_adapter.send(target, asset.data, asset.media_type, speech, action['urgency'])
        except Exception:
            # Once send is entered even an exception may follow a real effect.
            return 'unknown', 'effect_unknown'
        if result == 'accepted':
            return 'completed', 'transport_accepted'
        # A refusal is definite only if the adapter guarantees no effect.
        if result == 'refused':
            return 'failed', 'adapter_refused'
        return 'unknown', 'effect_unknown'

    def _send_mapped(self, action, speech):
        adapter = self.mapped_adapter
        if adapter is None:
            return 'failed', 'seat_unavailable'
        try:
            asset = self.catalog.preview(action['sound_id'])
        except Exception:
            return 'failed', 'sound_unknown'
        try:
            if asset.status != 'available':
                return 'failed', {'unavailable': 'sound_unavailable', 'invalid': 'sound_invalid'}.get(asset.status, 'sound_unknown')
            envelope, refusal = adapter.prepare(action, asset, speech, self.allow_public_speech)
            if refusal:
                return 'failed', refusal
        except Exception:
            return 'failed', 'target_refused'
        try:
            result = adapter.send(envelope)
        except Exception:
            return 'unknown', 'effect_unknown'
        if result == 'accepted':
            return 'completed', 'transport_accepted'
        if result == 'refused':
            return 'failed', 'adapter_refused'
        return 'unknown', 'effect_unknown'

    def dispatch(self, occurrence):
        with self._effect_lock():
            self._recover_locked()
            payload = self.store.claim(occurrence)
            try:
                outcome, evidence = self._send(payload['action'], payload['speech_text'])
            except Exception:
                outcome, evidence = 'unknown', 'effect_unknown'
            return self.store.finish(occurrence, outcome, evidence=evidence)

    def preview(self, action, speech=None):
        """Preview enforces the same seat, alarm and private-speech gates.

        It is an explicit operator action, not a journaled occurrence. A lost
        response remains unknown and is never retried by this method.
        """
        if speech is not None and (not isinstance(speech, str) or not speech.strip()):
            return 'failed', 'speech_missing'
        with self._effect_lock():
            return self._send(action, speech)
