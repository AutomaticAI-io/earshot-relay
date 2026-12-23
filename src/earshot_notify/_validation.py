import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import MappingProxyType
from uuid import UUID

from .errors import ContractError


def fail(path, code='invalid'):
    raise ContractError(path, code)


def obj(x, path, required, optional=()):
    if not isinstance(x, dict):
        fail(path, 'expected_object')
    for k in required:
        if k not in x:
            fail(path + '/' + k, 'required')
    for k in x:
        if k not in required and k not in optional:
            fail(path, 'unknown_field')


def text(x, path, limit=256):
    if not isinstance(x, str) or not x or len(x.encode('utf-8')) > limit:
        fail(path, 'invalid_string')
    return x


def integer(x, path, minimum=0):
    if not isinstance(x, Decimal) or x != x.to_integral_value() or x < minimum:
        fail(path, 'invalid_integer')
    return int(x)


def uuid(x, path):
    if not isinstance(x, str) or not re.fullmatch(r'[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}', x):
        fail(path, 'invalid_uuid')
    return str(UUID(x))


def timestamp(x, path):
    if not isinstance(x, str) or not re.fullmatch(r'\d{4}-\d\d-\d\d[Tt]\d\d:\d\d:\d\d(?:\.\d+)?(?:[Zz]|[+-]\d\d:\d\d)', x, re.ASCII):
        fail(path, 'invalid_time')
    offset = re.search(r'([+-])(\d\d):(\d\d)$', x)
    if offset and (int(offset.group(2)) > 23 or int(offset.group(3)) > 59):
        fail(path, 'invalid_time')
    # RFC 3339 5.7: second 60 is a leap second, valid only at 23:59:60 UTC on a month's last day.
    leap = x[17:19] == '60'
    candidate = x[:17] + '59' + x[19:] if leap else x
    try:
        moment = datetime.fromisoformat(candidate.replace('z', '+00:00').replace('Z', '+00:00'))
    except ValueError:
        fail(path, 'invalid_time')
    if leap:
        utc = moment.astimezone(timezone.utc)
        if (utc.hour, utc.minute) != (23, 59) or (utc + timedelta(days=1)).day != 1:
            fail(path, 'invalid_time')


# RFC 3986 URI-reference grammar (section 4.1), userinfo refused by contract.
_UNRES = r"A-Za-z0-9\-._~"
_SUB = r"!$&'()*+,;="
_PCT = r"%[0-9A-Fa-f]{2}"
_PCHAR = rf"(?:[{_UNRES}{_SUB}:@]|{_PCT})"
_SEG = rf"{_PCHAR}*"
_SEG_NZ = rf"{_PCHAR}+"
_SEG_NZ_NC = rf"(?:[{_UNRES}{_SUB}@]|{_PCT})+"
_QF = rf"(?:{_PCHAR}|[/?])*"
_DEC = r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"
_IPV4 = rf"{_DEC}\.{_DEC}\.{_DEC}\.{_DEC}"
_H16 = r"[0-9A-Fa-f]{1,4}"
_LS32 = rf"(?:{_H16}:{_H16}|{_IPV4})"
_IPV6 = "|".join([
    rf"(?:{_H16}:){{6}}{_LS32}",
    rf"::(?:{_H16}:){{5}}{_LS32}",
    rf"(?:{_H16})?::(?:{_H16}:){{4}}{_LS32}",
    rf"(?:(?:{_H16}:){{0,1}}{_H16})?::(?:{_H16}:){{3}}{_LS32}",
    rf"(?:(?:{_H16}:){{0,2}}{_H16})?::(?:{_H16}:){{2}}{_LS32}",
    rf"(?:(?:{_H16}:){{0,3}}{_H16})?::{_H16}:{_LS32}",
    rf"(?:(?:{_H16}:){{0,4}}{_H16})?::{_LS32}",
    rf"(?:(?:{_H16}:){{0,5}}{_H16})?::{_H16}",
    rf"(?:(?:{_H16}:){{0,6}}{_H16})?::",
])
_IP_LITERAL = rf"\[(?:{_IPV6}|[vV][0-9A-Fa-f]+\.[{_UNRES}{_SUB}:]+)\]"
_HOST = rf"(?:{_IP_LITERAL}|(?:[{_UNRES}{_SUB}]|{_PCT})*)"
_AUTHORITY = rf"{_HOST}(?::\d*)?"
_HIER = rf"(?://{_AUTHORITY}(?:/{_SEG})*|/(?:{_SEG_NZ}(?:/{_SEG})*)?|{_SEG_NZ}(?:/{_SEG})*|)"
_REL = rf"(?://{_AUTHORITY}(?:/{_SEG})*|/(?:{_SEG_NZ}(?:/{_SEG})*)?|{_SEG_NZ_NC}(?:/{_SEG})*|)"
_URI_REFERENCE = re.compile(
    rf"(?:[A-Za-z][A-Za-z0-9+.\-]*:{_HIER}|{_REL})(?:\?{_QF})?(?:#{_QF})?",
    re.ASCII,
)


def source(x, path):
    text(x, path, 512)
    if not _URI_REFERENCE.fullmatch(x):
        fail(path, 'invalid_uri')
    return x


def freeze(x):
    if isinstance(x, dict):
        return MappingProxyType({k: freeze(v) for k, v in x.items()})
    if isinstance(x, list):
        return tuple(freeze(v) for v in x)
    return x
