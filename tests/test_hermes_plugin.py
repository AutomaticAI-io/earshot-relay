"""EARS-55: the native Hermes plugin (plugins/hermes) against a real relay on moto S3.

The plugin is loaded the way Hermes loads a directory plugin (a package from its folder) and
registered against a recording context. The relay is the real app on a loopback port.
"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import sys
import threading
import time
from typing import Any

import httpx
import pytest
import yaml

from .conftest import BEACON_TOKEN, BUCKET, TOKEN

PLUGIN_DIR = pathlib.Path(__file__).resolve().parents[1] / "plugins" / "hermes"
SECRET = "sk-proj-" + "A1b2C3d4" * 6


def load_plugin(name: str = "earshot_hermes_plugin_under_test"):
    for mod in [m for m in sys.modules if m == name or m.startswith(name + ".")]:
        del sys.modules[mod]
    spec = importlib.util.spec_from_file_location(name, PLUGIN_DIR / "__init__.py",
                                                  submodule_search_locations=[str(PLUGIN_DIR)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class FakeState:
    def __init__(self):
        self.data: dict[str, Any] = {}

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = json.loads(json.dumps(value))


class FakeCtx:
    """Records registrations; config, state, cron identity and redaction are controllable."""

    def __init__(self, config: dict | None = None):
        self.config = dict(config or {})
        self.state = FakeState()
        self.cron = None
        self.tools: dict[str, dict] = {}
        self.hooks: dict[str, Any] = {}
        self.commands: dict[str, dict] = {}
        self.skills: dict[str, pathlib.Path] = {}
        self.redact_calls: list[bool] = []

    def register_tool(self, name, toolset, schema, handler, **kwargs):
        self.tools[name] = {"schema": schema, "handler": handler, **kwargs}

    def register_hook(self, name, callback, **kwargs):
        self.hooks[name] = callback

    def register_command(self, name, handler, description="", args_hint=""):
        self.commands[name] = {"handler": handler, "description": description}

    def register_skill(self, name, path, description=""):
        self.skills[name] = path

    def on_unload(self, callback):
        self.unload = callback

    def get_config(self, key, default=None):
        return self.config.get(key, default)

    def current_cron_execution(self):
        return self.cron

    def redact_text(self, text, *, force=False):
        self.redact_calls.append(force)
        return text.replace(SECRET, "«redacted:sk-…»")


@pytest.fixture
def env(monkeypatch, live_relay):
    monkeypatch.setenv("EARSHOT_API_URL", live_relay)
    monkeypatch.setenv("EARSHOT_API_TOKEN", TOKEN)
    monkeypatch.delenv("HERMES_SESSION_CHAT_ID", raising=False)
    return live_relay


def messages(base: str) -> list[dict]:
    r = httpx.get(f"{base}/v1/messages", headers={"Authorization": f"Bearer {TOKEN}"})
    r.raise_for_status()
    return r.json()["items"]


def stored_text(s3_admin, key: str) -> str:
    return s3_admin.get_object(Bucket=BUCKET, Key=key)["Body"].read().decode()


def setup(config=None):
    plugin = load_plugin()
    ctx = FakeCtx(config)
    plugin.register(ctx)
    return plugin, ctx


def turn(ctx, text, platform="telegram", turn_id="t1"):
    ctx.hooks["post_llm_call"](session_id="s1", task_id="s1", turn_id=turn_id, user_message="hi",
                               assistant_response=text, conversation_history=[], model="m",
                               platform=platform, side_question_token=None, review_signals=None)


def speaker_of(ctx):
    return ctx.hooks["post_llm_call"].__self__


# ---- manifest and registration ---------------------------------------------------------------

def test_manifest_matches_registrations_and_holds_no_token():
    manifest = yaml.safe_load((PLUGIN_DIR / "plugin.yaml").read_text())
    _, ctx = setup()
    assert set(manifest["provides_tools"]) == set(ctx.tools) == {"earshot_say"}
    assert set(manifest["provides_hooks"]) == set(ctx.hooks) == {"post_llm_call"}
    assert set(ctx.commands) == {"earshot"}
    assert set(ctx.skills) == {"earshot-say"}
    names = {e["name"] if isinstance(e, dict) else e for e in manifest["requires_env"]}
    assert names == {"EARSHOT_API_URL", "EARSHOT_API_TOKEN"}
    for path in PLUGIN_DIR.rglob("*"):
        if path.is_file() and path.suffix in {".yaml", ".json", ".py", ".md"}:
            assert TOKEN not in path.read_text()
    assert not (PLUGIN_DIR / "plugin.json").exists() and not (PLUGIN_DIR / "mcp.json").exists()


def test_register_without_relay_settings_does_not_fail(monkeypatch):
    monkeypatch.delenv("EARSHOT_API_URL", raising=False)
    monkeypatch.delenv("EARSHOT_API_TOKEN", raising=False)
    _, ctx = setup()
    out = json.loads(ctx.tools["earshot_say"]["handler"]({"text": "hello"}))
    assert "EARSHOT_API_URL" in out["error"]


# ---- acceptance: default sends nothing; one opted-in DM is spoken; nothing else is ------------

def test_default_install_sends_nothing(env, monkeypatch):
    monkeypatch.setenv("HERMES_SESSION_CHAT_ID", "111")
    _, ctx = setup()
    for platform in ("telegram", "cli", "discord", "cron"):
        turn(ctx, f"reply on {platform}", platform=platform, turn_id=platform)
    assert speaker_of(ctx).drain()
    assert messages(env) == []


def test_opted_in_telegram_dm_is_redacted_capped_and_spoken(env, monkeypatch, s3_admin):
    plugin, ctx = setup({"max_chars": 200})
    monkeypatch.setenv("HERMES_SESSION_CHAT_ID", "111")
    assert "will be spoken" in ctx.commands["earshot"]["handler"]("on", platform="telegram")
    long = f"Deploy done. Key {SECRET} rotated. " + "This sentence pads the reply out. " * 20
    turn(ctx, long, turn_id="dm-turn")
    assert speaker_of(ctx).drain()
    (msg,) = messages(env)
    text = stored_text(s3_admin, msg["key"])
    assert SECRET not in text and "redacted" in text
    assert len(text) <= 200 and text.endswith("…")
    assert ctx.redact_calls and all(ctx.redact_calls)  # force=True every time

    # Another chat, a cron turn on the same chat, and a subagent turn are not spoken.
    monkeypatch.setenv("HERMES_SESSION_CHAT_ID", "222")
    turn(ctx, "other chat", turn_id="other")
    monkeypatch.setenv("HERMES_SESSION_CHAT_ID", "111")
    turn(ctx, "cron reply", platform="cron", turn_id="cron")
    turn(ctx, "subagent reply", platform="subagent", turn_id="sub")
    ctx.cron = object()  # a cron run delivering to the DM's platform
    turn(ctx, "cron run on telegram", turn_id="cron2")
    ctx.cron = None
    assert speaker_of(ctx).drain()
    assert len(messages(env)) == 1

    # The same turn id is never stored twice (Idempotency-Key).
    turn(ctx, long, turn_id="dm-turn")
    assert speaker_of(ctx).drain()
    assert len(messages(env)) == 1


def test_platform_allowlist_pause_and_off(env, monkeypatch):
    _, ctx = setup({"platforms": ["telegram"]})
    cmd = ctx.commands["earshot"]["handler"]
    monkeypatch.setenv("HERMES_SESSION_CHAT_ID", "")
    assert "not in the platforms setting" not in cmd("on", platform="cli")  # local surfaces share local:-
    turn(ctx, "cli reply", platform="cli", turn_id="c1")  # opted in, but cli is not allowed
    monkeypatch.setenv("HERMES_SESSION_CHAT_ID", "111")
    cmd("on", platform="telegram")
    cmd("pause")
    turn(ctx, "paused reply", turn_id="p1")
    assert "paused" in json.loads(ctx.tools["earshot_say"]["handler"]({"text": "x"}))["error"]
    cmd("resume")
    cmd("off", platform="telegram")
    turn(ctx, "off reply", turn_id="o1")
    assert speaker_of(ctx).drain()
    assert messages(env) == []
    cmd("on", platform="telegram")
    turn(ctx, "on again", turn_id="a1")
    assert speaker_of(ctx).drain()
    assert len(messages(env)) == 1


def test_config_chat_list_and_enabled_switch(env, monkeypatch):
    monkeypatch.setenv("HERMES_SESSION_CHAT_ID", "333")
    _, ctx = setup({"chats": ["telegram:333"], "enabled": False})
    turn(ctx, "disabled", turn_id="d1")
    ctx.config["enabled"] = True
    turn(ctx, "enabled", turn_id="e1")
    assert speaker_of(ctx).drain()
    assert len(messages(env)) == 1


# ---- acceptance: the hook returns at once and an outage never touches the reply ---------------

@pytest.fixture
def hung_relay():
    """A relay that accepts connections and never answers."""
    import socket
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(64)
    yield f"http://127.0.0.1:{sock.getsockname()[1]}"
    sock.close()


def test_hook_is_fast_and_survives_a_dead_relay(monkeypatch, hung_relay):
    monkeypatch.setenv("EARSHOT_API_URL", hung_relay)
    monkeypatch.setenv("EARSHOT_API_TOKEN", TOKEN)
    monkeypatch.setenv("HERMES_SESSION_CHAT_ID", "111")
    _, ctx = setup()
    ctx.state.set("chats", ["telegram:111"])
    times = []
    for i in range(30):  # more turns than the queue holds
        start = time.perf_counter()
        turn(ctx, "reply while the relay is down", turn_id=f"x{i}")
        times.append(time.perf_counter() - start)
    assert max(times) < 0.1, max(times)
    sp = speaker_of(ctx)
    assert sp.state.dropped > 0  # bounded queue: drops, never grows or blocks


def test_hook_never_raises(monkeypatch):
    _, ctx = setup()
    ctx.get_config = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("config broke"))
    turn(ctx, "anything")  # must not raise
    turn(ctx, None)  # non-string response


# ---- acceptance: /earshot test reports the relay's receipt -----------------------------------

def iso_ms(dt) -> str:
    from datetime import timezone
    dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def fake_phone(base: str, stop: threading.Event, s3_admin, phases=("detected", "started", "finished")):
    """Play the newest message the way the app reports it: beacons to the relay."""
    seen = set()
    while not stop.is_set():
        for m in messages(base):
            if m["id"] in seen:
                continue
            r = httpx.get(f"{base}/v1/messages/{m['id']}", headers={"Authorization": f"Bearer {TOKEN}"}).json()
            for phase in phases:
                body = {"device": "00000000-0000-4000-8000-0000000000d1", "key": r["key"], "phase": phase,
                        "channel": r["channel"], "at": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()),
                        "last_modified": iso_ms(s3_admin.head_object(Bucket=BUCKET, Key=r["key"])["LastModified"]), "app_version": "0.1.12", "clock_skew_ms": 0}
                resp = httpx.post(f"{base}/v1/beacons/{BEACON_TOKEN}", json=body)
                assert resp.status_code == 200, resp.text
            seen.add(m["id"])
        time.sleep(0.1)


def test_earshot_test_waits_for_the_receipt(env, s3_admin):
    _, ctx = setup()
    stop = threading.Event()
    phone = threading.Thread(target=fake_phone, args=(env, stop, s3_admin), daemon=True)
    phone.start()
    try:
        out = ctx.commands["earshot"]["handler"]("test")
    finally:
        stop.set()
        phone.join(5)
    assert "receipt finished" in out and "the phone played it" in out, out


def test_earshot_test_reports_a_non_terminal_receipt(env, monkeypatch):
    plugin, ctx = setup()
    monkeypatch.setattr(plugin, "TEST_WAIT_S", 1)
    out = ctx.commands["earshot"]["handler"]("test")
    assert "receipt stored" in out and "beacon" in out, out


def test_status_and_tool_receipt(env, monkeypatch, s3_admin):
    _, ctx = setup()
    monkeypatch.setenv("HERMES_SESSION_CHAT_ID", "111")
    out = ctx.commands["earshot"]["handler"]("status", platform="telegram")
    assert "This chat (telegram:111): not spoken" in out and "Relay:" in out, out
    stop = threading.Event()
    phone = threading.Thread(target=fake_phone, args=(env, stop, s3_admin), daemon=True)
    phone.start()
    try:
        res = json.loads(ctx.tools["earshot_say"]["handler"]({"text": f"build green {SECRET}", "wait_s": 10}))
    finally:
        stop.set()
        phone.join(5)
    assert res["status"] == "finished", res
    assert "/earshot on" in ctx.commands["earshot"]["handler"]("")


def test_cap_text_boundaries():
    plugin = load_plugin()
    from importlib import import_module
    sp = import_module(plugin.__name__ + ".speaker")
    assert sp.cap_text("short", 50) == "short"
    capped = sp.cap_text("One sentence here. Two sentence there. " * 10, 60)
    assert len(capped) <= 60 and capped.endswith("…") and "sentence" in capped
    assert sp.chat_key("tui", "") == sp.chat_key("cli", "x") == "local:-"
    assert sp.chat_key("telegram", "") == "telegram:-"


def test_unbound_session_context_falls_back_to_the_opted_in_session(env, monkeypatch):
    """plugins.isolation: host runs the hook without the gateway's session context bound."""
    _, ctx = setup()
    monkeypatch.setenv("HERMES_SESSION_CHAT_ID", "")
    src = type("Src", (), {"chat_id": "444"})()
    ctx.commands["earshot"]["handler"]("on", platform="telegram", source=src, session_id="s1")
    turn(ctx, "spoken through the session fallback", turn_id="h1")  # turn() uses session s1
    ctx.hooks["post_llm_call"](session_id="s2", turn_id="h2", assistant_response="other session",
                               platform="telegram")
    ctx.hooks["post_llm_call"](session_id="s1", turn_id="h3", assistant_response="wrong platform",
                               platform="discord")
    assert speaker_of(ctx).drain()
    assert len(messages(env)) == 1


