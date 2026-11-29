"""The opt-in final-reply speaker: decide on the turn thread, send from one background worker.

The hook does only cheap, local work (config, plugin state, session identity, the profile's
secrets) and hands a job to a bounded queue, so a slow or dead relay never delays a reply.
Redaction, capping and the HTTP call happen on the worker.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import queue
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from .relay import Relay, RelayError

logger = logging.getLogger(__name__)

DEFAULT_PLATFORMS = ("telegram", "discord", "slack", "signal", "whatsapp", "email", "ntfy",
                     "matrix", "cli", "tui", "desktop", "local")
# Automated turns nobody is waiting on in a chat. webhook and api_server are not here: they are
# simply off the default platform list, so an operator can opt a webhook route in on purpose.
NEVER_PLATFORMS = frozenset({"cron", "subagent", "kanban", "tool"})
LOCAL_SURFACES = frozenset({"", "cli", "tui", "desktop", "local", "acp"})
QUEUE_MAX = 16
_STOP = object()  # worker sentinel
SESSION_MEMORY = 64
_TAG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")


def is_kanban_worker() -> bool:
    """A kanban worker runs as its own `hermes chat -q` process on platform cli, so the platform
    check cannot see it; the dispatcher marks the worker process with HERMES_KANBAN_TASK
    (gateway/session_kanban.py bind_worker_context; toolsets.py). A task id, not a credential."""
    return bool(os.environ.get("HERMES_KANBAN_TASK"))


def _webhook_route(chat_id: str) -> str:
    """The route a webhook session's chat id names, or "" when it cannot be read.

    Hermes gives every webhook delivery its own chat id (``webhook:v2:<base64url
    [profile, route, delivery_id]>``; legacy ``webhook:<route>:<delivery>``), so per-chat
    opt-in could never stick there: webhook chats key by route instead.
    """
    chat_id = (chat_id or "").strip()
    if chat_id.startswith("webhook:v2:"):
        token = chat_id[len("webhook:v2:"):]
        try:
            parts = json.loads(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)))
            return str(parts[1]).strip()
        except Exception:
            return ""
    if chat_id.startswith("webhook:"):
        parts = chat_id.split(":", 2)
        if len(parts) > 1:
            return parts[1].strip()
    return ""


def chat_key(platform: str, chat_id: str) -> str:
    """One key per conversation: platform:chat_id; every local surface of a profile is local:-,
    and webhook turns key by route (their per-delivery chat ids could never be opted in)."""
    platform = (platform or "").strip().lower()
    if platform in LOCAL_SURFACES:
        return "local:-"
    if platform == "webhook":
        return f"webhook:{_webhook_route(chat_id) or '-'}"
    return f"{platform}:{(chat_id or '').strip() or '-'}"


def cap_text(text: str, max_chars: int) -> str:
    """Cut to max_chars at a sentence, then word, boundary, ending with an ellipsis."""
    text = " ".join((text or "").split())
    if len(text) <= max_chars:
        return text
    cut = text[: max_chars - 1]
    for marks in ((". ", "! ", "? "), (" ",)):
        best = max(cut.rfind(m) for m in marks)
        if best >= max_chars // 2:
            cut = cut[: best + 1]
            break
    return cut.rstrip() + "…"


def bounded_int(value: Any, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(value)))
    except (TypeError, ValueError):
        return default


@dataclass
class Job:
    relay: Relay
    text: str
    max_chars: int
    channel: str
    tag: str
    coalesce_window_s: int
    idempotency_key: str
    chat: str


@dataclass
class SpeakerState:
    """What the worker last did, for /earshot status (process memory only)."""
    sent: int = 0
    dropped: int = 0
    failed: int = 0
    last: dict = field(default_factory=dict)


class Speaker:
    def __init__(self, ctx: Any, *, secret: Callable[[str], str], session_env: Callable[[str], str]):
        self.ctx = ctx
        self._secret = secret
        self._session_env = session_env
        self._queue: "queue.Queue[Job]" = queue.Queue(maxsize=QUEUE_MAX)
        self._lock = threading.Lock()
        self._worker: Optional[threading.Thread] = None
        self.state = SpeakerState()

    # ---- settings and opt-in -------------------------------------------------------------

    def setting(self, key: str, default: Any) -> Any:
        try:
            value = self.ctx.get_config(key, default)
        except Exception:
            return default
        return default if value is None else value

    def opted_in_chats(self) -> set[str]:
        chats = set()
        try:
            chats.update(str(c) for c in (self.ctx.state.get("chats", default=[]) or []))
        except Exception:
            logger.debug("earshot: plugin state unreadable", exc_info=True)
        configured = self.setting("chats", [])
        if isinstance(configured, (list, tuple)):
            chats.update(str(c).strip() for c in configured if str(c).strip())
        return chats

    def resolve_chat(self, platform: str, session_id: str = "") -> str:
        """The turn's chat key. The session's own chat id wins; when a hook runs where the session
        context is not bound (plugins.isolation: host), fall back to the session /earshot on ran in."""
        chat_id = self._session_env("HERMES_SESSION_CHAT_ID")
        key = chat_key(platform, chat_id)
        if chat_id or key == "local:-" or not session_id:
            return key
        try:
            remembered = (self.ctx.state.get("sessions", default={}) or {}).get(session_id, "")
        except Exception:
            remembered = ""
        if remembered.split(":", 1)[0] == (platform or "").strip().lower():
            return remembered
        return key

    def remember_session(self, session_id: str, key: str) -> None:
        if not session_id or key == "local:-":
            return
        sessions = dict(self.ctx.state.get("sessions", default={}) or {})
        sessions.pop(session_id, None)
        sessions[session_id] = key
        while len(sessions) > SESSION_MEMORY:
            sessions.pop(next(iter(sessions)))
        self.ctx.state.set("sessions", sessions)

    def set_chat(self, key: str, on: bool) -> None:
        chats = set(self.ctx.state.get("chats", default=[]) or [])
        if on:
            chats.add(key)
        else:
            chats.discard(key)
        self.ctx.state.set("chats", sorted(chats))

    def paused(self) -> bool:
        try:
            return bool(self.ctx.state.get("paused", default=False))
        except Exception:
            return False

    def set_paused(self, value: bool) -> None:
        self.ctx.state.set("paused", bool(value))

    def platforms(self) -> set[str]:
        value = self.setting("platforms", list(DEFAULT_PLATFORMS))
        if not isinstance(value, (list, tuple)):
            value = DEFAULT_PLATFORMS
        return {str(p).strip().lower() for p in value if str(p).strip()}

    def relay(self) -> Relay:
        """The profile's relay; raises RelayError when it is not configured. Turn thread only."""
        return Relay(self._secret("EARSHOT_API_URL").strip(), self._secret("EARSHOT_API_TOKEN").strip())

    def tag(self) -> str:
        tag = str(self.setting("tag", "hermes") or "").strip()
        return tag if _TAG_RE.fullmatch(tag) else ""

    # ---- the hook --------------------------------------------------------------------------

    def skip_reason(self, platform: str, session_id: str = "") -> Optional[str]:
        """Why this turn is not spoken, or None. Cheap and local; runs on the turn thread."""
        platform = (platform or "").strip().lower()
        if platform in NEVER_PLATFORMS:
            return f"{platform or 'unknown'} turns are never spoken"
        try:
            if self.ctx.current_cron_execution() is not None:
                return "cron turns are never spoken"
        except Exception:
            pass
        if is_kanban_worker():
            return "kanban-worker turns are never spoken"
        if not self.setting("enabled", True):
            return "speaker disabled"
        if self.paused():
            return "paused"
        if platform not in self.platforms():
            return f"platform {platform or 'unknown'} not allowed"
        key = self.resolve_chat(platform, session_id)
        if key not in self.opted_in_chats():
            return f"chat {key} not opted in"
        return None

    def on_post_llm_call(self, *, assistant_response: Any = None, platform: str = "", turn_id: str = "",
                         session_id: str = "", **_kwargs: Any) -> None:
        """post_llm_call observer. Never raises, never blocks on the network."""
        try:
            text = assistant_response if isinstance(assistant_response, str) else ""
            if not text.strip():
                return
            reason = self.skip_reason(platform, session_id)
            if reason:
                logger.debug("earshot: not speaking turn %s: %s", turn_id, reason)
                return
            try:
                relay = self.relay()
            except (RelayError, Exception) as exc:
                logger.warning("earshot: reply speaker not configured: %s", exc)
                return
            job = Job(relay=relay, text=text, max_chars=bounded_int(self.setting("max_chars", 1500), 1500, 50, 4000),
                      channel=str(self.setting("channel", "") or "").strip(), tag=self.tag(),
                      coalesce_window_s=bounded_int(self.setting("coalesce_window_s", 0), 0, 0, 3600),
                      idempotency_key=f"hermes-reply-{turn_id or session_id}" if (turn_id or session_id) else "",
                      chat=self.resolve_chat(platform, session_id))
            self.submit(job)
        except Exception:
            logger.warning("earshot: post_llm_call hook failed", exc_info=True)

    # ---- the worker --------------------------------------------------------------------------

    def submit(self, job: Job) -> bool:
        self._ensure_worker()
        try:
            self._queue.put_nowait(job)
            return True
        except queue.Full:
            self.state.dropped += 1
            logger.warning("earshot: send queue full; dropped a reply for %s", job.chat)
            return False

    def _ensure_worker(self) -> None:
        if self._worker is not None and self._worker.is_alive():
            return
        with self._lock:
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(target=self._run, name="earshot-speaker", daemon=True)
                self._worker.start()

    def close(self, timeout: float = 2.0) -> None:
        """Stop the worker (plugin unload): queued replies still go out first, up to `timeout`."""
        worker = self._worker
        if worker is None or not worker.is_alive():
            return
        try:
            self._queue.put(_STOP, timeout=timeout)
        except queue.Full:
            pass
        worker.join(timeout)

    def _run(self) -> None:
        while True:
            job = self._queue.get()
            if job is _STOP:
                self._queue.task_done()
                return
            try:
                self._send(job)
            except Exception:
                logger.warning("earshot: reply send crashed", exc_info=True)
            finally:
                self._queue.task_done()

    def _send(self, job: Job) -> None:
        text = cap_text(self.ctx.redact_text(job.text, force=True), job.max_chars)
        if not text:
            return
        at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        try:
            accepted = job.relay.say(text, channel=job.channel, tag=job.tag, normalize=True,
                                     coalesce_window_s=job.coalesce_window_s,
                                     idempotency_key=job.idempotency_key)
        except RelayError as exc:
            self.state.failed += 1
            self.state.last = {"at": at, "chat": job.chat, "error": str(exc)}
            logger.warning("earshot: reply not sent: %s", exc)
            return
        self.state.sent += 1
        self.state.last = {"at": at, "chat": job.chat, "id": accepted.get("id"), "status": accepted.get("status")}

    def drain(self, timeout: float = 5.0) -> bool:
        """Wait for queued sends (tests and shutdown). True when the queue emptied in time."""
        deadline = time.monotonic() + timeout
        while self._queue.unfinished_tasks and time.monotonic() < deadline:
            time.sleep(0.01)
        return not self._queue.unfinished_tasks
