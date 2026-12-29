"""Inert, installation-scoped admission on the canonical revision database.

All calls are synchronous, serialized with the independent continuity witness and
SQLite's writer lock. No transport, scheduler, delivery adapter or source is
started by importing this module. See docs/notify-admission.md for trust and repair.
"""
import fcntl
import hashlib
import json
import os
import time
from contextlib import contextmanager
from types import MappingProxyType
from uuid import UUID, uuid4

from . import jsonstrict
import sqlite3

from .store import Corrupt as _Corrupt, _damaged
from ._validation import uuid
from .admission_commitment import ALGORITHM, commitment
from .errors import ContractError
from .event import parse_event
from .resolve import resolve_occurrence
from .snapshot import load_approved
from .store import RevisionStore

EVENT_BYTES = 65536
OCCURRENCE_EVENTS = 64
OCCURRENCE_BYTES = 4 * 1024 * 1024
PENDING_OCCURRENCES = 10000
PENDING_BYTES = 256 * 1024 * 1024
OUTBOX_ITEMS = 10000
OUTBOX_BYTES = 256 * 1024 * 1024
TOMBSTONES = 1000000
WINDOW_SECONDS = 5
_TABLES = ('admission_meta', 'admission_occurrences', 'admission_events',
           'admission_inputs', 'admission_outbox')


