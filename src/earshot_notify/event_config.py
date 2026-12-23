"""Optional installation-local event store and explicit principal/source grants."""
from __future__ import annotations

import json
import os
from pathlib import Path

from .admission import AdmissionStore
from .store import RevisionStore


class EventService:
    def __init__(self, store, grants):
        self.store = store
        self.grants = grants

    def authorize(self, principal, source):
        return source in self.grants.get(principal, ())


def load_config(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or set(data) != {"installation", "database", "witness", "grants"}:
        raise ValueError("invalid event configuration")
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
    store_options = {"policy": policy, "sound_available": sound_available}
    store = (AdmissionStore.initialize(revisions, data["witness"], **store_options) if initialize
             else AdmissionStore(revisions, data["witness"], **store_options))
    return EventService(store, grants)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Initialize admission in an existing revision store")
    parser.add_argument("config")
    args = parser.parse_args()
    open_events(args.config, initialize=True)
    print('{"status":"initialized"}')
