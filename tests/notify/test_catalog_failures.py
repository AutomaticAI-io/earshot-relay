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