class AdmissionError(Exception):
    """Content-free admission classification; never contains event content."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


class DenyPolicy:
    def source_enabled(self, installation, event):
        return False

    def allow(self, installation, decision):
        return False


def _plain(value):
    if isinstance(value, (dict, MappingProxyType)):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


def _json(value):
    return json.dumps(_plain(value), ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'), allow_nan=False)


def _point(stage):
    """Internal crash-injection seam; no external side effects."""
    pass


def _state_hash(db):
    """Hash schema and every admission row, framing types and byte lengths."""
    digest = hashlib.sha256()
    def feed(value):
        if value is None:
            tag, data = b'n', b''
        elif isinstance(value, bytes):
            tag, data = b'b', value
        elif isinstance(value, int):
            tag, data = b'i', str(value).encode('ascii')
        elif isinstance(value, float):
            tag, data = b'f', value.hex().encode('ascii')
        elif isinstance(value, str):
            tag, data = b's', value.encode('utf-8')
        else:
            raise ValueError('invalid ledger type')
        digest.update(tag + len(data).to_bytes(8, 'big') + data)
    for table in _TABLES:
        schema = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
        if schema is None:
            raise ValueError('missing table')
        feed(table); feed(schema[0])
        columns = db.execute('PRAGMA table_info(' + table + ')').fetchall()
        # The primary key is the first column in all tables except the one-row
        # metadata table. Stream rows instead of copying protected inputs into
        # memory (the production cap permits 256 MiB of input data).
        count = db.execute('SELECT count(*) FROM ' + table).fetchone()[0]
        feed(len(columns)); feed(count)
        order = ' ORDER BY 1' if table != 'admission_meta' else ''
        for row in db.execute('SELECT * FROM ' + table + order):
            feed(len(row))
            for item in row:
                feed(item)
    # Approvals may append revisions without touching this witness, but every
    # pinned revision is immutable and must remain bound to the ledger.
    for revision, body in db.execute('SELECT r.revision,r.body FROM revisions r WHERE EXISTS (SELECT 1 FROM admission_occurrences o WHERE o.revision=r.revision) ORDER BY r.revision'):
        feed(revision); feed(body)
    return digest.hexdigest()


def _read_witness(path):
    try:
        with open(path, 'rb') as f:
            data = f.read(4097)
        if len(data) > 4096:
            raise ValueError()
        marker = json.loads(data)
        if (not isinstance(marker, dict) or set(marker) != {'version', 'id', 'generation', 'digest'}
                or marker['version'] != 1 or not isinstance(marker['id'], str)
                or str(UUID(marker['id'])) != marker['id']
                or type(marker['generation']) is not int or marker['generation'] < 1
                or not isinstance(marker['digest'], str) or len(marker['digest']) != 64
                or any(c not in '0123456789abcdef' for c in marker['digest'])):
            raise ValueError()
        return marker
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        raise AdmissionError('continuity_unavailable') from None


def _write_witness(path, marker, *, exclusive=False):
    """Durably replace independent witness before DB commit; mismatch fails closed."""
    directory = os.path.dirname(path)
    temporary = os.path.join(directory, '.admission-witness-' + uuid4().hex)
    payload = _json(marker).encode('ascii')
    fd = None
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            fd = None
            stream.write(payload); stream.flush(); os.fsync(stream.fileno())
        if exclusive:
            os.link(temporary, path)
            os.unlink(temporary)
        else:
            os.replace(temporary, path)
        directory_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        if fd is not None:
            os.close(fd)
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


@contextmanager
def _store_connection(revisions):
    """Revision-store connection whose physical-damage error is store_corrupt."""
    try:
        with revisions._connection() as db:
            yield db
    except _Corrupt:
        raise AdmissionError('store_corrupt') from None


class AdmissionStore:
    """Admission wrapper; `revisions` must be the existing RevisionStore.

    `witness` is an independently backed up file on a trusted local filesystem.
    The witness and its stable `.lock` sidecar must not be rolled back with the DB.
    Policy and sound availability are trusted, fail-closed in-process ports.
    """
    def __init__(self, revisions, witness, *, policy=None, sound_available=None, clock=time.time):
        if not isinstance(revisions, RevisionStore):
            raise TypeError('RevisionStore required')
        self.revisions = revisions
        self.witness = os.path.abspath(os.fspath(witness))
        if self.witness == revisions.path:
            raise ValueError('witness must be separate')
        self.policy = policy if policy is not None else DenyPolicy()
        self.sound_available = sound_available if sound_available is not None else lambda *_: False
        self.clock = clock
        try:
            with self._locked(), self.revisions._connection() as db:
                db.execute('BEGIN IMMEDIATE')
                self._verify(db)
                db.rollback()
        except _Corrupt:
            raise AdmissionError('store_corrupt') from None

    @contextmanager
    def _locked(self):
        # A distinct, never-replaced lock inode coordinates all processes using
        # this witness. Its directory is operator-controlled and private.
        fd = os.open(self.witness + '.lock', os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

    @classmethod
    def initialize(cls, revisions, witness, **kwargs):
        """Explicit one-time initialization of an existing canonical store.

        Refuses any preexisting witness or admission schema, including incomplete
        bootstrap. A failed initialization requires operator verification/repair.
        """
        if not isinstance(revisions, RevisionStore):
            raise TypeError('RevisionStore required')
        obj = object.__new__(cls)
        obj.revisions = revisions
        obj.witness = os.path.abspath(os.fspath(witness))
        if obj.witness == revisions.path:
            raise ValueError('witness must be separate')
        with obj._locked(), _store_connection(revisions) as db:
            try:
                db.execute('BEGIN IMMEDIATE')
                revisions._audit(db)
                if os.path.lexists(obj.witness) or db.execute("SELECT 1 FROM sqlite_master WHERE name LIKE 'admission_%' LIMIT 1").fetchone():
                    raise AdmissionError('already_initialized')
                db.execute('CREATE TABLE admission_meta (witness_id TEXT NOT NULL, generation INTEGER NOT NULL)')
                db.execute('CREATE TABLE admission_occurrences (occurrence_id TEXT PRIMARY KEY, revision INTEGER NOT NULL, deadline REAL NOT NULL, state TEXT NOT NULL, decision TEXT, late_count INTEGER NOT NULL DEFAULT 0)')
                db.execute('CREATE TABLE admission_events (event_id TEXT PRIMARY KEY, algorithm TEXT NOT NULL, digest TEXT NOT NULL, occurrence_id TEXT, kind TEXT NOT NULL, disposition TEXT NOT NULL)')
                db.execute('CREATE TABLE admission_inputs (event_id TEXT PRIMARY KEY REFERENCES admission_events(event_id), occurrence_id TEXT NOT NULL REFERENCES admission_occurrences(occurrence_id), body BLOB NOT NULL, provenance TEXT NOT NULL)')
                db.execute('CREATE TABLE admission_outbox (occurrence_id TEXT PRIMARY KEY REFERENCES admission_occurrences(occurrence_id), revision INTEGER NOT NULL, state TEXT NOT NULL, payload BLOB NOT NULL)')
                witness_id = str(uuid4())
                db.execute('INSERT INTO admission_meta VALUES (?, 1)', (witness_id,))
                marker = {'version': 1, 'id': witness_id, 'generation': 1, 'digest': _state_hash(db)}
                _write_witness(obj.witness, marker, exclusive=True)
                _point('initialize_before_commit')
                db.commit()
            except AdmissionError:
                raise
            except _Corrupt:
                raise AdmissionError('store_corrupt') from None
            except Exception:
                raise AdmissionError('continuity_unavailable') from None
        return cls(revisions, witness, **kwargs)

    @classmethod
    def repair(cls, revisions, witness, *, verify_repair, evidence, **kwargs):
        """Replace witness only after independent, explicit exact-state verification.

        The verifier must return singleton True after authenticating operator
        approval and proving ledger completeness against independently retained
        backup/receipts. Its binding contains the observed witness and exact DB
        digest; caller-provided `evidence` is passed through, never persisted.
        This cannot establish completeness using this database alone.
        """
        if not isinstance(revisions, RevisionStore) or not callable(verify_repair):
            raise AdmissionError('repair_refused')
        obj = object.__new__(cls)
        obj.revisions = revisions
        obj.witness = os.path.abspath(os.fspath(witness))
        if obj.witness == revisions.path:
            raise AdmissionError('repair_refused')
        with obj._locked(), _store_connection(revisions) as db:
            try:
                db.execute('BEGIN IMMEDIATE')
                revisions._audit(db)
                if db.execute('PRAGMA integrity_check').fetchone() != ('ok',) or db.execute('PRAGMA foreign_key_check').fetchall():
                    raise ValueError('integrity')
                meta = db.execute('SELECT witness_id,generation FROM admission_meta').fetchall()
                if len(meta) != 1 or str(UUID(meta[0][0])) != meta[0][0] or type(meta[0][1]) is not int or meta[0][1] < 1:
                    raise ValueError('metadata')
                digest = _state_hash(db)
                try:
                    old = _read_witness(obj.witness)
                except AdmissionError:
                    old = None
                binding = {'installation': revisions.installation, 'witness_id': meta[0][0],
                           'generation': meta[0][1], 'digest': digest, 'prior_witness': old}
                if verify_repair(binding, evidence) is not True:
                    raise AdmissionError('repair_refused')
                marker = {'version': 1, 'id': meta[0][0], 'generation': meta[0][1], 'digest': digest}
                _write_witness(obj.witness, marker)
                db.rollback()
            except AdmissionError:
                raise
            except _Corrupt:
                raise AdmissionError('store_corrupt') from None
            except Exception:
                raise AdmissionError('repair_refused') from None
        return cls(revisions, witness, **kwargs)

    def _verify(self, db):
        try:
            self.revisions._audit(db)
            marker = _read_witness(self.witness)
            meta = db.execute('SELECT witness_id,generation FROM admission_meta').fetchall()
            if len(meta) != 1 or meta[0] != (marker['id'], marker['generation']):
                raise ValueError('witness mismatch')
            if _state_hash(db) != marker['digest']:
                raise ValueError('ledger mismatch')
            return marker
        except AdmissionError:
            raise
        except _Corrupt:
            raise AdmissionError('store_corrupt') from None
        except sqlite3.DatabaseError as exc:
            # A damaged admission-table page surfaces here, inside the audit.
            if _damaged(exc):
                raise AdmissionError('store_corrupt') from None
            raise AdmissionError('continuity_unavailable') from None
        except Exception:
            raise AdmissionError('continuity_unavailable') from None

    @contextmanager
    def _transaction(self):
        try:
            with self._locked(), self.revisions._connection() as db:
                db.execute('BEGIN IMMEDIATE')
                marker = self._verify(db)
                yield db
                generation = marker['generation'] + 1
                db.execute('UPDATE admission_meta SET generation=?', (generation,))
                marker['generation'] = generation
                marker['digest'] = _state_hash(db)
                _point('before_witness')
                _write_witness(self.witness, marker)
                _point('before_commit')
                db.commit()
                _point('after_commit')
        except AdmissionError:
            raise
        except _Corrupt:
            # Physical damage (detected while connecting or auditing) is
            # persistent: never tell a caller to retry it.
            raise AdmissionError('store_corrupt') from None
        except Exception:
            # The witness may already have advanced or DB may have committed.
            # Never retry blindly; the next operation rechecks exact continuity.
            raise AdmissionError('temporarily_unavailable') from None

    def _parse(self, body, kind):
        if not isinstance(body, bytes) or kind not in ('raw', 'detection'):
            raise AdmissionError('invalid')
        if len(body) > EVENT_BYTES:
            raise AdmissionError('too_large')
        try:
            event = parse_event(body)
            value = jsonstrict.loads(body, EVENT_BYTES)
        except ContractError as exc:
            raise AdmissionError('unsupported' if exc.code == 'unsupported_version' else 'invalid') from None
        except Exception:
            raise AdmissionError('invalid') from None
        occurrence = event.id
        valid = True
        if kind == 'detection':
            try:
                occurrence = uuid(value['data'].get('source_event_id'), '/data/source_event_id')
                valid = event.causationid is not None and occurrence == event.causationid
            except (ContractError, KeyError, TypeError):
                valid = False
            # A detection cannot also be its own missing origin.
            valid = valid and occurrence != event.id
            # Normalize a valid source-event UUID even when causation is missing.
            try:
                uuid(value['data'].get('source_event_id'), '/data/source_event_id')
                normalize_detection = True
            except ContractError:
                normalize_detection = False
        else:
            normalize_detection = False
        try:
            algorithm, digest = commitment(body, detection=normalize_detection)
        except Exception:
            raise AdmissionError('temporarily_unavailable') from None
        return event, occurrence, valid, algorithm, digest

    def admit(self, body, *, kind, provenance, version='earshot.event.v1'):
        """Durably admit; a new occurrence's deadline is stored in that same commit."""
        try:
            result = self._admit_initial(body, kind=kind, provenance=provenance, version=version)
            # Only an occurrence written by an older release can be unarmed.
            if result.get('occurrence') and result.get('deadline') == 0:
                _point('before_arm')
                result['deadline'] = self.arm(result['occurrence'])
            return result
        except AdmissionError:
            raise
        except Exception:
            raise AdmissionError('temporarily_unavailable') from None

    def _admit_initial(self, body, *, kind, provenance, version):
        """Durably admit or quarantine; backpressure must never be acknowledged."""
        if version != 'earshot.event.v1':
            raise AdmissionError('unsupported')
        event, occurrence, valid, algorithm, digest = self._parse(body, kind)
        try:
            provenance_valid = isinstance(provenance, str) and bool(provenance) and len(provenance.encode('utf-8')) <= 1024
        except UnicodeError:
            provenance_valid = False
        if not provenance_valid:
            raise AdmissionError('invalid')
        with self._transaction() as db:
            existing = db.execute('SELECT algorithm,digest,occurrence_id,kind,disposition FROM admission_events WHERE event_id=?', (event.id,)).fetchone()
            if existing:
                if existing[0] != algorithm or existing[1] != digest or existing[3] != kind:
                    raise AdmissionError('conflict')
                row = db.execute('SELECT state,decision,revision,deadline FROM admission_occurrences WHERE occurrence_id=?', (existing[2],)).fetchone() if existing[2] else None
                return {'status': 'retry', 'disposition': existing[4], 'occurrence': existing[2],
                        'state': row[0] if row else None, 'decision': json.loads(row[1]) if row and row[1] else None,
                        'revision': row[2] if row else None, 'deadline': row[3] if row else None}
            if db.execute('SELECT count(*) FROM admission_events').fetchone()[0] >= TOMBSTONES:
                raise AdmissionError('capacity_repair_required')
            if not valid:
                db.execute('INSERT INTO admission_events VALUES (?,?,?,?,?,?)', (event.id, algorithm, digest, None, kind, 'quarantined'))
                return {'status': 'quarantined'}
            row = db.execute('SELECT revision,deadline,state,decision FROM admission_occurrences WHERE occurrence_id=?', (occurrence,)).fetchone()
            if row and row[2] == 'closed':
                db.execute('INSERT INTO admission_events VALUES (?,?,?,?,?,?)', (event.id, algorithm, digest, occurrence, kind, 'late'))
                db.execute('UPDATE admission_occurrences SET late_count=late_count+1 WHERE occurrence_id=?', (occurrence,))
                return {'status': 'late', 'occurrence': occurrence, 'revision': row[0], 'decision': json.loads(row[3])}
            if row is None:
                pending = db.execute("SELECT count(*) FROM admission_occurrences WHERE state='pending'").fetchone()[0]
                if pending >= PENDING_OCCURRENCES:
                    raise AdmissionError('backpressure')
                _, revision, _ = self.revisions._audit(db)
                # Placeholder; the absolute deadline is sampled last, under the
                # write lock, and committed with this first admission.
                deadline = 0
                created = True
                db.execute("INSERT INTO admission_occurrences VALUES (?,?,?,'pending',NULL,0)", (occurrence, revision, deadline))
            else:
                created = False
                revision, deadline = row[0], row[1]
            count, size = db.execute('SELECT count(*),coalesce(sum(length(body)),0) FROM admission_inputs WHERE occurrence_id=?', (occurrence,)).fetchone()
            total = db.execute('SELECT coalesce(sum(length(body)),0) FROM admission_inputs').fetchone()[0]
            if count + 1 > OCCURRENCE_EVENTS or size + len(body) > OCCURRENCE_BYTES or total + len(body) > PENDING_BYTES:
                raise AdmissionError('backpressure')
            db.execute('INSERT INTO admission_events VALUES (?,?,?,?,?,?)', (event.id, algorithm, digest, occurrence, kind, 'admitted'))
            db.execute('INSERT INTO admission_inputs VALUES (?,?,?,?)', (event.id, occurrence, body, provenance))
            if created:
                deadline = self._deadline()
                db.execute('UPDATE admission_occurrences SET deadline=? WHERE occurrence_id=? AND deadline=0', (deadline, occurrence))
            return {'status': 'admitted', 'occurrence': occurrence, 'revision': revision, 'deadline': deadline}

    def _deadline(self):
        try:
            deadline = self.clock() + WINDOW_SECONDS
            if not isinstance(deadline, (int, float)) or not (0 < deadline < 1e12):
                raise ValueError('clock')
        except Exception:
            raise AdmissionError('temporarily_unavailable') from None
        return deadline

    def arm(self, occurrence):
        """Recover an unarmed occurrence left by an older release; idempotent."""
        try:
            occurrence = uuid(occurrence, '/occurrence')
        except ContractError:
            raise AdmissionError('invalid') from None
        with self._transaction() as db:
            row = db.execute('SELECT deadline,state FROM admission_occurrences WHERE occurrence_id=?', (occurrence,)).fetchone()
            if row is None:
                raise AdmissionError('not_found')
            deadline, state = row
            if deadline == 0:
                if state != 'pending':
                    raise AdmissionError('continuity_unavailable')
                deadline = self._deadline()
                db.execute('UPDATE admission_occurrences SET deadline=? WHERE occurrence_id=? AND deadline=0', (deadline, occurrence))
            return deadline

    def close(self, occurrence):
        """Close once after deadline, atomically persisting decision/outbox."""
        try:
            occurrence = uuid(occurrence, '/occurrence')
        except ContractError:
            raise AdmissionError('invalid') from None
        with self._transaction() as db:
            row = db.execute('SELECT revision,deadline,state,decision FROM admission_occurrences WHERE occurrence_id=?', (occurrence,)).fetchone()
            if row is None:
                raise AdmissionError('not_found')
            revision, deadline, state, prior = row
            if state == 'closed':
                return json.loads(prior)
            if deadline == 0:
                raise AdmissionError('unarmed')
            if self.clock() < deadline:
                raise AdmissionError('not_due')
            records, _, _ = self.revisions._audit(db)
            from .changes import _encode
            snapshot = load_approved(_encode(records[revision]))
            rows = db.execute('SELECT e.kind,i.body FROM admission_inputs i JOIN admission_events e USING(event_id) WHERE i.occurrence_id=?', (occurrence,)).fetchall()
            events = [(kind, parse_event(body)) for kind, body in rows]
            raws = [event for kind, event in events if kind == 'raw']
            if len(raws) > 1:
                raise AdmissionError('continuity_unavailable')
            disabled = set()
            policy_unavailable = False
            for _, event in events:
                try:
                    if self.policy.source_enabled(self.revisions.installation, event) is not True:
                        disabled.add(event.source)
                except Exception:
                    if getattr(self.policy, 'strict_errors', False):
                        policy_unavailable = True
                    disabled.add(event.source)
            if policy_unavailable:
                raise AdmissionError('temporarily_unavailable')
            def available(sound_id):
                try:
                    return self.sound_available(self.revisions.installation, sound_id) is True
                except Exception:
                    return False
            decision = resolve_occurrence(snapshot, raws[0] if raws else None,
                                          [e for kind, e in events if kind == 'detection'],
                                          sound_available=available, disabled_sources=disabled)
            public = {'outcome': decision.outcome, 'revision': revision, 'rule_id': decision.rule_id,
                      'default_source': decision.default_source, 'selected_event_id': decision.selected_event_id,
                      'speech_source_id': decision.speech_source_id}
            if decision.dispatch:
                selected = next(e for _, e in events if e.id == decision.selected_event_id)
                try:
                    evaluator = getattr(self.policy, 'evaluate', None)
                    if callable(evaluator):
                        policy_result, policy_evidence = evaluator(db, self.revisions.installation, decision, selected.source, self.clock())
                        public['policy'] = policy_evidence
                        allowed = policy_result == 'allowed'
                    else:
                        policy_result = 'policy_refused'
                        allowed = self.policy.allow(self.revisions.installation, decision) is True
                except Exception:
                    if getattr(self.policy, 'strict_errors', False):
                        raise AdmissionError('temporarily_unavailable') from None
                    policy_result = 'policy_unavailable'
                    allowed = False
                if allowed:
                    payload = _json({'action': decision.action, 'speech_text': decision.speech_text,
                                     'revision': revision, 'occurrence': occurrence}).encode('utf-8')
                    count, size = db.execute('SELECT count(*),coalesce(sum(length(payload)),0) FROM admission_outbox').fetchone()
                    if count + 1 > OUTBOX_ITEMS or size + len(payload) > OUTBOX_BYTES:
                        raise AdmissionError('backpressure')
                    db.execute("INSERT INTO admission_outbox VALUES (?,?,'ready',?)", (occurrence, revision, payload))
                else:
                    public['outcome'] = policy_result
            encoded = _json(public)
            if len(encoded.encode('utf-8')) > 8192:
                raise AdmissionError('temporarily_unavailable')
            db.execute("UPDATE admission_occurrences SET state='closed',decision=? WHERE occurrence_id=?", (encoded, occurrence))
            db.execute("UPDATE admission_events SET disposition='closed' WHERE occurrence_id=? AND disposition='admitted'", (occurrence,))
            db.execute('DELETE FROM admission_inputs WHERE occurrence_id=?', (occurrence,))
            return public

    def claim(self, occurrence):
        """Atomically claim once; caller may perform an effect only after return."""
        try:
            occurrence = uuid(occurrence, '/occurrence')
        except ContractError:
            raise AdmissionError('invalid') from None
        with self._transaction() as db:
            row = db.execute('SELECT state,payload FROM admission_outbox WHERE occurrence_id=?', (occurrence,)).fetchone()
            if row is None or row[0] != 'ready':
                raise AdmissionError('not_ready')
            db.execute("UPDATE admission_outbox SET state='inflight' WHERE occurrence_id=?", (occurrence,))
            return json.loads(row[1])

    def finish(self, occurrence, outcome, *, evidence=None):
        """Record terminal result and delete protected content; unknown never resends."""
        try:
            occurrence = uuid(occurrence, '/occurrence')
        except ContractError:
            raise AdmissionError('invalid') from None
        if outcome not in ('completed', 'failed', 'unknown', 'cancelled'):
            raise AdmissionError('invalid')
        allowed_evidence = {'transport_accepted', 'sound_unavailable', 'sound_invalid',
                            'sound_unknown', 'seat_unavailable', 'target_refused',
                            'privacy_refused', 'speech_missing', 'adapter_refused', 'effect_unknown'}
        if evidence is not None and evidence not in allowed_evidence:
            raise AdmissionError('invalid')
        with self._transaction() as db:
            stored = db.execute('SELECT decision FROM admission_occurrences WHERE occurrence_id=?', (occurrence,)).fetchone()
            if stored is None or stored[0] is None:
                raise AdmissionError('not_ready')
            decision = json.loads(stored[0])
            if 'dispatch_outcome' in decision:
                # The first terminal record wins, even if a late claimant reports
                # completion after an unknown cancellation outcome.
                return decision
            row = db.execute('SELECT state FROM admission_outbox WHERE occurrence_id=?', (occurrence,)).fetchone()
            if row is None or (row[0] != 'inflight' and outcome != 'cancelled'):
                raise AdmissionError('not_ready')
            if row[0] == 'inflight' and outcome == 'cancelled':
                outcome = 'unknown'
            db.execute('DELETE FROM admission_outbox WHERE occurrence_id=?', (occurrence,))
            decision['dispatch_outcome'] = outcome
            # EARS-148's seat adapter reports a transport effect, not a device
            # receipt. Persist unknown rather than inventing device identity or
            # claiming playback from transport acceptance.
            decision['device_identity'] = 'unknown'
            decision['device_outcome'] = 'unknown'
            if evidence is not None and not (outcome == 'unknown' and evidence != 'effect_unknown'):
                decision['dispatch_evidence'] = evidence
            db.execute('UPDATE admission_occurrences SET decision=? WHERE occurrence_id=?', (_json(decision), occurrence))
            return decision
