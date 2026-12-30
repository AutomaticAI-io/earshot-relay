"""Mapped object delivery behind an installation-owned fenced capability.

No capability is installed here. The injected owner must serialize revocation,
selection/eligibility and existing producer authorization with its entire effect:
``effect(envelope)`` must revalidate the exact binding and write the single key
while holding that same authority fence. It may return ``refused`` only before
any possible write; an uncertain result or exception is never retried. A shared
bucket channel alone is not evidence of exclusive seat delivery.
"""
from dataclasses import dataclass
from enum import Enum
from hashlib import sha256
import json
import re
import uuid

from .media import MAX_BYTES, MediaError, validate_wav
from .snapshot import action as validate_action


class Route(Enum):
    NORMAL_OBJECT = 'normal-object'
    ALARM_OBJECT = 'alarm-object'


@dataclass(frozen=True)
class Binding:
    """Opaque authority-owned identity and epoch; neither alone grants authority."""
    identity: str
    revision: str
    route: Route
    channel: str
    public: bool
    exclusive: bool


@dataclass(frozen=True)
class Envelope:
    action_json: bytes
    binding: Binding
    sound_id: str
    urgency: str
    speech_policy: str
    speech: str | None
    digest: str
    media_type: str
    data: bytes
    key: str


class MappedObjectAdapter:
    """Pure preparation followed by exactly one authority-owned fenced effect."""
    def __init__(self, capability):
        self.capability = capability

    def prepare(self, action, asset, speech, allow_public_speech):
        action_json = json.dumps(action, sort_keys=True, separators=(',', ':'),
                                 ensure_ascii=True, allow_nan=False).encode('ascii')
        selected = json.loads(action_json)
        validate_action(selected, '/action')
        if selected.get('delivery', {'policy': 'seat'}) != {'policy': 'seat'}:
            return None, 'target_refused'
        route = Route.ALARM_OBJECT if selected['urgency'] == 'alarm' else Route.NORMAL_OBJECT
        if (asset.status != 'available' or asset.sound_id != selected['sound_id'] or
                type(asset.data) is not bytes or not 0 < len(asset.data) <= MAX_BYTES or
                type(asset.digest) is not str or sha256(asset.data).hexdigest() != asset.digest):
            return None, 'sound_invalid'
        try:
            validate_wav(asset.data, asset.media_type)
        except (MediaError, TypeError, ValueError):
            return None, 'sound_invalid'
        binding = self.capability.prepare(action_json, route)
        if (type(binding) is not Binding or binding.route is not route or
                type(binding.identity) is not str or not binding.identity or len(binding.identity) > 512 or
                type(binding.revision) is not str or not binding.revision or len(binding.revision) > 512 or
                type(binding.channel) is not str or not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,31}', binding.channel) or
                type(binding.public) is not bool or binding.exclusive is not True or
                (route is Route.ALARM_OBJECT and binding.channel != 'alarm') or
                (route is Route.NORMAL_OBJECT and binding.channel in ('alarm', 'replies'))):
            return None, 'target_refused'
        if speech is not None and binding.public and not allow_public_speech:
            return None, 'privacy_refused'
        if selected['speech'] != 'none' or speech is not None:
            return None, 'adapter_refused'
        key = binding.channel + '/' + uuid.uuid4().hex + '.wav'
        return Envelope(action_json, binding, selected['sound_id'], selected['urgency'],
                        selected['speech'], speech, asset.digest, asset.media_type, asset.data, key), None

    def send(self, envelope):
        return self.capability.effect(envelope)
