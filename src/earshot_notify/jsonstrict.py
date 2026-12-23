import json
import re
from decimal import Decimal, InvalidOperation

from .errors import ContractError


_ZERO = re.compile(r'-?0*(?:\.0*)?(?:[eE][+-]?\d+)?')


def _number(token):
    if _ZERO.fullmatch(token) and any(c.isdigit() for c in token.split('e')[0].split('E')[0]):
        return Decimal(0)
    try:
        n = Decimal(token)
        digits = n.as_tuple().digits
        if not n:
            return Decimal(0)
        if len(digits) > 100 or not -100 <= n.adjusted() <= 100:
            raise ContractError('', 'number_out_of_range')
        return n
    except ContractError:
        raise
    except (InvalidOperation, ValueError):
        raise ContractError('', 'invalid_number') from None


def _pairs(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ContractError('', 'duplicate_key')
        out[key] = value
    return out


def loads(value, limit):
    if not isinstance(value, (str, bytes)):
        raise TypeError('JSON input must be bytes or str')
    try:
        raw = value.encode('utf-8') if isinstance(value, str) else value
        if len(raw) > limit:
            raise ContractError('', 'too_large')
        text = raw.decode('utf-8')
        def bad_constant(_):
            raise ContractError('', 'invalid_number')
        result = json.loads(text, parse_int=_number, parse_float=_number,
                            parse_constant=bad_constant, object_pairs_hook=_pairs)
        def scalar_strings(x):
            if isinstance(x, str):
                x.encode('utf-8')
            elif isinstance(x, dict):
                for k, v in x.items():
                    scalar_strings(k)
                    scalar_strings(v)
            elif isinstance(x, list):
                for v in x:
                    scalar_strings(v)
        scalar_strings(result)
        return result
    except ContractError:
        raise
    except (UnicodeError, ValueError, RecursionError):
        raise ContractError('', 'invalid_json') from None


def json_equal(a, b):
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(json_equal(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(json_equal(x, y) for x, y in zip(a, b))
    return a == b