# ---- webhook: opt-in is per route (Hermes mints a per-delivery chat id) ------------------------

def webhook_chat_id(route: str, delivery: str = "d1", profile: str = "default") -> str:
    """The id shape Hermes's webhook adapter builds (gateway/platforms/webhook.py)."""
    import base64
    token = base64.urlsafe_b64encode(
        json.dumps((profile, route, delivery), separators=(",", ":")).encode()).decode().rstrip("=")
    return f"webhook:v2:{token}"


def test_webhook_route_opt_in(env, monkeypatch):
    _, ctx = setup({"platforms": ["webhook"], "chats": ["webhook:builds"]})
    monkeypatch.setenv("HERMES_SESSION_CHAT_ID", webhook_chat_id("builds"))
    turn(ctx, "build is green", platform="webhook", turn_id="wh1")
    # A fresh delivery id on the same route is still the same opted-in chat.
    monkeypatch.setenv("HERMES_SESSION_CHAT_ID", webhook_chat_id("builds", delivery="d2"))
    turn(ctx, "build is green again", platform="webhook", turn_id="wh2")
    # Another route of the same platform is not spoken.
    monkeypatch.setenv("HERMES_SESSION_CHAT_ID", webhook_chat_id("alerts"))
    turn(ctx, "alert fired", platform="webhook", turn_id="wh3")
    assert speaker_of(ctx).drain()
    assert len(messages(env)) == 2


