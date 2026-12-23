"""Installation-local source policy, serialized with the admission decision."""
import json
import math
from pathlib import Path


class PolicyError(ValueError):
    pass


def _unique(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise PolicyError('duplicate configuration member')
        out[key] = value
    return out


class SourcePolicy:
    """No source is enabled unless its exact URI has a valid entry.

    Decisions and rate history live in the witnessed admission ledger, so one
    SQLite writer serializes the check and its eventual decision commit.
    """
    strict_errors = True

    def __init__(self, installation, path):
        self.installation = installation
        self.path = Path(path)

    def _load(self, installation):
        if installation != self.installation:
            raise PolicyError('installation mismatch')
        with self.path.open('rb') as stream:
            raw = stream.read(65537)
        if len(raw) > 65536:
            raise PolicyError('configuration too large')
        try:
            config = json.loads(raw, object_pairs_hook=_unique,
                                parse_constant=lambda _: (_ for _ in ()).throw(PolicyError('invalid number')))
            if not isinstance(config, dict) or set(config) != {'version', 'installation', 'sources'}:
                raise PolicyError('invalid configuration')
            if config['version'] != 'notification-policy.v1' or config['installation'] != installation:
                raise PolicyError('invalid configuration')
            sources = config['sources']
            if not isinstance(sources, dict) or len(sources) > 256:
                raise PolicyError('invalid sources')
            for source, rule in sources.items():
                if not isinstance(source, str) or not source or len(source.encode('utf-8')) > 512:
                    raise PolicyError('invalid source')
                if not isinstance(rule, dict) or set(rule) != {'enabled', 'burst', 'window_seconds', 'coalesce_seconds'}:
                    raise PolicyError('invalid source policy')
                if type(rule['enabled']) is not bool:
                    raise PolicyError('invalid source enablement')
                for key, low, high in (('burst', 1, 1000), ('window_seconds', 1, 86400), ('coalesce_seconds', 0, 3600)):
                    if type(rule[key]) is not int or not low <= rule[key] <= high:
                        raise PolicyError('invalid source bounds')
            return sources
        except (ValueError, TypeError, UnicodeError, RecursionError) as exc:
            raise PolicyError('invalid configuration') from exc

    def source_enabled(self, installation, event):
        return self._load(installation).get(event.source, {}).get('enabled') is True

    def evaluate(self, db, installation, decision, source, now):
        rules = self._load(installation)
        rule = rules.get(source)
        if not rule or rule['enabled'] is not True:
            return 'policy_refused', {'reason': 'source_disabled'}
        if isinstance(now, bool) or not isinstance(now, (int, float)) or not math.isfinite(now) or not 0 < now < 1e12:
            raise PolicyError('clock unavailable')
        # Group on exact source + selected rule/default and action. No event body
        # or speech appears in this key or the ledger.
        from .admission import _json
        group = _json({'source': source, 'rule': decision.rule_id,
                       'default': decision.default_source, 'action': decision.action})
        from hashlib import sha256
        group = sha256(group.encode('utf-8')).hexdigest()
        recent = 0
        leader = None
        def history():
            for (encoded,) in db.execute("SELECT decision FROM admission_occurrences WHERE state='closed' AND decision IS NOT NULL"):
                data = json.loads(encoded)
                policy = data.get('policy')
                if isinstance(policy, dict) and policy.get('source') == source:
                    if type(policy.get('at')) not in (int, float) or not math.isfinite(policy['at']) or policy['at'] > now:
                        raise PolicyError('clock or history invalid')
                    yield policy
        for entry in history():
            if entry.get('result') == 'allowed':
                if now - entry['at'] < rule['window_seconds']:
                    recent += 1
                if entry.get('group') == group and now - entry['at'] < rule['coalesce_seconds']:
                    leader = max(leader, entry['at']) if leader is not None else entry['at']
        result = 'coalesced' if leader is not None else 'burst_limited' if recent >= rule['burst'] else 'allowed'
        suppressed = sum(1 for e in history() if leader is not None and e.get('group') == group
                         and e.get('result') == 'coalesced' and e['at'] >= leader)
        evidence = {'source': source, 'group': group, 'at': now, 'result': result,
                    'suppressed_count': suppressed + (result == 'coalesced')}
        return result, evidence
