import io
import sqlite3
import struct
import wave
from hashlib import sha256

import pytest

from earshot_notify.catalog import Catalog, CatalogUnresolvedError, CollisionError, STARTERS
from earshot_notify.media import MAX_BYTES, MediaError, validate_wav
from earshot_notify.snapshot import slug


def pcm(seconds=1, rate=8000, channels=1, width=2):
    b = io.BytesIO()
    with wave.open(b, 'wb') as w:
        w.setparams((channels, width, rate, 0, 'NONE', 'not compressed'))
        w.writeframes(b'\0' * (seconds * rate * channels * width))
    return b.getvalue()


def test_packaged_and_upload_consumption_and_isolation(tmp_path):
    a, b = Catalog(tmp_path/'a'), Catalog(tmp_path/'b')
    assert {x.sound_id for x in a.list()} == set(STARTERS)
    for item in a.list():
        slug(item.sound_id, '/sound_id')
        result = a.preview(item.sound_id)
        assert result.status == 'available' and sha256(result.data).hexdigest() == result.digest
        with wave.open(io.BytesIO(result.data)) as w:
            assert w.readframes(w.getnframes())
    data = pcm()
    assert a.upload('custom', 'Custom', io.BytesIO(data), 'audio/wav').data == data
    assert b.check('custom').status == 'unavailable'
    assert Catalog(tmp_path/'a').preview('custom').data == data
    assert a.sound_available('custom') is True
    assert a.sound_available('missing') is False
    with pytest.raises(CollisionError):
        a.upload('custom', 'Replace', io.BytesIO(pcm(2)), 'audio/wav')
    with pytest.raises(CollisionError):
        a.upload('chime', 'Replace', io.BytesIO(data), 'audio/wav')
    assert a.preview('custom').data == data


def test_limits_and_rejection_never_publishes(tmp_path):
    c = Catalog(tmp_path/'a')
    exact = pcm(5, 48000, 2, 2)
    assert len(exact) == MAX_BYTES
    assert c.upload('max', 'Exact limit', io.BytesIO(exact), 'audio/wav').data == exact
    for i, (data, typ) in enumerate([(b'', 'audio/wav'), (pcm()[:-1], 'audio/wav'),
             (b'RIFF'+b'x'*100, 'audio/wav'), (pcm(), 'audio/mpeg'),
             (pcm(6), 'audio/wav'), (exact+b'X', 'audio/wav'),
             (pcm()+b'X', 'audio/wav')]):
        with pytest.raises(MediaError):
            c.upload('bad'+str(i), 'bad', io.BytesIO(data), typ)
        assert c.check('bad'+str(i)).status == 'unavailable'
    class Interrupted:
        def read(self, n):
            raise OSError('interrupted')
    with pytest.raises(OSError):
        c.upload('interrupted', 'bad', Interrupted(), 'audio/wav')
    assert c.check('interrupted').status == 'unavailable'


def test_riff_odd_pcm_padding_upload_and_preview(tmp_path):
    c = Catalog(tmp_path/'catalog')
    # One unsigned 8-bit mono PCM frame. The data chunk's size excludes the
    # alignment byte; RIFF's size includes it. Pad content is unspecified.
    header = struct.pack('<4sI4s4sIHHIIHH4sI', b'RIFF', 38, b'WAVE',
                         b'fmt ', 16, 1, 1, 8000, 8000, 1, 8, b'data', 1)
    padded = header + b'\x80\xa5'
    assert len(padded) == 46 and struct.unpack_from('<I', padded, 4)[0] == len(padded)-8
    assert struct.unpack_from('<I', padded, 40)[0] == 1
    malformed = {
        'missing-pad': padded[:-1],
        'missing-pad-riff-adjusted': padded[:4] + struct.pack('<I', 37) + padded[8:-1],
        'riff-excludes-pad': padded[:4] + struct.pack('<I', 37) + padded[8:],
        'data-includes-pad': padded[:40] + struct.pack('<I', 2) + padded[44:] + b'\0',
        'extra-pad': padded + b'\0',
    }
    for sound_id, data in malformed.items():
        with pytest.raises(MediaError):
            c.upload(sound_id, 'Malformed', io.BytesIO(data), 'audio/wav')
        assert c.preview(sound_id).status == 'unavailable'
        assert not c.sound_available(sound_id)
        assert sound_id not in {item.sound_id for item in c.list()}
    result = c.upload('odd-frame', 'One frame', io.BytesIO(padded), 'audio/wav')
    assert result.status == 'available' and result.data == padded
    preview = Catalog(tmp_path/'catalog').preview('odd-frame')
    assert preview.status == 'available' and preview.data == padded
    assert preview.digest == sha256(padded).hexdigest()
    assert c.sound_available('odd-frame')
    with wave.open(io.BytesIO(preview.data), 'rb') as decoded:
        assert decoded.getnframes() == 1 and decoded.readframes(2) == b'\x80'


def test_corruption_and_unknown_are_distinct(tmp_path, monkeypatch):
    c = Catalog(tmp_path/'a')
    c.upload('u', 'Uploaded', io.BytesIO(pcm()), 'audio/wav')
    with sqlite3.connect(c.path) as db:
        db.execute('UPDATE sounds SET payload=? WHERE id=?', (b'bad', 'u'))
    assert c.check('u').status == 'invalid'
    assert c.preview('u').data is None
    with sqlite3.connect(c.path) as db:
        db.execute("UPDATE sounds SET digest=? WHERE id='chime'", ('0'*64,))
    assert c.check('chime').status == 'invalid'
    assert c.check('school-bell').status == 'available'
    def broken():
        raise OSError('offline')
    monkeypatch.setattr(c, '_connect', broken)
    assert c.check('school-bell').status == 'unknown'
    assert c.list()[0].status == 'unknown'
    assert not c.sound_available('school-bell')