def test_chat_key_webhook_routes():
    from importlib import import_module
    sp = import_module(load_plugin().__name__ + ".speaker")
    assert sp.chat_key("webhook", webhook_chat_id("builds")) == "webhook:builds"
    assert sp.chat_key("webhook", "webhook:builds:delivery1") == "webhook:builds"  # legacy spelling
    assert sp.chat_key("webhook", "") == "webhook:-"
    assert sp.chat_key("webhook", "webhook:v2:not-valid-base64!!!") == "webhook:-"


def test_desktop_and_acp_share_the_local_opt_in_and_unload_stops_the_worker(env, monkeypatch):
    plugin = load_plugin()
    from importlib import import_module
    sp = import_module(plugin.__name__ + ".speaker")
    assert sp.chat_key("desktop", "") == sp.chat_key("acp", "z") == "local:-"
    _, ctx = setup()
    ctx.commands["earshot"]["handler"]("on", platform="local")
    turn(ctx, "desktop reply", platform="desktop", turn_id="dk1")
    speaker = speaker_of(ctx)
    assert speaker.drain()
    assert len(messages(env)) == 1
    worker = speaker._worker
    ctx.unload()
    assert not worker.is_alive()


# ---- catalog review fixes (EARS-57) ------------------------------------------------------------

def test_identity_skill_namespace_and_docs_agree():
    """The catalog key is the manifest name, and every surface that spells it must agree.

    The bare key `earshot` is reserved for an unrelated upstream project, so the plugin
    ships as `earshot-relay`: Hermes namespaces the bundled skill `<manifest name>:<skill>`,
    the READMEs' install/enable/config commands and symlink target name the plugin, and the
    relay User-Agent carries the manifest version. A rename that misses one of these fails here.
    """
    import re
    manifest = yaml.safe_load((PLUGIN_DIR / "plugin.yaml").read_text())
    name, version = manifest["name"], manifest["version"]
    assert name == "earshot-relay"
    _, ctx = setup()
    # hermes_cli/plugins_content.py registers plugin skills as '<manifest name>:<skill name>'.
    assert {f"{name}:{skill}" for skill in ctx.skills} == {"earshot-relay:earshot-say"}

    repo = PLUGIN_DIR.parents[1]
    docs = {"plugin README": (PLUGIN_DIR / "README.md").read_text(),
            "repo README": (repo / "README.md").read_text(),
            "plugin docstring": (PLUGIN_DIR / "__init__.py").read_text(),
            "bundled skill": (PLUGIN_DIR / "skills" / "earshot-say" / "SKILL.md").read_text()}
    # Every install/enable/disable/config command and symlinked plugin dir uses the manifest name.
    for label, text in docs.items():
        for cmd_name in re.findall(r"hermes plugins (?:install|enable|disable|config) ([\w-]+)", text):
            assert cmd_name == name, (label, cmd_name)
        for dir_name in re.findall(r"\.hermes/plugins/([\w-]+)", text):
            assert dir_name == name, (label, dir_name)
        assert "earshot:earshot-say" not in text, label  # the bare-key namespace is gone
    for entry in re.findall(r"plugins\.entries\.([\w-]+)\.settings", docs["plugin README"]):
        assert entry == name, entry
    # The namespaced skill id is what the docs and the plugin docstring show.
    assert "earshot-relay:earshot-say" in docs["plugin README"]
    assert "earshot-relay:earshot-say" in docs["plugin docstring"]
    # The User-Agent carries the manifest version.
    assert f"earshot-hermes-plugin/{version}" in (PLUGIN_DIR / "relay.py").read_text()


