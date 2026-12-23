"""Check every packaged starter from an installed wheel, fresh and after a legacy upgrade.

Run with the installed wheel's interpreter, outside the checkout, so the package
under test is the wheel and not the source tree (EARS-164):

    "$VENV/bin/python" -I scripts/check_wheel_starters.py
"""
import sqlite3
import sys
import tempfile
from hashlib import sha256
from pathlib import Path

import earshot_notify
from earshot_notify import catalog
from earshot_notify.catalog import Catalog

if Path(earshot_notify.__file__).resolve().is_relative_to(Path(__file__).resolve().parents[1]):
    sys.exit('earshot_notify was imported from the checkout, not the installed wheel')


def check(c, expected):
    listed = {item.sound_id: item for item in c.list()}
    for sound_id, digest in expected.items():
        result = c.preview(sound_id)
        assert listed[sound_id].status == 'available', (sound_id, listed[sound_id].status)
        assert (result.status, result.media_type, result.digest) == ('available', catalog.MEDIA_TYPE, digest), (sound_id, result)
        assert sha256(result.data).hexdigest() == digest, sound_id


with tempfile.TemporaryDirectory() as root:
    every = {sound_id: digest for sound_id, (_, digest) in catalog.STARTERS.items()}
    check(Catalog(Path(root, 'fresh')), every)

    # A catalog written by the release before starter_bindings existed.
    legacy = Path(root, 'legacy')
    path = Catalog(legacy).path
    with sqlite3.connect(path) as db:
        db.execute('DROP TABLE starter_bindings')
        db.execute("DELETE FROM sounds WHERE id NOT IN (%s)" % ','.join('?' * len(catalog.LEGACY_STARTERS)), tuple(catalog.LEGACY_STARTERS))
    db.close()
    for _ in range(2):
        check(Catalog(legacy), every)

print(f'ok: {len(every)} starters previewable from the installed wheel, fresh and upgraded')
