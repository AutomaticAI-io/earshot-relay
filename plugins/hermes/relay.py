"""A small earshot-relay HTTP client on the standard library (no extra dependencies).

Every call takes the relay URL and token explicitly: the plugin resolves them on the turn
thread, where Hermes's profile secret scope is bound, and hands them to whoever sends.
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Optional

TERMINAL_STATUSES = frozenset({"finished", "skipped", "failed", "missed", "write_failed"})


def playback(receipt: dict) -> Optional[str]:
    """What the phone did: the relay's combined `playback` (paired phones count), else the legacy `status`."""
    return receipt.get("playback") or receipt.get("status")


def receipt_final(receipt: dict) -> bool:
    """The relay's `final` when it sends one (EARS-96); an older relay: a terminal legacy status."""
    if isinstance(receipt.get("final"), bool):
        return receipt["final"]
    return receipt.get("status") in TERMINAL_STATUSES
_IDEMPOTENCY_RE = re.compile(r"[^\x21-\x7e]")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """The relay API never redirects. Following one would replay the bearer token (same origin) or
    the reply text (a 307/308 body, any origin) to a URL nobody configured, so every redirect is
    refused and reported with its target."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, f"redirect to {newurl}", headers, fp)


_OPENER = urllib.request.build_opener(_NoRedirect())


def _open(request: urllib.request.Request, timeout: float):
    """Open a credentialed request to the configured relay URL only: no redirect is followed."""
    return _OPENER.open(request, timeout=timeout)


def _user_agent() -> str:
    try:
        from hermes_cli.version_info import hermes_user_agent
        return f"earshot-hermes-plugin/0.1.2 {hermes_user_agent('Hermes-Agent')}"
    except Exception:
        return "earshot-hermes-plugin/0.1.2"


class RelayError(Exception):
    """A relay call that did not succeed; `status` is the HTTP status, 0 for a transport error."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Relay:
    url: str
    token: str
    timeout: float = 10.0

    def __post_init__(self):
        parsed = urllib.parse.urlparse(self.url or "")
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise RelayError(0, "EARSHOT_API_URL must be an http(s) URL")
        if not self.token or any(c.isspace() for c in self.token):
            raise RelayError(0, "EARSHOT_API_TOKEN is empty or has whitespace")

    def _request(self, method: str, path: str, body: Optional[dict] = None, *,
                 headers: Optional[dict] = None, timeout: Optional[float] = None) -> Any:
        data = None if body is None else json.dumps(body).encode("utf-8")
        hdrs = {"Authorization": f"Bearer {self.token}", "Accept": "application/json",
                "User-Agent": _user_agent()}
        if data is not None:
            hdrs["Content-Type"] = "application/json"
        hdrs.update(headers or {})
        req = urllib.request.Request(self.url.rstrip("/") + path, data=data, method=method, headers=hdrs)
        try:
            with _open(req, timeout if timeout is not None else self.timeout) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            if 300 <= exc.code < 400:
                target = (exc.headers or {}).get("Location") or "another URL"
                raise RelayError(exc.code, f"relay redirected (HTTP {exc.code}) to {target}; set "
                                 "EARSHOT_API_URL to the relay's final URL") from None
            detail = ""
            try:
                err = json.loads(exc.read() or b"{}").get("error") or {}
                detail = err.get("message") or err.get("code") or ""
            except Exception:
                pass
            raise RelayError(exc.code, f"relay answered HTTP {exc.code}{': ' + detail if detail else ''}") from None
        except (urllib.error.URLError, OSError, ValueError) as exc:
            reason = getattr(exc, "reason", exc)
            raise RelayError(0, f"relay unreachable: {reason}") from None
        try:
            return json.loads(raw or b"{}")
        except ValueError:
            raise RelayError(0, "relay sent a non-JSON answer") from None

    def say(self, text: str, *, channel: str = "", tag: str = "", normalize: bool = True,
            coalesce_window_s: int = 0, idempotency_key: str = "") -> dict:
        body: dict[str, Any] = {"text": text, "normalize": bool(normalize)}
        if channel:
            body["channel"] = channel
        if tag:
            body["tag"] = tag
            if coalesce_window_s and coalesce_window_s > 0:
                body["coalesce_window_s"] = int(coalesce_window_s)
        headers = {}
        key = _IDEMPOTENCY_RE.sub("", idempotency_key or "")[:255]
        if key:
            headers["Idempotency-Key"] = key
        return self._request("POST", "/v1/messages", body, headers=headers)

    def receipt(self, message_id: str, wait_s: int = 0) -> dict:
        wait_s = max(0, min(60, int(wait_s)))
        path = f"/v1/messages/{urllib.parse.quote(message_id, safe='')}"
        if wait_s:
            path += f"?wait={wait_s}"
        return self._request("GET", path, timeout=self.timeout + wait_s)

    def wait_for_receipt(self, message_id: str, total_s: float) -> dict:
        """Long-poll until the receipt is terminal or `total_s` runs out; returns the last receipt."""
        deadline = time.monotonic() + max(0.0, total_s)
        receipt = self.receipt(message_id)
        while not receipt_final(receipt):
            left = deadline - time.monotonic()
            if left < 1:
                break
            receipt = self.receipt(message_id, wait_s=min(60, int(left)))
        return receipt

    def status(self) -> dict:
        return self._request("GET", "/v1/status")