def test_kanban_worker_turns_are_never_spoken(env, monkeypatch):
    """A kanban worker runs on platform cli; the dispatcher marks its process with HERMES_KANBAN_TASK."""
    _, ctx = setup()
    ctx.commands["earshot"]["handler"]("on", platform="cli")
    monkeypatch.setenv("HERMES_KANBAN_TASK", "t_123")
    turn(ctx, "kanban worker reply", platform="cli", turn_id="kb1")
    assert speaker_of(ctx).drain()
    assert messages(env) == []
    monkeypatch.delenv("HERMES_KANBAN_TASK")
    turn(ctx, "operator reply", platform="cli", turn_id="kb2")
    assert speaker_of(ctx).drain()
    assert len(messages(env)) == 1


@pytest.fixture
def redirecting_relay():
    """A relay that answers every request with a 307 to another origin, and counts who follows it."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    followed = []

    class Target(BaseHTTPRequestHandler):
        def do_POST(self):
            followed.append(dict(self.headers))
            self.send_response(200); self.end_headers(); self.wfile.write(b"{}")
        do_GET = do_POST
        def log_message(self, *a): pass

    target = ThreadingHTTPServer(("127.0.0.1", 0), Target)
    target_url = f"http://localhost:{target.server_address[1]}/v1/messages"

    class Redirect(BaseHTTPRequestHandler):
        def do_POST(self):
            self.send_response(307); self.send_header("Location", target_url); self.end_headers()
        do_GET = do_POST
        def log_message(self, *a): pass

    src = ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
    for server in (target, src):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{src.server_address[1]}", followed
    for server in (target, src):
        server.shutdown()


def test_redirects_are_refused_so_token_and_text_never_leave(monkeypatch, redirecting_relay):
    url, followed = redirecting_relay
    monkeypatch.setenv("EARSHOT_API_URL", url)
    monkeypatch.setenv("EARSHOT_API_TOKEN", TOKEN)
    _, ctx = setup()
    out = json.loads(ctx.tools["earshot_say"]["handler"]({"text": "secret plans"}))
    assert "redirected (HTTP 307)" in out["error"] and "EARSHOT_API_URL" in out["error"], out
    assert followed == []  # neither the token nor the body reached the redirect target


def test_no_dead_repo_urls_in_the_plugin():
    """The relay repo lives at AutomaticAI-io/earshot-relay; the catalog pins this tree, so a dead
    link here ships in the install prompt and the marketplace README."""
    for path in PLUGIN_DIR.rglob("*"):
        if path.is_file() and path.suffix in {".yaml", ".md", ".py"}:
            text = path.read_text()
            assert "delorenj/earshot-relay" not in text, path
            for url in __import__("re").findall(r"https://github\.com/[\w.-]+/earshot-relay", text):
                assert url == "https://github.com/AutomaticAI-io/earshot-relay", (path, url)
