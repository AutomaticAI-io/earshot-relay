import io
import sqlite3
import struct
import wave
from hashlib import sha256

import pytest

from earshot_notify.catalog import Catalog, CollisionError, STARTERS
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
