"""Installation-scoped, transactional sound-map revision repository.

This module is not wired to any transport. See docs/notify-revisions.md for the
required trusted ports and the submission reservation/fencing protocol.
"""
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from copy import deepcopy
from decimal import Decimal

from . import jsonstrict
from ._validation import integer, obj, text, timestamp
from .changes import _encode, materialize, validate_changes, validate_selection
from .errors import ContractError
from .snapshot import load_approved

_LIMIT = 1048576
_COMMON = ('version', 'revision', 'base_revision', 'author', 'reason', 'state',
           'created_at', 'rules', 'source_defaults')


class Refused(ValueError):
    """A definite non-application; code is suitable for diagnostics."""


class Corrupt(RuntimeError):
    """Store cannot be trusted; stop use and repair from a known good backup."""


class UnknownOutcome(RuntimeError):
    """Commit or storage outcome unknown; reconcile this exact submission."""


# SQLite reports a damaged or foreign file with these primary result codes; they
# are integrity failures, never a temporary or unknown storage condition.
_DAMAGED = (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB)


def _damaged(exc):
    return getattr(exc, 'sqlite_errorcode', 0) & 255 in _DAMAGED


def _no(*args):
    return False


def _operation_point(stage):
    """Test seam, called inside the write transaction immediately before commit."""
    return None


def _now():
    return datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')


def _plain(value):
    return jsonstrict.loads(_encode(value), _LIMIT)


def _eq(a, b):
    return jsonstrict.json_equal(a, b)


def _snapshot(record):
    return {'rules': record['rules'], 'source_defaults': record['source_defaults']}


def _revision_number(x):
    # Booleans must never be accepted as integer identifiers.
    if type(x) is not int or x < 1:
        raise Refused('invalid_revision')
    return x


def _id(value):
    text(value, '/submission_id')
    return value


def _meta(author, reason):
    text(author, '/author')
    text(reason, '/reason')


def _intent(value):
    """Parse and validate a closed, base-independent submission command."""
    parsed = jsonstrict.loads(value, _LIMIT)
    if not isinstance(parsed, dict):
        raise Refused('invalid_intent')
    operation = parsed.get('operation')
    fields = {
        'propose': ('base_revision', 'changes_json'),
        'approve': ('base_revision', 'proposal_revision', 'approved_change_ids'),
        'reject': ('proposal_revision',),
        'undo': ('base_revision', 'restores_revision'),
    }
    if not isinstance(operation, str) or operation not in fields:
        raise Refused('invalid_intent')
    obj(parsed, '', ('operation', 'author', 'reason') + fields[operation])
    _meta(parsed['author'], parsed['reason'])
    for field in ('base_revision', 'proposal_revision', 'restores_revision'):
        if field in parsed:
            # Bound to SQLite's positive signed integer domain; reject booleans.
            number = integer(parsed[field], '/' + field, 1)
            if number > 9223372036854775807:
                raise Refused('invalid_revision')
    if operation == 'propose':
        if not isinstance(parsed['changes_json'], str):
            raise Refused('invalid_changes_json')
        validate_changes(parsed['changes_json'])
    elif operation == 'approve':
        validate_selection(parsed['approved_change_ids'])
    return parsed


def _record(revision, base, state, author, reason, snapshot, **variant):
    return dict(version='sound-map.v1', revision=revision, base_revision=base,
                author=author, reason=reason, state=state, created_at=_now(),
                **snapshot, **variant)


