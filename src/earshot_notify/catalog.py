"""Installation-local sound catalog. Inert library; no network or runtime entrypoint."""
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from importlib import resources
from pathlib import Path
import os
import sqlite3

from .media import MAX_BYTES, MEDIA_TYPE, MediaError, read_bounded, validate_wav
from .snapshot import slug

# IDs are permanent: editing a file requires a new ID, never changing a digest here.
STARTERS = {
    'school-bell': ('Synthetic school bell', 'd9302a6f617bf0de47fb803605b7f43825229a90a4b4905c4fdabdcda09a2ccd'),
    'chime': ('Synthetic three-note chime', 'af52244b43de03abcad349695089eaf69bb469bf6be275058b4f7eda2c2dd88c'),
    'deploy-whoosh': ('Synthetic deploy whoosh', 'e16e1e6955aec015dee00ea63efd985dc4637d1270a45aa1f9bc8be280d2ff1b'),
    'school-bell-v2': ('Synthetic electric school bell', 'f9fc2d3c59045c7cbb3984f127c360b7de11a631e77b669e3146ad77587731e7'),
}
# Legacy IDs were inserted directly before collision-safe upgrade binding existed.
LEGACY_STARTERS = frozenset(('school-bell', 'chime', 'deploy-whoosh'))


@dataclass(frozen=True)
class Result:
    sound_id: str
    status: str  # available, unavailable, invalid, unknown
    hint: str
    description: str = ''
    media_type: str = ''
    digest: str = ''
    data: bytes | None = None


class CollisionError(ValueError):
    pass


class CatalogUnresolvedError(RuntimeError):
    """Starter identity history is incomplete; restore authoritative catalog state."""


def _bindings_resolved(db):
    for asset_id in STARTERS.keys() - LEGACY_STARTERS:
        row = db.execute('SELECT sound_id FROM starter_seeds WHERE asset_id=?', (asset_id,)).fetchone()
        binding = db.execute('SELECT sound_id FROM starter_bindings WHERE asset_id=?', (asset_id,)).fetchone()
        if row is None or row[0] is None or binding != row:
            return False
    return True


