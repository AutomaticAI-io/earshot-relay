"""Optional installation-local event store and explicit principal/source grants."""
from __future__ import annotations

import json
import os
from pathlib import Path

from .admission import AdmissionStore
from .store import RevisionStore


class EventService:
    def __init__(self, store, grants, catalog=None):
        self.store = store
        self.grants = grants
        self.catalog = catalog

    def authorize(self, principal, source):
        return source in self.grants.get(principal, ())


def load_config(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not {"installation", "database", "witness", "grants"} <= set(data) or set(data) - {"installation", "database", "witness", "grants", "policy", "catalog"}:
        raise ValueError("invalid event configuration")
    if ('policy' in data) != ('catalog' in data):
        raise ValueError("policy and catalog must be configured together")
    if any(not isinstance(data[k], str) or not data[k] for k in ('policy', 'catalog') if k in data):
        raise ValueError("invalid notification configuration")
    if any(not isinstance(data[k], str) or not data[k] for k in ("installation", "database", "witness")):
        raise ValueError("invalid event configuration")
    if not isinstance(data["grants"], dict):
        raise ValueError("invalid event grants")
    grants = {}
    for principal, sources in data["grants"].items():
        if (not isinstance(principal, str) or not principal or not isinstance(sources, list)
                or any(not isinstance(s, str) or not s for s in sources)):
            raise ValueError("invalid event grants")
        grants[principal] = frozenset(sources)
    return data, grants


def open_events(path, *, revisions=None, initialize=False, policy=None, sound_available=None):
    data, grants = load_config(path)
    if revisions is None:
        revisions = RevisionStore(data["database"], data["installation"])
    elif (revisions.installation != data["installation"]
          or os.path.realpath(revisions.path) != os.path.realpath(data["database"])):
        raise ValueError("event and map stores must match")
    catalog = None
    if 'policy' in data:
        if policy is not None or sound_available is not None:
            raise ValueError('configured notification ports cannot be overridden')
        from .policy import SourcePolicy
        from .catalog import Catalog
        policy = SourcePolicy(data['installation'], data['policy'])
        policy._load(data['installation'])
        if not (Path(data['catalog']) / 'catalog.sqlite3').is_file():
            raise ValueError('notification catalog unavailable')
        catalog = Catalog(data['catalog'])
        sound_available = lambda installation, sound_id: installation == data['installation'] and catalog.sound_available(sound_id)
    store_options = {"policy": policy, "sound_available": sound_available}
    store = (AdmissionStore.initialize(revisions, data["witness"], **store_options) if initialize
             else AdmissionStore(revisions, data["witness"], **store_options))
    if catalog is not None:
        # Approval and admission must consult the same installation catalog.
        # Bind only after configuration and the witnessed store both validate.
        revisions.sound_available = sound_available
    return EventService(store, grants, catalog)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Initialize admission in an existing revision store")
    parser.add_argument("config")
    args = parser.parse_args()
    open_events(args.config, initialize=True)
    print('{"status":"initialized"}')
