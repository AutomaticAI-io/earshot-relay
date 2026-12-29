import io
import sqlite3
from hashlib import sha256
from importlib import resources

import pytest

from earshot_notify import catalog as module
from earshot_notify.catalog import Catalog, CollisionError

OLD = 'd9302a6f617bf0de47fb803605b7f43825229a90a4b4905c4fdabdcda09a2ccd'
NEW = 'f9fc2d3c59045c7cbb3984f127c360b7de11a631e77b669e3146ad77587731e7'


def assert_result(c, sound_id, data, digest):
    items = {x.sound_id: x for x in c.list()}
    assert items[sound_id].status == 'available'
    assert items[sound_id].media_type == 'audio/wav'
    assert items[sound_id].digest == digest
    r = c.preview(sound_id)
    assert (r.status, r.media_type, r.digest, r.data) == ('available', 'audio/wav', digest, data)


def test_upgrade_collision_and_restart(tmp_path, monkeypatch):
    old_starters = {k: v for k, v in module.STARTERS.items() if k in module.LEGACY_STARTERS}
    actual = module.STARTERS
    monkeypatch.setattr(module, 'STARTERS', old_starters)
    c = Catalog(tmp_path)
    old = c.preview('school-bell').data
    # Valid but distinct WAVs; pre-upgrade uploads can occupy arbitrarily many fallbacks.
    uploads = {}
    for i, sound_id in enumerate(('school-bell-v2', 'school-bell-v2-1', 'school-bell-v2-2')):
        data = bytearray(old)
        data[-2:] = bytes((i+1, 0))
        data = bytes(data)
        c.upload(sound_id, 'upload', io.BytesIO(data), 'audio/wav')
        uploads[sound_id] = data
    # The old release had no binding table.
    with sqlite3.connect(c.path) as db:
        db.execute('DROP TABLE starter_bindings')
        db.execute('DROP TABLE starter_seeds')
    monkeypatch.setattr(module, 'STARTERS', actual)
    new = resources.files('earshot_notify').joinpath('assets', 'school-bell-v2.wav').read_bytes()
    for _ in range(3):
        c = Catalog(tmp_path)
        assert_result(c, 'school-bell', old, OLD)
        assert_result(c, 'school-bell-v2-3', new, NEW)
        for sound_id, data in uploads.items():
            assert_result(c, sound_id, data, sha256(data).hexdigest())
            with pytest.raises(CollisionError):
                c.upload(sound_id, 'replace', io.BytesIO(new), 'audio/wav')
        with sqlite3.connect(c.path) as db:
            assert db.execute("SELECT sound_id FROM starter_bindings WHERE asset_id='school-bell-v2'").fetchone() == ('school-bell-v2-3',)


def test_fresh_and_old_upgrade_without_collision(tmp_path, monkeypatch):
    actual = module.STARTERS
    for name, is_upgrade in [('fresh', False), ('old', True)]:
        path = tmp_path / name
        if is_upgrade:
            monkeypatch.setattr(module, 'STARTERS', {k: v for k, v in actual.items() if k in module.LEGACY_STARTERS})
            old_catalog = Catalog(path)
            original = old_catalog.preview('school-bell').data
            with sqlite3.connect(old_catalog.path) as db:
                db.execute('DROP TABLE starter_bindings')
                db.execute('DROP TABLE starter_seeds')
            monkeypatch.setattr(module, 'STARTERS', actual)
        c = Catalog(path)
        old = resources.files('earshot_notify').joinpath('assets', 'school-bell.wav').read_bytes()
        new = resources.files('earshot_notify').joinpath('assets', 'school-bell-v2.wav').read_bytes()
        if is_upgrade:
            assert original == old
        for _ in range(2):
            c = Catalog(path)
            assert_result(c, 'school-bell', old, OLD)
            assert_result(c, 'school-bell-v2', new, NEW)
