"""Earshot for Hermes: speak agent messages on your Android phone through your own earshot-relay.

- ``earshot_say`` tool: the agent speaks a sentence on purpose (optionally waits for the receipt).
- ``post_llm_call`` speaker: opt-in per chat with ``/earshot on``; never cron or subagent turns.
- ``/earshot`` command: on, off, test, status, pause, resume.
- Bundled skill ``earshot-relay:earshot-say``: when and how to speak.

Text leaves the machine for your relay and bucket only after ``ctx.redact_text(force=True)``.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from .relay import RelayError, playback, receipt_final
from .speaker import Speaker, cap_text, chat_key

logger = logging.getLogger(__name__)

TEST_SENTENCE = "Earshot test from Hermes. If you hear this, the plugin works."
TEST_WAIT_S = 45

SAY_SCHEMA = {
    "name": "earshot_say",
    "description": (
        "Say a short sentence out loud on the user's Android phone through their Earshot relay "
        "(the phone plays it even when locked). Use it when the user asks to be told out loud, or "
        "for a result they are waiting on away from the screen: a build finished, a long task "
        "needs them. One or two plain sentences; no markdown, code or secrets. Returns the "
        "message id and its playback receipt status."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "What to say, 1 to 1000 characters of plain speech."},
            "wait_s": {
                "type": "integer", "minimum": 0, "maximum": 60,
                "description": "Seconds to wait for the phone's playback receipt. 0 (default) returns at once.",
            },
        },
        "required": ["text"],
    },
}


def _secret(name: str) -> str:
    """A profile-scoped credential through Hermes's secret scope (catalog rule 11)."""
    try:
        from agent.secret_scope import get_secret_str
    except Exception:  # outside Hermes (tests)
        import os
        return os.environ.get(name, "")
    return get_secret_str(name, "")


def _session_env(name: str) -> str:
    try:
        from gateway.session_context import get_session_env
    except Exception:
        import os
        return os.environ.get(name, "")
    return get_session_env(name, "") or ""


def _paired_hops(receipt: dict) -> list:
    """A paired phone's phases for the key's newest reported generation (EARS-95 `paired_hops`)."""
    reports = [p for p in receipt.get("paired_reports") or [] if isinstance(p, dict) and p.get("last_modified")]
    if not reports:
        return []
    generation = max(str(p["last_modified"]) for p in reports)  # canonical UTC millisecond strings
    return [h for h in receipt.get("paired_hops") or []
            if isinstance(h, dict) and h.get("phase") and h.get("last_modified") == generation]


def _receipt_line(receipt: dict) -> str:
    status = playback(receipt) or "unknown"
    hops = [h for h in receipt.get("hops") or [] if isinstance(h, dict) and h.get("phase")]
    # Paired phases only beside the relay's combined answer: an EARS-95 relay without `playback` would print
    # "receipt stored" next to a paired "finished", which contradicts itself.
    paired = _paired_hops(receipt) if "playback" in receipt else []
    phases = ", ".join(f"{h.get('phase')} {h.get('at') or h.get('received_at') or ''}".strip()
                       for h in hops + paired)
    line = f"receipt {status}"
    if paired and not hops:
        line += " from a paired phone"
    if phases:
        line += f" ({phases})"
    if receipt.get("hint"):
        line += f". {receipt['hint']}"
    return line


def make_say_handler(ctx: Any, speaker: Speaker):
    def earshot_say(args: dict, **_kwargs: Any) -> str:
        try:
            text = cap_text(ctx.redact_text(str((args or {}).get("text") or ""), force=True), 1000)
            if not text:
                return json.dumps({"error": "text is empty"})
            if speaker.paused():
                return json.dumps({"error": "Earshot is paused; /earshot resume turns it back on"})
            relay = speaker.relay()
            accepted = relay.say(text, channel=str(speaker.setting("channel", "") or "").strip(),
                                 tag=speaker.tag(), normalize=True)
            result = {"id": accepted.get("id"), "status": accepted.get("status")}
            wait_s = max(0, min(60, int((args or {}).get("wait_s") or 0)))
            if wait_s and result["id"]:
                receipt = relay.wait_for_receipt(result["id"], wait_s)
                result["status"] = playback(receipt)
                result["final"] = receipt_final(receipt)
                result["receipt"] = _receipt_line(receipt)
            return json.dumps(result)
        except RelayError as exc:
            return json.dumps({"error": str(exc)})
        except Exception as exc:  # a tool handler never raises
            logger.warning("earshot_say failed", exc_info=True)
            return json.dumps({"error": f"earshot_say failed: {type(exc).__name__}"})
    return earshot_say


USAGE = (
    "/earshot on        speak this chat's replies on your phone\n"
    "/earshot off       stop speaking this chat\n"
    "/earshot test      say a test sentence and wait for the playback receipt\n"
    "/earshot status    relay, phone and speaker state\n"
    "/earshot pause     stop all speech from this profile (tool and replies)\n"
    "/earshot resume    undo pause"
)