def test_old_id_cannot_be_rebound_on_package_upgrade(tmp_path, monkeypatch):
    c = Catalog(tmp_path/'a')
    original = c.preview('chime')
    monkeypatch.setitem(STARTERS, 'chime', ('changed', '0'*64))
    upgraded = Catalog(tmp_path/'a')
    result = upgraded.preview('chime')
    assert result.status == 'invalid' and result.data is None
    with sqlite3.connect(c.path) as db:
        assert db.execute("SELECT digest FROM sounds WHERE id='chime'").fetchone()[0] == original.digest


def test_deleted_seed_remains_reserved_against_upload(tmp_path):
    c = Catalog(tmp_path)
    with sqlite3.connect(c.path) as db:
        db.execute("DELETE FROM sounds WHERE id IN ('chime', 'school-bell-v2')")
    c = Catalog(tmp_path)
    for name in ('chime', 'school-bell-v2'):
        assert c.check(name).status == 'unavailable'
        with pytest.raises(CollisionError):
            c.upload(name, 'replacement', io.BytesIO(pcm()), 'audio/wav')


@pytest.mark.parametrize('mutation', ['delete', 'redirect'])
def test_missing_or_changed_required_binding_fails_closed_across_reopen(tmp_path, mutation):
    c = Catalog(tmp_path)
    with sqlite3.connect(c.path) as db:
        assert db.execute("SELECT sound_id FROM starter_seeds WHERE asset_id='school-bell-v2'").fetchone() == ('school-bell-v2',)
        if mutation == 'delete':
            db.execute("DELETE FROM starter_bindings WHERE asset_id='school-bell-v2'")
        else:
            db.execute("UPDATE starter_bindings SET sound_id='different' WHERE asset_id='school-bell-v2'")
    for _ in range(2):
        c = Catalog(tmp_path)
        assert c.check('school-bell-v2').status == 'unknown'
        assert c.list()[0].status == 'unknown'
        assert not c.sound_available('school-bell-v2')
        with pytest.raises(CatalogUnresolvedError):
            c.upload('not-a-guessed-prefix', 'unsafe', io.BytesIO(pcm()), 'audio/wav')


def test_pre_marker_migration_does_not_repair_missing_seed_or_binding(tmp_path):
    c = Catalog(tmp_path)
    with sqlite3.connect(c.path) as db:
        db.execute('DROP TABLE starter_seeds')
        db.execute("DELETE FROM sounds WHERE id='chime'")
        db.execute("DELETE FROM starter_bindings WHERE asset_id='school-bell-v2'")
    c = Catalog(tmp_path)
    assert c.check('chime').status == 'unknown'
    with pytest.raises(CatalogUnresolvedError):
        c.upload('arbitrary', 'replacement', io.BytesIO(pcm()), 'audio/wav')
    with sqlite3.connect(c.path) as db:
        assert db.execute("SELECT sound_id FROM starter_bindings WHERE asset_id='school-bell-v2'").fetchone() is None
        assert db.execute("SELECT count(*) FROM sounds WHERE id LIKE 'school-bell-v2%'").fetchone() == (1,)
    assert Catalog(tmp_path).check('chime').status == 'unknown'


def test_marker_upgrade_records_existing_binding_or_retains_unknown(tmp_path):
    for missing in (False, True):
        directory = tmp_path / str(missing)
        c = Catalog(directory)
        with sqlite3.connect(c.path) as db:
            db.execute('DROP TABLE starter_seeds')
            db.execute('CREATE TABLE starter_seeds (asset_id TEXT PRIMARY KEY)')
            db.executemany('INSERT INTO starter_seeds VALUES (?)', [(name,) for name in STARTERS])
            if missing:
                db.execute("DELETE FROM starter_bindings WHERE asset_id='school-bell-v2'")
        c = Catalog(directory)
        with sqlite3.connect(c.path) as db:
            assert db.execute("SELECT sound_id FROM starter_seeds WHERE asset_id='school-bell-v2'").fetchone() == ((None,) if missing else ('school-bell-v2',))
        assert c.check('school-bell-v2').status == ('unknown' if missing else 'available')


def test_initial_seed_transaction_rolls_back_on_binding_failure(tmp_path, monkeypatch):
    path = tmp_path / 'catalog.sqlite3'
    tmp_path.mkdir(exist_ok=True)
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE sounds (id TEXT PRIMARY KEY, description TEXT NOT NULL, kind TEXT NOT NULL, media_type TEXT NOT NULL, digest TEXT NOT NULL, payload BLOB)')
        db.execute('CREATE TABLE starter_bindings (asset_id TEXT PRIMARY KEY, sound_id TEXT NOT NULL UNIQUE)')
        db.execute("CREATE TRIGGER stop_binding BEFORE INSERT ON starter_bindings BEGIN SELECT RAISE(ABORT, 'fixture'); END")
    monkeypatch.setitem(STARTERS, 'new-fixture', ('fixture', '0' * 64))
    with pytest.raises(sqlite3.IntegrityError):
        Catalog(tmp_path)
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT count(*) FROM sounds WHERE id='new-fixture'").fetchone() == (0,)
        assert db.execute("SELECT count(*) FROM sqlite_master WHERE name='starter_seeds'").fetchone() == (0,)
        db.execute('DROP TRIGGER stop_binding')
    Catalog(tmp_path)
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT sound_id FROM starter_bindings WHERE asset_id='new-fixture'").fetchone() == ('new-fixture',)
        assert db.execute("SELECT asset_id FROM starter_seeds WHERE asset_id='new-fixture'").fetchone() == ('new-fixture',)
