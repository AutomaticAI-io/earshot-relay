from dataclasses import InitVar, dataclass

from . import jsonstrict
from ._validation import fail, freeze, source, text, timestamp, uuid

_TOKEN = object()


@dataclass(frozen=True)
class Event:
    id: str
    source: str
    type: str
    data: object
    subject: str
    correlationid: str
    causationid: str | None
    _token: InitVar[object] = None

    def __post_init__(self, _token):
        if _token is not _TOKEN:
            raise TypeError('Event must be created by parse_event')


def parse_event(value):
    e = jsonstrict.loads(value, 65536)
    if not isinstance(e, dict):
        fail('', 'expected_object')
    for field in ('id', 'source', 'type', 'time', 'subject', 'correlationid', 'data'):
        if field not in e:
            fail('/' + field, 'required')
    ident = uuid(e['id'], '/id')
    source(e['source'], '/source')
    text(e['type'], '/type')
    if '*' in e['type']:
        fail('/type', 'invalid_type')
    timestamp(e['time'], '/time')
    text(e['subject'], '/subject', 512)
    correlationid = uuid(e['correlationid'], '/correlationid')
    causationid = None
    if e.get('causationid') is not None:
        causationid = uuid(e['causationid'], '/causationid')
    if 'specversion' in e and e['specversion'] != '1.0':
        fail('/specversion', 'unsupported_version')
    if not isinstance(e['data'], dict):
        fail('/data', 'expected_object')
    def depth(v, n):
        if n > 16:
            fail('/data', 'too_deep')
        if isinstance(v, dict):
            for c in v.values():
                if isinstance(c, (dict, list)):
                    depth(c, n + 1)
        elif isinstance(v, list):
            for c in v:
                if isinstance(c, (dict, list)):
                    depth(c, n + 1)
    depth(e['data'], 1)
    return Event(ident, e['source'], e['type'], freeze(e['data']), e['subject'], correlationid, causationid, _TOKEN)
