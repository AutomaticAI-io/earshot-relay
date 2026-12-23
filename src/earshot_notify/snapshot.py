import re
from dataclasses import InitVar, dataclass

from . import jsonstrict
from ._validation import fail, freeze, integer, obj, source, text, timestamp, uuid

_TOKEN = object()


@dataclass(frozen=True)
class ApprovedSnapshot:
    revision: int
    rules: tuple
    source_defaults: tuple
    _token: InitVar[object] = None

    def __post_init__(self, _token):
        if _token is not _TOKEN:
            raise TypeError('ApprovedSnapshot must be created by load_approved')


def slug(v, p):
    if not isinstance(v, str) or not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,63}', v):
        fail(p, 'invalid_slug')


def action(a, p):
    obj(a, p, ('sound_id', 'speech', 'urgency'), ('delivery',))
    slug(a['sound_id'], p + '/sound_id')
    if a['speech'] not in ('none', 'title', 'summary'):
        fail(p + '/speech')
    if a['urgency'] not in ('normal', 'alarm'):
        fail(p + '/urgency')
    if 'delivery' in a:
        d = a['delivery']
        obj(d, p + '/delivery', ('policy',), ('device_ids',))
        if d['policy'] not in ('seat', 'broadcast', 'devices'):
            fail(p + '/delivery/policy')
        if d['policy'] == 'devices':
            ids = d.get('device_ids')
            if not isinstance(ids, list) or not 1 <= len(ids) <= 64:
                fail(p + '/delivery/device_ids')
            normalized = [uuid(v, p + '/delivery/device_ids') for v in ids]
            if len(set(normalized)) != len(ids):
                fail(p + '/delivery/device_ids', 'duplicate')
            ids[:] = normalized
        elif 'device_ids' in d:
            fail(p + '/delivery/device_ids', 'unknown_field')


def rule(r, p):
    obj(r, p, ('id', 'match', 'action'), ('enabled',))
    slug(r['id'], p + '/id')
    if 'enabled' in r and not isinstance(r['enabled'], bool):
        fail(p + '/enabled')
    m = r['match']
    obj(m, p + '/match', (), ('source', 'type', 'data'))
    if 'source' in m:
        source(m['source'], p + '/match/source')
    if 'type' in m:
        text(m['type'], p + '/match/type')
    predicates = m.get('data', [])
    if not isinstance(predicates, list) or len(predicates) > 16:
        fail(p + '/match/data')
    if not ('source' in m or 'type' in m or predicates):
        fail(p + '/match', 'empty_match')
    seen = set()
    for i, pred in enumerate(predicates):
        q = p + f'/match/data/{i}'
        obj(pred, q, ('path', 'equals'))
        path = pred['path']
        if not isinstance(path, list) or not 1 <= len(path) <= 8:
            fail(q + '/path')
        for part in path:
            text(part, q + '/path')
        if tuple(path) in seen:
            fail(q + '/path', 'duplicate')
        seen.add(tuple(path))
        if isinstance(pred['equals'], (dict, list)):
            fail(q + '/equals')
        if isinstance(pred['equals'], str):
            text(pred['equals'], q + '/equals')
    action(r['action'], p + '/action')


def load_approved(value):
    x = jsonstrict.loads(value, 1048576)
    common = ('version', 'revision', 'base_revision', 'author', 'reason', 'state', 'created_at', 'rules', 'source_defaults')
    optional = ('proposal_revision', 'approved_change_ids', 'restores_revision')
    obj(x, '', common, optional)
    if x['version'] != 'sound-map.v1':
        fail('/version', 'unsupported_version')
    if x['state'] != 'approved':
        fail('/state', 'not_approved')
    rev = integer(x['revision'], '/revision', 1)
    base = integer(x['base_revision'], '/base_revision')
    if base >= rev:
        fail('/base_revision')
    text(x['author'], '/author'); text(x['reason'], '/reason'); timestamp(x['created_at'], '/created_at')
    if rev == 1:
        if base != 0 or any(k in x for k in optional) or x['rules'] != [] or x['source_defaults'] != []:
            fail('', 'invalid_bootstrap')
    elif 'restores_revision' in x:
        if 'proposal_revision' in x or 'approved_change_ids' in x:
            fail('', 'invalid_variant')
        restore = integer(x['restores_revision'], '/restores_revision', 1)
        if restore > base or base == 0:
            fail('', 'invalid_variant')
    else:
        if 'proposal_revision' not in x or 'approved_change_ids' not in x or base == 0:
            fail('', 'invalid_variant')
        proposal = integer(x['proposal_revision'], '/proposal_revision', 1)
        if not base < proposal < rev:
            fail('/proposal_revision')
        ids = x['approved_change_ids']
        if not isinstance(ids, list) or not ids:
            fail('/approved_change_ids')
        for i in ids:
            slug(i, '/approved_change_ids')
        if len(set(ids)) != len(ids):
            fail('/approved_change_ids', 'duplicate')
    if not isinstance(x['rules'], list) or len(x['rules']) > 1000:
        fail('/rules')
    seen = set()
    for i, r in enumerate(x['rules']):
        rule(r, f'/rules/{i}')
        if r['id'] in seen:
            fail(f'/rules/{i}/id', 'duplicate')
        seen.add(r['id'])
    defaults = x['source_defaults']
    if not isinstance(defaults, list):
        fail('/source_defaults')
    seen = set()
    for i, d in enumerate(defaults):
        p = f'/source_defaults/{i}'
        obj(d, p, ('source', 'action'))
        source(d['source'], p + '/source'); action(d['action'], p + '/action')
        if d['source'] in seen:
            fail(p + '/source', 'duplicate')
        seen.add(d['source'])
    return ApprovedSnapshot(rev, freeze(x['rules']), freeze(defaults), _TOKEN)
