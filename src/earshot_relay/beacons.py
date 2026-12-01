"""Beacon validation: the phone's receipt JSON (`core/Beacon.kt` in the app), checked before it is stored.

Ported from the operator's beacon proxy. Required: channel, phase, at, device, app_version. The five playback
phases also need key (under that channel) and last_modified. `heartbeat` is accepted for forward compatibility
(buyer builds do not send it). Operator-only telemetry (audio, channels, incall, call) and unknown fields are dropped.
Stricter than the proxy in two ways, because a leaked beacon URL must not be able to break the relay or the
operator's terminal: timestamps must fall in 2000-2100, and device and app_version may not hold control characters.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timezone

from .keys import CHANNEL_RE

PLAYBACK_PHASES = ("detected", "started", "finished", "failed", "missed")
HEARTBEAT = "heartbeat"
PHASE_ORDER = {"detected": 1, "started": 2, "finished": 3, "failed": 3, "missed": 3}
MAX_SKEW_MS = 86_400_000
MAX_BODY_BYTES = 4096
RFC3339_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,9})?(Z|[+-]\d{2}:\d{2})$")
# C0, DEL and C1 controls. Beacon text reaches the operator's terminal (`earshot-relay receipt`, `status`), so an
# escape sequence in a forged beacon must never survive.
CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
# Timestamps outside this window are refused: no real phone or bucket reports them, and near datetime.min/max the
# skew correction (at - clock_skew_ms) would overflow.
EARLIEST = datetime(2000, 1, 1, tzinfo=timezone.utc)
LATEST = datetime(2100, 1, 1, tzinfo=timezone.utc)


def parse_rfc3339(value: object) -> datetime | None:
    """A timezone-aware UTC datetime for an RFC 3339 timestamp with a zone, else None. Fractions past 6 digits are cut."""
    if not isinstance(value, str) or not RFC3339_RE.match(value):
        return None
    text = value.replace("z", "Z")
    main, zone = (text[:-1], "+00:00") if text.endswith("Z") else (text[:-6], text[-6:])
    if "." in main:
        head, frac = main.split(".", 1)
        main = f"{head}.{frac[:6].ljust(6, '0')}"
    try:
        return datetime.fromisoformat(main + zone).astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def in_window(value: object) -> bool:
    """An RFC 3339 timestamp between 2000-01-01 and 2100-01-01 UTC."""
    dt = parse_rfc3339(value)
    return dt is not None and EARLIEST <= dt < LATEST


TERMINAL = ("finished", "skipped", "failed", "missed")


# When phones disagree on a final outcome, the order of preference (same as the legacy aggregate).
FINAL_PREFERENCE = ("finished", "skipped", "failed", "missed")


def _legacy_is_final(receipt: dict) -> bool:
    status = receipt.get("status")
    if status in ("finished", "write_failed"):  # write_failed: nothing was stored, so no phone will ever report
        return True
    return status in TERMINAL and all(d.get("status") in TERMINAL for d in receipt.get("devices", []))


def paired_view(receipt: dict) -> dict | None:
    """The paired-phone (device-beacon.v1) view of a receipt, or None when no enrolled phone has reported it.

    Only the newest object generation reported for the key counts: an entry for an overwritten key's older
    generation is never shown as the current result (it is counted in `older_generations` instead). The view is
    kept apart from the legacy aggregate `status`/`devices`/`hops`, which it never changes.
    """
    entries = [p for p in receipt.get("paired_reports") or [] if p.get("last_modified") and p.get("phase") in PHASE_ORDER]
    if not entries:
        return None
    # Newest by instant, not by string; reports for one generation share its exact canonical string.
    generation = max((p["last_modified"] for p in entries),
                     key=lambda g: parse_rfc3339(g) or datetime.min.replace(tzinfo=timezone.utc))
    current = [p for p in entries if p["last_modified"] == generation]
    finals = [p["phase"] for p in current if p["phase"] in TERMINAL]
    if "finished" in finals:
        phase = "finished"
    elif finals and len(finals) == len(current):
        phase = min(finals, key=FINAL_PREFERENCE.index)
    else:
        phase = max((p["phase"] for p in current if p["phase"] not in TERMINAL), key=PHASE_ORDER.__getitem__)
    hops = [h for h in receipt.get("paired_hops") or [] if h.get("last_modified") == generation]
    return {"generation": generation, "phase": phase, "final": phase == "finished" or len(finals) == len(current),
            "reports": current, "hops": hops, "older_generations": len(entries) - len(current)}


def since_sent_ms(receipt: dict, received_at: str | None) -> int | None:
    """Relay receive time minus the message's relay `created_at`: both on the relay clock, so no phone skew."""
    sent, got = parse_rfc3339(receipt.get("created_at")), parse_rfc3339(received_at)
    return round((got - sent).total_seconds() * 1000) if sent and got else None