class RevisionStore:
    """One database file per installation; no shared global registry.

    The supplied verifiers are trusted in-process ports. The consent verifier is
    called as verify_consent(installation, binding, proof) and must return the
    singleton True only after validating explicit operator consent for every field
    of binding. Asset and device ports are called with (installation, id), and
    likewise must return the singleton True only for confirmed availability.
    """

    def __init__(self, path, installation, *, verify_consent=_no,
                 sound_available=_no, device_available=_no, timeout=0.25):
        if not isinstance(path, (str, bytes, os.PathLike)):
            raise TypeError('path must be a filesystem path')
        text(installation, '/installation')
        self.path = os.path.abspath(os.fsdecode(path))
        self.installation = installation
        self.verify_consent = verify_consent
        self.sound_available = sound_available
        self.device_available = device_available
        self.timeout = timeout
        # mode=rw is important: opening a missing DB must not bootstrap it.
        with self._connection() as db:
            db.execute('BEGIN')
            self._audit(db)
            db.commit()

    @classmethod
    def create(cls, path, installation, submission_id, author, reason, **ports):
        """Create exactly the empty bootstrap store at a previously absent path."""
        text(installation, '/installation'); _id(submission_id); _meta(author, reason)
        path = os.path.abspath(os.fsdecode(path))
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        db = None
        try:
            db = sqlite3.connect(path, isolation_level=None)
            if db.execute('PRAGMA journal_mode=WAL').fetchone()[0].lower() != 'wal':
                raise RuntimeError('WAL unavailable')
            db.execute('PRAGMA synchronous=FULL')
            db.execute('BEGIN IMMEDIATE')
            db.execute('CREATE TABLE metadata (singleton INTEGER PRIMARY KEY CHECK(singleton=1), installation TEXT NOT NULL, active INTEGER NOT NULL)')
            db.execute('CREATE TABLE revisions (revision INTEGER PRIMARY KEY, body TEXT NOT NULL)')
            db.execute("CREATE TABLE submissions (submission_id TEXT PRIMARY KEY, status TEXT NOT NULL CHECK(status IN ('pending','applied','not-applied')), operation TEXT, intent TEXT, revision INTEGER UNIQUE, detail TEXT)")
            r = _record(1, 0, 'approved', author, reason, {'rules': [], 'source_defaults': []})
            load_approved(_encode(r))
            db.execute('INSERT INTO metadata VALUES (1, ?, 1)', (installation,))
            db.execute('INSERT INTO revisions VALUES (1, ?)', (_encode(r),))
            db.execute("INSERT INTO submissions VALUES (?, 'applied', 'bootstrap', NULL, 1, NULL)", (submission_id,))
            db.commit()
        except Exception as exc:
            # Do not delete the file: a commit exception may be post-commit.
            raise UnknownOutcome('bootstrap outcome unknown; inspect this exact store') from exc
        finally:
            if db is not None:
                db.close()
        return cls(path, installation, **ports)

    @contextmanager
    def _connection(self):
        # sqlite URI filename needs escaping for '?' and '#'.
        from pathlib import Path
        uri = Path(self.path).as_uri() + '?mode=rw'
        db = sqlite3.connect(uri, uri=True, isolation_level=None, timeout=self.timeout)
        try:
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('PRAGMA synchronous=FULL')
            yield db
        except sqlite3.DatabaseError as exc:
            # A damaged file can fail before _audit runs (connection setup,
            # BEGIN); it must still surface as Corrupt, not as unknown.
            if _damaged(exc):
                raise Corrupt('revision store integrity failure; stop and repair from verified backup') from exc
            raise
        finally:
            db.close()

    def _audit(self, db):
        """Replay history and verify every reference, disposition and pointer."""
        try:
            if db.execute('PRAGMA journal_mode').fetchone()[0].lower() != 'wal':
                raise ValueError('journal mode')
            meta = db.execute('SELECT singleton, installation, active FROM metadata').fetchall()
            if len(meta) != 1 or meta[0][0] != 1 or meta[0][1] != self.installation:
                raise ValueError('installation or metadata')
            rows = db.execute('SELECT revision, body FROM revisions ORDER BY revision').fetchall()
            if not rows:
                raise ValueError('missing bootstrap')
            receipts = db.execute('SELECT submission_id,status,operation,intent,revision,detail FROM submissions').fetchall()
            applied = {}
            for sid, status, operation, intent, revision, detail in receipts:
                _id(sid)
                if intent is not None:
                    intent_data = _intent(intent)
                    if intent_data['operation'] != operation:
                        raise ValueError('intent')
                if status == 'applied':
                    if revision in applied or revision is None or detail is not None or (operation != 'bootstrap' and intent is None):
                        raise ValueError('applied receipt')
                    applied[revision] = (operation, intent_data if intent is not None else None)
                elif status == 'pending':
                    if operation not in ('propose', 'approve', 'reject', 'undo') or intent is None or revision is not None or detail is not None:
                        raise ValueError('pending receipt')
                elif status == 'not-applied':
                    if revision is not None or operation not in ('propose', 'approve', 'reject', 'undo') or intent is None or detail is None:
                        raise ValueError('refusal receipt')
                else:
                    raise ValueError('receipt status')
            records = {}
            active = None
            disposed = set()
            for expected, (number, body) in enumerate(rows, 1):
                if number != expected:
                    raise ValueError('non-contiguous revisions')
                r = jsonstrict.loads(body, _LIMIT)
                if not isinstance(r, dict):
                    raise ValueError('record object')
                state = r.get('state')
                optional = {'approved': ('proposal_revision', 'approved_change_ids', 'restores_revision'),
                            'proposed': ('changes',), 'rejected': ('proposal_revision',)}.get(state) if isinstance(state, str) else None
                if optional is None:
                    raise ValueError('state')
                obj(r, '', _COMMON, optional)
                if r['version'] != 'sound-map.v1' or r['revision'] != number:
                    raise ValueError('version or number')
                text(r['author'], '/author'); text(r['reason'], '/reason'); timestamp(r['created_at'], '/created_at')
                base_value = r['base_revision']
                revision_value = r['revision']
                if not isinstance(revision_value, Decimal) or revision_value != revision_value.to_integral_value():
                    raise ValueError('revision type')
                if not isinstance(base_value, Decimal) or base_value != base_value.to_integral_value():
                    raise ValueError('base type')
                base = int(base_value)
                if base < 0 or base >= number:
                    raise ValueError('base')
                receipt = applied.get(number)
                if receipt is None:
                    raise ValueError('missing receipt')
                operation, intent_data = receipt
                if number == 1:
                    load_approved(body)
                    if operation != 'bootstrap' or intent_data is not None:
                        raise ValueError('bootstrap receipt')
                    active = 1
                elif state == 'proposed':
                    if set(r) != set(_COMMON) | {'changes'} or base != active:
                        raise ValueError('proposal variant or base')
                    actual = jsonstrict.loads(materialize(_encode(records[base]), _encode(r['changes'])), _LIMIT)
                    if not _eq(actual, _snapshot(r)) or operation != 'propose':
                        raise ValueError('proposal materialization or receipt')
                elif state == 'rejected':
                    if set(r) != set(_COMMON) | {'proposal_revision'}:
                        raise ValueError('rejection variant')
                    proposal_value = r['proposal_revision']
                    if not isinstance(proposal_value, Decimal) or proposal_value != proposal_value.to_integral_value():
                        raise ValueError('rejection proposal type')
                    p = int(proposal_value)
                    if p not in records or records[p]['state'] != 'proposed' or p in disposed or records[p]['base_revision'] != base:
                        raise ValueError('rejection reference')
                    if not _eq(_snapshot(r), _snapshot(records[base])) or operation != 'reject':
                        raise ValueError('rejection materialization or receipt')
                    disposed.add(p)
                else:
                    load_approved(body)
                    if base != active:
                        raise ValueError('approval CAS')
                    if 'proposal_revision' in r:
                        p = int(r['proposal_revision'])
                        if p not in records or records[p]['state'] != 'proposed' or p in disposed or records[p]['base_revision'] != base:
                            raise ValueError('approval proposal')
                        actual = jsonstrict.loads(materialize(_encode(records[base]), _encode(records[p]['changes']), r['approved_change_ids']), _LIMIT)
                        if not _eq(actual, _snapshot(r)) or operation != 'approve':
                            raise ValueError('approval materialization or receipt')
                        disposed.add(p)
                    else:
                        target = int(r['restores_revision'])
                        if target >= base or target not in records or records[target]['state'] != 'approved':
                            raise ValueError('undo target')
                        if not _eq(_snapshot(records[target]), _snapshot(r)) or operation != 'undo':
                            raise ValueError('undo materialization or receipt')
                    active = number
                if number > 1:
                    if operation == 'propose':
                        intended = {'operation': operation, 'base_revision': base,
                                    'changes_json': intent_data.get('changes_json'),
                                    'author': r['author'], 'reason': r['reason']}
                        submitted_changes = jsonstrict.loads(intent_data.get('changes_json'), _LIMIT)
                        if not _eq(submitted_changes, r['changes']):
                            raise ValueError('proposal intent changes')
                    elif operation == 'approve':
                        intended = {'operation': operation, 'base_revision': base,
                                    'proposal_revision': int(r['proposal_revision']),
                                    'approved_change_ids': r['approved_change_ids'],
                                    'author': r['author'], 'reason': r['reason']}
                    elif operation == 'reject':
                        intended = {'operation': operation, 'proposal_revision': int(r['proposal_revision']),
                                    'author': r['author'], 'reason': r['reason']}
                    else:
                        intended = {'operation': operation, 'base_revision': base,
                                    'restores_revision': int(r['restores_revision']),
                                    'author': r['author'], 'reason': r['reason']}
                    if not _eq(intent_data, _plain(intended)):
                        raise ValueError('receipt intent mismatch')
                records[number] = r
            if set(applied) != set(records) or meta[0][2] != active:
                raise ValueError('pointer or receipt coverage')
            return records, active, disposed
        except sqlite3.OperationalError as exc:
            if getattr(exc, 'sqlite_errorcode', 0) & 255 in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise
            raise Corrupt('revision store integrity failure; stop and repair from verified backup') from exc
        except Exception as exc:
            if isinstance(exc, Corrupt):
                raise
            raise Corrupt('revision store integrity failure; stop and repair from verified backup') from exc

    def history(self):
        with self._connection() as db:
            db.execute('BEGIN')
            records, active, _ = self._audit(db)
            db.commit()
            return [_encode(records[n]) for n in sorted(records)], active

    def active(self):
        records, active = self.history()
        body = records[active - 1]
        load_approved(body)
        return body

    def reserve(self, submission_id, intent):
        """Durably bind a fresh one-use ID to its complete mutation intent.

        Intent is a JSON object (without consent credentials) containing operation
        and every mutation argument. Reusing an ID for other content is refused.
        """
        _id(submission_id)
        parsed = _intent(intent)
        encoded = _encode(parsed)
        if len(encoded.encode('utf-8')) > _LIMIT:
            raise Refused('intent_too_large')
        try:
            with self._connection() as db:
                db.execute('BEGIN IMMEDIATE')
                self._audit(db)
                if db.execute('SELECT 1 FROM submissions WHERE submission_id=?', (submission_id,)).fetchone():
                    raise Refused('submission_already_exists')
                db.execute("INSERT INTO submissions VALUES (?, 'pending', ?, ?, NULL, NULL)", (submission_id, parsed['operation'], encoded))
                db.commit()
        except (Refused, Corrupt):
            raise
        except sqlite3.Error as exc:
            raise UnknownOutcome('reservation outcome unknown') from exc

    def fence(self, submission_id):
        """Explicitly close an unexecuted reservation under the writer lock.

        A writer already holding the lock either commits first or rolls back first.
        A writer that arrives later sees the terminal receipt and cannot execute.
        This is distinct from the read-only reconcile operation.
        """
        _id(submission_id)
        try:
            with self._connection() as db:
                db.execute('BEGIN IMMEDIATE')
                self._audit(db)
                row = db.execute('SELECT status FROM submissions WHERE submission_id=?', (submission_id,)).fetchone()
                if row is None:
                    raise Refused('submission_not_reserved')
                if row[0] == 'pending':
                    db.execute("UPDATE submissions SET status='not-applied', detail='fenced' WHERE submission_id=?", (submission_id,))
                db.commit()
        except (Refused, Corrupt):
            raise
        except sqlite3.Error as exc:
            raise UnknownOutcome('fence outcome unknown') from exc

    def reconcile(self, submission_id):
        """Read-only exact-submission lookup; absence and pending mean unknown."""
        _id(submission_id)
        try:
            with self._connection() as db:
                db.execute('BEGIN')
                self._audit(db)
                row = db.execute('SELECT status,revision,detail FROM submissions WHERE submission_id=?', (submission_id,)).fetchone()
                db.commit()
                if row is None or row[0] == 'pending':
                    return {'status': 'unknown'}
                return {'status': row[0], 'revision': row[1], 'detail': row[2]}
        except sqlite3.Error:
            return {'status': 'unknown'}

    def known(self, submission_id):
        """Read-only: whether any receipt (pending or terminal) holds this ID."""
        _id(submission_id)
        with self._connection() as db:
            db.execute('BEGIN')
            self._audit(db)
            row = db.execute('SELECT 1 FROM submissions WHERE submission_id=?', (submission_id,)).fetchone()
            db.commit()
            return row is not None

    def _activate(self, snapshot):
        try:
            snapshot = _plain(snapshot)
            for entry in snapshot['rules'] + snapshot['source_defaults']:
                action = entry['action']
                if self.sound_available(self.installation, action['sound_id']) is not True:
                    raise Refused('sound_unavailable: ' + action['sound_id'])
                for device in action.get('delivery', {}).get('device_ids', []):
                    if self.device_available(self.installation, device) is not True:
                        raise Refused('device_unavailable: ' + device)
        except Refused:
            raise
        except Exception as exc:
            raise Refused('activation_unavailable') from exc

    def _consent(self, binding, proof):
        # Bind to installation; accept only an explicit positive verification.
        try:
            allowed = self.verify_consent(self.installation, binding, proof) is True
        except Exception:
            allowed = False
        if not allowed:
            raise Refused('explicit_consent_required')

    def _mutate(self, sid, operation, intent, build):
        _id(sid)
        expected = _plain(intent)
        try:
            with self._connection() as db:
                db.execute('BEGIN IMMEDIATE')
                records, active, disposed = self._audit(db)
                row = db.execute('SELECT status, intent FROM submissions WHERE submission_id=?', (sid,)).fetchone()
                if row is None:
                    raise Refused('submission_not_reserved')
                if row[1] is None:
                    # Only the applied bootstrap receipt has no intent (audited).
                    raise Refused('submission_already_terminal')
                if not _eq(jsonstrict.loads(row[1], _LIMIT), expected):
                    raise Refused('submission_intent_mismatch')
                if row[0] != 'pending':
                    raise Refused('submission_already_terminal')
                try:
                    r = build(records, active, disposed, len(records) + 1)
                    body = _encode(r)
                    if len(body.encode('utf-8')) > _LIMIT:
                        raise Refused('revision_too_large')
                    db.execute('INSERT INTO revisions VALUES (?, ?)', (len(records) + 1, body))
                    if r['state'] == 'approved':
                        db.execute('UPDATE metadata SET active=? WHERE singleton=1', (len(records) + 1,))
                    db.execute("UPDATE submissions SET status='applied',operation=?,revision=? WHERE submission_id=?", (operation, len(records) + 1, sid))
                    self._audit(db)
                except (Refused, ContractError, TypeError, ValueError) as exc:
                    # A refusal is terminal and durable; no revision is appended.
                    # build performs no writes, so these exceptions must precede
                    # the first INSERT. Integrity errors are not caught here.
                    if db.execute('SELECT count(*) FROM revisions').fetchone()[0] != len(records):
                        raise Corrupt('failure after revision insert') from exc
                    detail = str(exc) or 'invalid_input'
                    db.execute("UPDATE submissions SET status='not-applied',operation=?,detail=? WHERE submission_id=?", (operation, detail, sid))
                    db.commit()
                    raise Refused(detail) from exc
                _operation_point('before_commit')
                db.commit()
                _operation_point('after_commit')
                return len(records) + 1
        except (Refused, Corrupt):
            raise
        except sqlite3.Error as exc:
            raise UnknownOutcome('mutation outcome unknown; reconcile exact submission') from exc

    def propose(self, sid, base, changes_json, author, reason):
        def build(records, active, disposed, revision):
            _revision_number(base); _meta(author, reason)
            if base != active:
                raise Refused('stale_base')
            changes = jsonstrict.loads(changes_json, _LIMIT)
            snapshot = jsonstrict.loads(materialize(_encode(records[base]), _encode(changes)), _LIMIT)
            return _record(revision, base, 'proposed', author, reason, snapshot, changes=changes)
        if isinstance(changes_json, bytes):
            changes_json = changes_json.decode('utf-8')
        intent = {'operation': 'propose', 'base_revision': base, 'changes_json': changes_json,
                  'author': author, 'reason': reason}
        return self._mutate(sid, 'propose', intent, build)

    def approve(self, sid, base, proposal, selected_ids, author, reason, proof=None):
        # The materializer uses None to mean all changes for proposal creation;
        # approval must never inherit that meaning.
        if selected_ids is None:
            selected_ids = []
        else:
            selected_ids = deepcopy(selected_ids)
        def build(records, active, disposed, revision):
            _revision_number(base); _revision_number(proposal); _meta(author, reason)
            if base != active:
                raise Refused('stale_base')
            p = records.get(proposal)
            if not p or p['state'] != 'proposed':
                raise Refused('proposal_not_found')
            if proposal in disposed:
                raise Refused('proposal_disposed')
            if p['base_revision'] != base:
                raise Refused('stale_base')
            snapshot = jsonstrict.loads(materialize(_encode(records[base]), _encode(p['changes']), selected_ids), _LIMIT)
            binding = {'operation': 'approve', 'submission_id': sid, 'base_revision': base,
                       'proposal_revision': proposal, 'approved_change_ids': sorted(selected_ids)}
            self._consent(binding, proof)
            self._activate(snapshot)
            r = _record(revision, base, 'approved', author, reason, snapshot,
                        proposal_revision=proposal, approved_change_ids=list(selected_ids))
            load_approved(_encode(r))
            return r
        intent = {'operation': 'approve', 'base_revision': base, 'proposal_revision': proposal,
                  'approved_change_ids': selected_ids, 'author': author, 'reason': reason}
        return self._mutate(sid, 'approve', intent, build)

    def reject(self, sid, proposal, author, reason):
        def build(records, active, disposed, revision):
            _revision_number(proposal); _meta(author, reason)
            p = records.get(proposal)
            if not p or p['state'] != 'proposed':
                raise Refused('proposal_not_found')
            if proposal in disposed:
                raise Refused('proposal_disposed')
            base = int(p['base_revision'])
            return _record(revision, base, 'rejected', author, reason,
                           _snapshot(records[base]), proposal_revision=proposal)
        intent = {'operation': 'reject', 'proposal_revision': proposal, 'author': author, 'reason': reason}
        return self._mutate(sid, 'reject', intent, build)

    def undo(self, sid, base, target, author, reason, proof=None):
        def build(records, active, disposed, revision):
            _revision_number(base); _revision_number(target); _meta(author, reason)
            if active != base:
                raise Refused('stale_base')
            r = records.get(target)
            if target >= base or not r or r['state'] != 'approved':
                raise Refused('invalid_restore_target')
            binding = {'operation': 'undo', 'submission_id': sid, 'base_revision': base,
                       'restores_revision': target}
            self._consent(binding, proof)
            snapshot = _snapshot(r)
            self._activate(snapshot)
            out = _record(revision, base, 'approved', author, reason, snapshot, restores_revision=target)
            load_approved(_encode(out))
            return out
        intent = {'operation': 'undo', 'base_revision': base, 'restores_revision': target,
                  'author': author, 'reason': reason}
        return self._mutate(sid, 'undo', intent, build)
