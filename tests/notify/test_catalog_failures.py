from earshot_notify.catalog import Catalog


def test_packaged_missing_and_unreadable_are_distinct(tmp_path, monkeypatch):
    from earshot_notify import catalog as module
    c = Catalog(tmp_path/'catalog')
    real_files = module.resources.files
    class Asset:
        def __init__(self, error):
            self.error = error
        def joinpath(self, *args):
            return self
        def open(self, *args):
            raise self.error
    monkeypatch.setattr(module.resources, 'files', lambda package: Asset(FileNotFoundError()))
    assert c.check('chime').status == 'unavailable'
    monkeypatch.setattr(module.resources, 'files', lambda package: Asset(PermissionError()))
    assert c.check('chime').status == 'unknown'
    monkeypatch.setattr(module.resources, 'files', real_files)
    assert c.check('chime').status == 'available'


def test_invalid_packaged_asset_keeps_listing_metadata(tmp_path, monkeypatch):
    import io
    from earshot_notify import catalog as module
    c = Catalog(tmp_path/'catalog')
    class Oversized:
        def joinpath(self, *args):
            return self
        def open(self, *args):
            return io.BytesIO(b'\0' * (module.MAX_BYTES + 1))
    monkeypatch.setattr(module.resources, 'files', lambda package: Oversized())
    chime = {r.sound_id: r for r in c.list()}['chime']
    assert chime.status == 'invalid'
    assert chime.description == module.STARTERS['chime'][0]
    assert chime.digest == module.STARTERS['chime'][1]
    assert chime.media_type == module.MEDIA_TYPE


def test_connections_are_closed_without_gc(tmp_path):
    """sqlite3's context manager never closes; a leak exhausted a 64-FD limit by ~70 previews."""
    import gc
    import os
    c = Catalog(tmp_path/'catalog')
    fd_dir = '/proc/self/fd'
    if not os.path.isdir(fd_dir):
        import pytest
        pytest.skip('needs /proc/self/fd')
    gc.disable()
    try:
        before = len(os.listdir(fd_dir))
        for _ in range(200):
            assert c.preview('chime').status == 'available'
            c.list()
        assert len(os.listdir(fd_dir)) <= before + 2
    finally:
        gc.enable()