def playback_status(receipt: dict) -> str:
    """The best answer to "did a phone play it?", taking legacy beacons and paired reports into account.

    `finished` from either side wins. Otherwise a paired phase is used when the legacy side has nothing to say
    (stored/unconfirmed), or when it is further along. The legacy `status` field itself is never changed.
    """
    status = receipt.get("status")
    view = paired_view(receipt)
    if view is None or status in ("finished", "write_failed", "coalescing"):
        return status
    phase = view["phase"]
    if phase == "finished" or (status not in PHASE_ORDER and status not in TERMINAL):  # legacy has no phase yet
        return phase
    rank = {**PHASE_ORDER, "skipped": 3}
    if rank[phase] != rank.get(status, 0):
        return phase if rank[phase] > rank.get(status, 0) else status
    if phase in TERMINAL:  # both final: same preference as the legacy aggregate
        return min((phase, status), key=FINAL_PREFERENCE.index)
    return status


def receipt_is_final(receipt: dict) -> bool:
    """True when waiting longer cannot change the answer much.

    `finished` outranks everything, so it is final at once, whether a legacy beacon or a paired phone reported
    it. Any other terminal outcome is final only when every phone that has reported is terminal too: with two
    phones, one can report `missed` while the other is still playing, and a moment later the message reads
    `finished`. Paired reports count only for the key's newest generation (see `paired_view`).
    """
    view = paired_view(receipt)
    if view is None:
        return _legacy_is_final(receipt)
    if receipt.get("status") in ("finished", "write_failed") or view["phase"] == "finished":
        return True
    legacy_settled = all(d.get("status") in TERMINAL for d in receipt.get("devices", []))
    return view["final"] and legacy_settled


def iso_ms(dt: datetime) -> str:
    """`2026-11-20T13:45:26.163Z`: UTC with millisecond precision, the format the app writes."""
    dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def _clean_skew(value: object) -> tuple[int | None, str | None]:
    if value is None:
        return None, None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or (isinstance(value, float) and not math.isfinite(value)):
        return None, "bad clock_skew_ms"
    ms = int(round(value))
    if abs(ms) > MAX_SKEW_MS:
        return None, "bad clock_skew_ms"
    return ms, None


def validate_beacon(beacon: object) -> tuple[dict | None, str | None]:
    """(clean beacon, None) for a well-formed beacon, else (None, reason)."""
    if not isinstance(beacon, dict):
        return None, "body is not a JSON object"
    channel, key, phase = beacon.get("channel"), beacon.get("key"), beacon.get("phase")
    if not isinstance(channel, str) or not CHANNEL_RE.fullmatch(channel):
        return None, "bad channel"
    heartbeat = phase == HEARTBEAT
    if phase not in PLAYBACK_PHASES and not heartbeat:
        return None, "bad phase"
    key_bad = (
        not isinstance(key, str)
        or not 0 < len(key) <= 512
        or not key.startswith(channel + "/")
        or len(key) == len(channel) + 1
        or ".." in key.split("/")
        or CONTROL_RE.search(key) is not None
    )
    if key is None:
        if not heartbeat:
            return None, "bad key"
    elif key_bad:
        return None, "bad key"
    last_modified = beacon.get("last_modified")
    if last_modified is None:
        if not heartbeat:
            return None, "bad last_modified"
    elif not in_window(last_modified):
        return None, "bad last_modified"
    if not in_window(beacon.get("at")):
        return None, "bad at"
    for name in ("device", "app_version"):
        v = beacon.get(name)
        if not isinstance(v, str) or not 0 < len(v) <= 80 or CONTROL_RE.search(v) is not None:
            return None, f"bad {name}"
    err = beacon.get("error")
    if err is not None and not isinstance(err, str):
        return None, "bad error"
    skew, why = _clean_skew(beacon.get("clock_skew_ms"))
    if why:
        return None, why
    clean = {
        "channel": channel,
        "phase": phase,
        "at": beacon["at"],
        "device": beacon["device"],
        "app_version": beacon["app_version"],
    }
    if key is not None:
        clean["key"] = key
    if last_modified is not None:
        clean["last_modified"] = last_modified
    if err:
        clean["error"] = CONTROL_RE.sub(" ", err)[:300]
    if skew is not None:
        clean["clock_skew_ms"] = skew
    return clean, None