class Catalog:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = self.directory / 'catalog.sqlite3'
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
        with self._connect() as db:
            # Serialize competing initializers and uploads while selecting permanent IDs.
            db.execute('BEGIN IMMEDIATE')
            had_sounds = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sounds'").fetchone() is not None
            had_bindings = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='starter_bindings'").fetchone() is not None
            had_seeds = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='starter_seeds'").fetchone() is not None
            if had_seeds and (not had_sounds or not had_bindings):
                raise sqlite3.DatabaseError('catalog schema incomplete')
            db.execute('CREATE TABLE IF NOT EXISTS sounds (id TEXT PRIMARY KEY, description TEXT NOT NULL, kind TEXT NOT NULL, media_type TEXT NOT NULL, digest TEXT NOT NULL, payload BLOB)')
            db.execute('CREATE TABLE IF NOT EXISTS starter_bindings (asset_id TEXT PRIMARY KEY, sound_id TEXT NOT NULL UNIQUE)')
            db.execute('CREATE TABLE IF NOT EXISTS starter_seeds (asset_id TEXT PRIMARY KEY, sound_id TEXT)')
            columns = {row[1] for row in db.execute('PRAGMA table_info(starter_seeds)')}
            if 'sound_id' not in columns:
                db.execute('ALTER TABLE starter_seeds ADD COLUMN sound_id TEXT')
                # The old marker never recorded an ID: preserve a present binding,
                # but retain NULL when historical identity cannot be established.
                db.execute('UPDATE starter_seeds SET sound_id=(SELECT sound_id FROM starter_bindings WHERE starter_bindings.asset_id=starter_seeds.asset_id)')
            for asset_id, (description, digest) in STARTERS.items():
                if db.execute('SELECT 1 FROM starter_seeds WHERE asset_id=?', (asset_id,)).fetchone():
                    continue
                if asset_id in LEGACY_STARTERS:
                    # Existing catalogs had already seeded these IDs. A missing row
                    # is not permission to repair or rebind it during migration.
                    if not had_sounds:
                        db.execute('INSERT INTO sounds VALUES (?, ?, ?, ?, ?, NULL)', (asset_id, description, 'packaged', MEDIA_TYPE, digest))
                    db.execute('INSERT INTO starter_seeds VALUES (?, ?)', (asset_id, asset_id))
                    continue
                binding = db.execute('SELECT sound_id FROM starter_bindings WHERE asset_id=?', (asset_id,)).fetchone()
                if binding:
                    db.execute('INSERT INTO starter_seeds VALUES (?, ?)', (asset_id, binding[0]))
                    continue
                # The previous collision-safe release always seeded v2 with its
                # binding. A missing binding in that schema is damage, not a new ID.
                if asset_id == 'school-bell-v2' and had_bindings:
                    db.execute('INSERT INTO starter_seeds VALUES (?, NULL)', (asset_id,))
                    continue
                candidate = asset_id
                suffix = 0
                while db.execute('SELECT 1 FROM sounds WHERE id=?', (candidate,)).fetchone():
                    suffix += 1
                    ending = '-' + str(suffix)
                    candidate = asset_id[:64-len(ending)] + ending
                db.execute('INSERT INTO sounds VALUES (?, ?, ?, ?, ?, NULL)', (candidate, description, 'packaged', MEDIA_TYPE, digest))
                db.execute('INSERT INTO starter_bindings VALUES (?, ?)', (asset_id, candidate))
                db.execute('INSERT INTO starter_seeds VALUES (?, ?)', (asset_id, candidate))

    @contextmanager
    def _connect(self):
        """One transaction on a connection that is always closed.

        sqlite3's own context manager only commits or rolls back; it never closes, so
        each call would hold a file descriptor until garbage collection (EARS-144 review).
        """
        # mode=rw prevents accidentally recreating a deleted store on read.
        db = sqlite3.connect(self.path.resolve().as_uri() + '?mode=rw', uri=True, timeout=5)
        try:
            with db:
                yield db
        finally:
            db.close()

    def upload(self, sound_id, description, source, media_type):
        """Validate bounded stream and atomically create a new immutable ID."""
        slug(sound_id, '/sound_id')
        if not isinstance(description, str) or not description.strip() or len(description.encode('utf-8')) > 256:
            raise ValueError('description must be nonempty and at most 256 UTF-8 bytes')
        data = read_bounded(source)
        validate_wav(data, media_type)
        digest = sha256(data).hexdigest()
        with self._connect() as db:
            try:
                db.execute('BEGIN IMMEDIATE')
                if not _bindings_resolved(db):
                    raise CatalogUnresolvedError('Catalog starter bindings unresolved; restore authoritative catalog.')
                if (sound_id in STARTERS or
                        db.execute('SELECT 1 FROM starter_bindings WHERE sound_id=?', (sound_id,)).fetchone()):
                    raise CollisionError('sound ID already bound; choose a new ID')
                db.execute('INSERT INTO sounds VALUES (?, ?, ?, ?, ?, ?)', (sound_id, description, 'upload', media_type, digest, data))
            except sqlite3.IntegrityError as exc:
                raise CollisionError('sound ID already bound; choose a new ID') from exc
        return self.preview(sound_id)

    def list(self):
        """Return an availability result per ID; database failure is explicit."""
        try:
            with self._connect() as db:
                db.execute('BEGIN')
                if not _bindings_resolved(db):
                    return [Result('', 'unknown', 'Catalog starter bindings unresolved; restore authoritative catalog.')]
                ids = [r[0] for r in db.execute('SELECT id FROM sounds ORDER BY id')]
        except (OSError, sqlite3.Error):
            return [Result('', 'unknown', 'Catalog unreadable; restore or repair installation storage.')]
        return [self.check(sound_id) for sound_id in ids]

    def check(self, sound_id):
        result = self.preview(sound_id)
        return Result(result.sound_id, result.status, result.hint, result.description, result.media_type, result.digest)

    def sound_available(self, sound_id):
        """Fail-closed boolean adapter for the landed resolver's callable port."""
        return self.check(sound_id).status == 'available'

    def preview(self, sound_id):
        slug(sound_id, '/sound_id')
        meta = ('', '', '')
        try:
            with self._connect() as db:
                db.execute('BEGIN')
                if not _bindings_resolved(db):
                    return Result(sound_id, 'unknown', 'Catalog starter bindings unresolved; restore authoritative catalog.')
                row = db.execute('SELECT description,kind,media_type,digest,length(payload) FROM sounds WHERE id=?', (sound_id,)).fetchone()
                if row is None:
                    return Result(sound_id, 'unavailable', 'Choose an existing ID or restore the catalog.')
                description, kind, media_type, digest, size = row
                meta = (description, media_type, digest)
                if kind == 'upload':
                    if size is None or size > MAX_BYTES:
                        return Result(sound_id, 'invalid', 'Restore the original upload from backup.', description, media_type, digest)
                    data = db.execute('SELECT payload FROM sounds WHERE id=?', (sound_id,)).fetchone()[0]
                elif kind == 'packaged':
                    binding = db.execute('SELECT asset_id FROM starter_bindings WHERE sound_id=?', (sound_id,)).fetchone()
                    asset_id = binding[0] if binding else sound_id
                    if (not binding and sound_id not in LEGACY_STARTERS):
                        return Result(sound_id, 'invalid', 'Restore the original catalog binding.', description, media_type, digest)
                    if asset_id not in STARTERS or digest != STARTERS[asset_id][1] or media_type != MEDIA_TYPE:
                        return Result(sound_id, 'invalid', 'Restore the original catalog and package.', description, media_type, digest)
                    try:
                        with resources.files('earshot_notify').joinpath('assets', asset_id + '.wav').open('rb') as stream:
                            data = read_bounded(stream)
                    except FileNotFoundError:
                        return Result(sound_id, 'unavailable', 'Reinstall the package containing the original asset.', description, media_type, digest)
                else:
                    return Result(sound_id, 'invalid', 'Restore the catalog from backup.', description, media_type, digest)
            if sha256(data).hexdigest() != digest:
                return Result(sound_id, 'invalid', 'Restore the exact original asset.', description, media_type, digest)
            validate_wav(data, media_type)
            return Result(sound_id, 'available', '', description, media_type, digest, data)
        except MediaError:
            return Result(sound_id, 'invalid', 'Restore the exact valid original asset.', *meta)
        except (OSError, sqlite3.Error, TypeError, ValueError):
            return Result(sound_id, 'unknown', 'Storage could not be checked; repair access and retry.', *meta)
