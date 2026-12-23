import copy
import io
import json
from pathlib import Path

from earshot_notify import load_approved, parse_event, resolve
from earshot_notify.catalog import Catalog


def test_landed_resolver_boolean_port(tmp_path):
    vectors = json.loads((Path(__file__).parent / 'vectors.json').read_text())
    approved = copy.deepcopy(vectors['approved'])
    approved['rules'][0]['action']['sound_id'] = 'chime'
    snapshot = load_approved(json.dumps(approved))
    event = parse_event(json.dumps(vectors['valid_event']))
    catalog = Catalog(tmp_path/'catalog')
    assert resolve(snapshot, event, sound_available=catalog.sound_available).outcome == 'matched'
    catalog.path.unlink()
    assert resolve(snapshot, event, sound_available=catalog.sound_available).outcome == 'sound_unavailable'