def make_command(ctx: Any, speaker: Speaker):
    def earshot_command(raw_args: str = "", *, platform: str = "", source: Any = None, session_id: str = "",
                        **_kwargs: Any) -> str:
        sub = (raw_args or "").strip().split(maxsplit=1)
        verb = sub[0].lower() if sub else "help"
        chat_id = str(getattr(source, "chat_id", "") or "") or _session_env("HERMES_SESSION_CHAT_ID")
        key = chat_key(platform or _session_env("HERMES_SESSION_PLATFORM"), chat_id)
        try:
            if verb == "on":
                speaker.set_chat(key, True)
                speaker.remember_session(session_id, key)
                notes = []
                if not speaker.setting("enabled", True):
                    notes.append("the speaker is switched off in settings (enabled: false)")
                plat = key.split(":", 1)[0]
                if plat != "local" and plat not in speaker.platforms():
                    notes.append(f"platform {plat} is not in the platforms setting")
                if speaker.paused():
                    notes.append("Earshot is paused; /earshot resume")
                return f"Earshot: replies in this chat ({key}) will be spoken." + (
                    " Not yet, though: " + "; ".join(notes) + "." if notes else "")
            if verb == "off":
                speaker.set_chat(key, False)
                return f"Earshot: this chat ({key}) is no longer spoken."
            if verb == "pause":
                speaker.set_paused(True)
                return "Earshot paused: no replies or earshot_say speech until /earshot resume."
            if verb == "resume":
                speaker.set_paused(False)
                return "Earshot resumed."
            if verb == "test":
                return _test(speaker)
            if verb == "status":
                return _status(speaker, key)
        except RelayError as exc:
            return f"Earshot: {exc}"
        except Exception as exc:
            logger.warning("/earshot %s failed", verb, exc_info=True)
            return f"Earshot: /earshot {verb} failed ({type(exc).__name__})."
        return USAGE
    return earshot_command


def _test(speaker: Speaker) -> str:
    relay = speaker.relay()
    accepted = relay.say(TEST_SENTENCE, channel=str(speaker.setting("channel", "") or "").strip(), normalize=True)
    message_id = accepted.get("id")
    if not message_id:
        return f"Earshot test: the relay accepted it with no id (status {accepted.get('status')})."
    receipt = relay.wait_for_receipt(message_id, TEST_WAIT_S)
    status = playback(receipt)
    verdict = {"finished": "the phone played it", "started": "the phone started playing it",
               "detected": "the phone picked it up"}.get(status, "")
    tail = f": {verdict}" if verdict else ""
    if status != "finished" and not receipt.get("hint"):
        tail += (". If it stays 'stored', the phone has not reported back: a phone paired with this relay "
                 "reports by itself; otherwise check that its Optional HTTPS beacon endpoint points at this "
                 "relay, or wait for the phone to poll")
    return f"Earshot test {message_id}: {_receipt_line(receipt)}{tail}."


def _status(speaker: Speaker, key: str) -> str:
    lines = []
    paused = speaker.paused()
    enabled = bool(speaker.setting("enabled", True))
    lines.append("Speaker: " + ("paused" if paused else ("on" if enabled else "off in settings")))
    lines.append(f"This chat ({key}): " + ("spoken" if key in speaker.opted_in_chats() else "not spoken"))
    lines.append("Platforms: " + ", ".join(sorted(speaker.platforms())))
    s = speaker.state
    lines.append(f"Since start: {s.sent} sent, {s.failed} failed, {s.dropped} dropped")
    if s.last:
        last = s.last
        lines.append("Last send: " + (f"{last.get('id')} {last.get('status')}" if last.get("id")
                                      else f"failed ({last.get('error')})") + f" at {last.get('at')}")
    try:
        st = speaker.relay().status()
        relay = st.get("relay") or {}
        lines.append(f"Relay: {relay.get('version') or st.get('version') or 'reachable'}, "
                     f"default channel {st.get('default_channel') or '?'}")
        receipts = st.get("receipts") or {}
        if isinstance(receipts, dict) and not receipts.get("configured"):
            lines.append("Receipts: off on the relay (no beacon token), so /earshot test cannot confirm playback")
        devices = receipts.get("devices") if isinstance(receipts, dict) else None
        for dev in (devices or [])[:3]:
            if isinstance(dev, dict):
                lines.append(f"Phone {str(dev.get('device') or '?')[:8]}: last seen {dev.get('last_seen')}, "
                             f"app {dev.get('app_version') or '?'}")
    except RelayError as exc:
        lines.append(f"Relay: {exc}")
    return "\n".join(lines)


def _register_skills(ctx: Any) -> None:
    skills_dir = Path(__file__).parent / "skills"
    if not skills_dir.is_dir():
        return
    for child in sorted(skills_dir.iterdir()):
        skill_md = child / "SKILL.md"
        if child.is_dir() and skill_md.is_file():
            try:
                ctx.register_skill(child.name, skill_md)
            except Exception:
                logger.warning("earshot: could not register skill %s", child.name, exc_info=True)


def register(ctx: Any) -> None:
    speaker = Speaker(ctx, secret=_secret, session_env=_session_env)
    ctx.register_tool(name="earshot_say", toolset="earshot", schema=SAY_SCHEMA,
                      handler=make_say_handler(ctx, speaker), emoji="🔊",
                      description="Say a sentence out loud on the user's phone")
    ctx.register_hook("post_llm_call", speaker.on_post_llm_call)
    ctx.register_command("earshot", make_command(ctx, speaker),
                         description="Earshot: speak this chat on your phone (on, off, test, status, pause, resume)",
                         args_hint="[on|off|test|status|pause|resume]")
    _register_skills(ctx)
    try:
        ctx.on_unload(speaker.close)
    except Exception:  # older Hermes without on_unload: the daemon worker dies with the process
        pass
