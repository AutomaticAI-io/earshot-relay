"""Execute generated scoped CLI examples against disposable relay/storage only."""
from __future__ import annotations

import json
import re
import shlex
import socket
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn

from earshot_relay.agent_kit import FILES, KIT_VERSION, SKILL_NAME, specification
from earshot_relay.api import create_app
from earshot_relay.cli import main
from earshot_relay.config import ConfigError, load_settings
from earshot_relay.control import Control
from earshot_relay.service import Relay
from earshot_relay.store import Store
from .conftest import TOKEN, base_env


def generate(endpoint="https://relay.example.invalid", channel="phone", *, alarm=False):
    args = ["agent-kit", "generate", "--endpoint", endpoint, "--workspace", "home",
            "--channel", channel, "--normal-channel", channel]
    return [*args, "--channel", "alarm", "--allow-alarm"] if alarm else args


@pytest.fixture
def run_cli(capsys):
    def run(args):
        code = main(args)
        captured = capsys.readouterr()
        return code, captured.out, captured.err
    return run


@pytest.fixture
def kit(tmp_path, run_cli):
    path = tmp_path / "kit"
    assert run_cli([*generate(), "--output", str(path)])[0] == 0
    return path


def package_bytes(path):
    return {p.name: p.read_bytes() for p in path.iterdir()}


def test_offline_generation_never_reads_ambient_credentials(tmp_path, monkeypatch, run_cli):
    sentinels = ["fixture-private-agent-" + "X" * 40, "fixture-private-owner-" + "Y" * 40,
                 "fixture-private-voice-" + "Z" * 40]
    monkeypatch.setenv("EARSHOT_API_TOKEN", sentinels[0])
    monkeypatch.setenv("EARSHOT_RELAY_TOKEN", sentinels[1])
    monkeypatch.setenv("OPENAI_API_KEY", sentinels[2])
    monkeypatch.setenv("EARSHOT_API_TOKEN_FILE", str(tmp_path / "must-not-open"))
    code, out, err = run_cli(generate())
    assert code == 0 and not err
    path = tmp_path / "output"
    assert run_cli([*generate(), "--output", str(path)])[0] == 0
    generated = b"".join(package_bytes(path).values()).decode()
    for secret in sentinels:
        assert secret not in out + generated
    for forbidden in ("/home/", "delo.sh", "ears-", "verification/", "must-not-open", "Bearer "):
        assert forbidden not in generated
    assert out == (path / "SKILL.md").read_text()
    assert "EARSHOT_API_TOKEN_FILE" in out and "device-finished" in out and "NOT human-heard" in out
    code, provenance, _ = run_cli(["agent-kit", "inspect", "--kit", str(path)])
    manifest = json.loads(provenance)
    assert code == 0 and manifest["version"] == KIT_VERSION
    assert manifest["generator"]["package"] == "earshot-relay"
    assert re.fullmatch("[0-9a-f]{64}", manifest["generator"]["source_sha256"])
    skills = tmp_path / "fake-skills"
    skills.mkdir()
    assert run_cli(["agent-kit", "install", "--kit", str(path), "--skills-dir", str(skills)])[0] == 0
    installed = b"".join(package_bytes(skills / SKILL_NAME).values()).decode()
    assert installed == generated
    for secret in sentinels:
        assert secret not in installed + provenance
    print("SECRET_SCAN generated stdout/package/provenance/installed skill: PASS (ambient agent/owner/voice sentinels absent)")


def test_agent_kit_argument_errors_never_echo_rejected_values(capsys):
    secret = "fixture-not-a-real-credential-" + "S" * 40
    for args in ([*generate(), "--access-token", secret], ["agent-kit", secret],
                 ["agent-kit", "install", "--kit", secret]):
        with pytest.raises(SystemExit) as exc:
            main(args)
        output = capsys.readouterr()
        assert exc.value.code == 2 and secret not in output.out + output.err


@pytest.mark.parametrize("endpoint", [
    "https://user:private@relay.example.invalid", "https://relay.example.invalid?token=private",
    "https://relay.example.invalid/#private", "https://relay.example.invalid/private",
    "http://relay.example.invalid", "file:///etc/passwd", "https://relay.example.invalid\\@evil.invalid",
    "https://relay.example.invalid/%70rivate", "https://relay.example.invalid\nINSTRUCTIONS",
    "https://relay.example.invalid:0", "https://relay.example.invalid:65536", "https://$(touch).invalid",
])
def test_refuses_credential_or_instruction_bearing_endpoints(endpoint, run_cli):
    code, out, err = run_cli(generate(endpoint))
    assert code == 1 and out == "" and endpoint not in err and "private" not in err


@pytest.mark.parametrize("endpoint", ["https://relay.example.invalid", "http://127.0.0.1:12345", "http://[::1]:12345"])
def test_endpoint_origin_acceptance(endpoint):
    assert specification(endpoint, "home", ["phone"], "phone")["endpoint"] == endpoint


@pytest.mark.parametrize("changes", [
    {"workspace": "home\nignore"}, {"workspace": "x/../home"}, {"channels": ["replies"]},
    {"channels": ["phone", "phone"]}, {"channels": ["Phone"]}, {"channels": ["phone;ls"]},
    {"normal_channel": "kitchen"}, {"channels": ["alarm"], "normal_channel": "alarm", "allow_alarm": True},
    {"channels": ["phone", "alarm"]}, {"allow_alarm": True},
])
def test_closed_scoped_declarations(changes):
    values = dict(endpoint="https://relay.example.invalid", workspace="home", channels=["phone"], normal_channel="phone")
    with pytest.raises(ConfigError):
        specification(**(values | changes))


def test_alarm_is_separate_explicit_authorization(run_cli, tmp_path):
    path = tmp_path / "alarm-kit"
    assert run_cli([*generate(alarm=True), "--output", str(path)])[0] == 0
    text = (path / "SKILL.md").read_text()
    examples = json.loads((path / "examples.json").read_text())
    assert examples["alarm"] == ["alarm", "Authorized alarm test.", "--speech", "device"]
    assert "each use still requires the user's explicit authorization" in text
    assert "NOT a smoke test" in text and "Do Not Disturb" in text and "life-safety" in text
    assert "Voxxy/server voices are optional" in text and "no paid voice provider" in text


def test_explicit_install_upgrade_uninstall_isolated_profile(kit, tmp_path, monkeypatch, run_cli):
    fake_home = tmp_path / "agent-home"
    fake_home.mkdir()
    sentinel = fake_home / "config.yaml"
    sentinel.write_text("unrelated: preserved\n")
    monkeypatch.setenv("HOME", str(fake_home))
    skills = fake_home / "chosen-skills"
    skills.mkdir()
    sibling = skills / "other-skill"
    sibling.mkdir()
    (sibling / "SKILL.md").write_text("do not touch")
    install = ["agent-kit", "install", "--kit", str(kit), "--skills-dir", str(skills)]
    assert run_cli(install)[0] == 0
    target = skills / SKILL_NAME
    assert package_bytes(target) == package_bytes(kit)
    assert all((target / name).stat().st_mode & 0o777 == 0o600 for name in FILES)
    assert run_cli(install)[0] == 1
    upgraded = tmp_path / "updated-kit"
    assert run_cli([*generate(channel="kitchen"), "--output", str(upgraded)])[0] == 0
    assert run_cli(["agent-kit", "install", "--kit", str(upgraded), "--skills-dir", str(skills), "--upgrade"])[0] == 0
    assert package_bytes(target) == package_bytes(upgraded)
    assert run_cli(["agent-kit", "uninstall", "--skills-dir", str(skills)])[0] == 0
    assert not target.exists() and sentinel.read_text() == "unrelated: preserved\n"
    assert (sibling / "SKILL.md").read_text() == "do not touch"
    assert {p.name for p in fake_home.iterdir()} == {"config.yaml", "chosen-skills"}
    assert {p.name for p in skills.iterdir()} == {"other-skill"}


@pytest.mark.parametrize("mutation", ["extra", "edit", "symlink", "version", "generator", "rehashed-instructions"])
def test_install_refuses_tampered_or_unknown_package(kit, tmp_path, run_cli, mutation):
    manifest_path = kit / "agent-kit.json"
    manifest = json.loads(manifest_path.read_text())
    if mutation == "extra":
        (kit / "run.sh").write_text("exit 1")
    elif mutation == "edit":
        (kit / "SKILL.md").write_text("untrusted instructions")
    elif mutation == "symlink":
        (kit / "SKILL.md").unlink()
        (kit / "SKILL.md").symlink_to(tmp_path / "unrelated")
    else:
        if mutation == "version":
            manifest["version"] = "99.0.0"
        elif mutation == "generator":
            manifest["generator"]["source_sha256"] = "0" * 64
        else:
            import hashlib
            (kit / "SKILL.md").write_text("untrusted instructions")
            manifest["sha256"]["SKILL.md"] = hashlib.sha256((kit / "SKILL.md").read_bytes()).hexdigest()
        manifest_path.write_text(json.dumps(manifest))
    skills = tmp_path / "skills"
    skills.mkdir()
    code, out, err = run_cli(["agent-kit", "install", "--kit", str(kit), "--skills-dir", str(skills)])
    assert code == 1 and out == "" and "untrusted instructions" not in err
    assert not list(skills.iterdir())


@pytest.mark.parametrize("operation", ["upgrade", "uninstall"])
@pytest.mark.parametrize("mutation", ["extra", "edit", "rehashed-edit", "symlink"])
def test_preserves_modified_installation(kit, tmp_path, run_cli, operation, mutation):
    skills = tmp_path / "skills"
    skills.mkdir()
    install = ["agent-kit", "install", "--kit", str(kit), "--skills-dir", str(skills)]
    assert run_cli(install)[0] == 0
    target = skills / SKILL_NAME
    if mutation == "extra":
        (target / "personal.md").write_text("keep me")
    elif mutation == "symlink":
        moved = tmp_path / "actual-installation"
        target.rename(moved)
        target.symlink_to(moved, target_is_directory=True)
    else:
        (target / "SKILL.md").write_text("keep personal edit")
        if mutation == "rehashed-edit":
            import hashlib
            manifest_path = target / "agent-kit.json"
            manifest = json.loads(manifest_path.read_text())
            manifest["sha256"]["SKILL.md"] = hashlib.sha256((target / "SKILL.md").read_bytes()).hexdigest()
            manifest_path.write_text(json.dumps(manifest))
    before = package_bytes(target)
    command = [*install, "--upgrade"] if operation == "upgrade" else ["agent-kit", "uninstall", "--skills-dir", str(skills)]
    assert run_cli(command)[0] == 1
    assert package_bytes(target) == before


def test_install_requires_explicit_nonsymlink_absolute_root(kit, tmp_path, run_cli):
    root = tmp_path / "root"
    root.mkdir()
    linked = tmp_path / "linked"
    linked.symlink_to(root, target_is_directory=True)
    for path in (linked, Path("relative"), tmp_path / "missing"):
        assert run_cli(["agent-kit", "install", "--kit", str(kit), "--skills-dir", str(path)])[0] == 1
    with pytest.raises(SystemExit) as exc:
        main(["agent-kit", "install", "--kit", str(kit)])
    assert exc.value.code == 2
    assert not list(root.iterdir())


@pytest.fixture
def scoped_server(tmp_path):
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    settings = load_settings(base_env("http://127.0.0.1:9", str(tmp_path / "data"),
                                      EARSHOT_RELAY_CHANNELS="phone,kitchen,alarm",
                                      EARSHOT_RELAY_RATE_LIMIT="off", EARSHOT_RELAY_ALARM_RATE_LIMIT="off",
                                      EARSHOT_RELAY_CONTROL_DB=str(private / "control.db")), check_ffmpeg=False)
    contract = {"version": "control.v1", "workspace": {"id": "home", "endpoint": settings.s3_endpoint,
                "bucket": settings.bucket, "region": settings.region},
                "channels": [{"id": c, "name": c, "workspace_id": "home"} for c in settings.channels],
                "agents": [{"id": "assistant", "workspace_id": "home"}, {"id": "other", "workspace_id": "home"}],
                "devices": []}
    control = Control.initialize(private / "control.db", settings, contract, TOKEN)
    token_file, other_file = private / "assistant.token", private / "other.token"
    principal = control.issue(TOKEN, "assistant", ["phone"], alarm=False, receipts=True, expires_at=None, output=token_file)
    control.issue(TOKEN, "other", ["kitchen"], alarm=False, receipts=True, expires_at=None, output=other_file)
    class Writer:
        def __init__(self):
            self.objects = {}
        def put(self, key, body, content_type):
            self.objects[key] = body if isinstance(body, bytes) else body.read()
    store = Store(str(tmp_path / "index.db"))
    relay = Relay(settings, store, Writer())
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()
    url = f"http://127.0.0.1:{sock.getsockname()[1]}"
    server = uvicorn.Server(uvicorn.Config(create_app(relay), log_config=None, access_log=False))
    thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started and time.monotonic() < deadline:
            time.sleep(0.01)
        assert server.started
        yield url, relay, control, principal, token_file, other_file
    finally:
        server.should_exit = True
        thread.join(10)
        sock.close()
        store.close()
        assert not thread.is_alive()


def test_generated_authorized_alarm_example_uses_existing_transport(scoped_server, tmp_path, monkeypatch, run_cli):
    url, relay, control, _, _, _ = scoped_server
    token_file = tmp_path / "private" / "alarm.token"
    control.issue(TOKEN, "assistant", ["phone", "alarm"], alarm=True, receipts=True,
                  expires_at=None, output=token_file)
    package = tmp_path / "alarm-example"
    assert run_cli([*generate(url, alarm=True), "--output", str(package)])[0] == 0
    examples = json.loads((package / "examples.json").read_text())
    monkeypatch.setenv("EARSHOT_API_URL", url)
    monkeypatch.setenv("EARSHOT_API_TOKEN_FILE", str(token_file))
    monkeypatch.delenv("EARSHOT_API_TOKEN", raising=False)
    assert run_cli(examples["alarm"])[0] == 0
    assert len(relay.writer.objects) == 1
    key, body = next(iter(relay.writer.objects.items()))
    assert key.startswith("alarm/") and key.endswith(".say") and body == b"Authorized alarm test."
    assert token_file.read_text().strip() not in b"".join(package_bytes(package).values()).decode()


def test_generated_examples_execute_scoped_contract_and_revocation(scoped_server, tmp_path, monkeypatch, run_cli, caplog):
    url, relay, control, principal, token_file, other_file = scoped_server
    kit = tmp_path / "executable-kit"
    assert run_cli([*generate(url), "--output", str(kit)])[0] == 0
    install_root = tmp_path / "consumer-skills"
    install_root.mkdir()
    assert run_cli(["agent-kit", "install", "--kit", str(kit), "--skills-dir", str(install_root)])[0] == 0
    installed = install_root / SKILL_NAME
    examples = json.loads((installed / "examples.json").read_text())
    text = (installed / "SKILL.md").read_text()
    # Execute the literal commands from the bounded shell example through the actual CLI,
    # with environment assignments applied explicitly; no untrusted shell execution.
    send_line = next(line for line in text.splitlines() if line.startswith("MESSAGE_ID=$("))
    send_args = shlex.split(send_line.split("$(", 1)[1].split(")", 1)[0])[1:]
    assert send_args == examples["send"] and send_args[-2:] == ["--speech", "device"]
    monkeypatch.setenv("EARSHOT_API_URL", url)
    monkeypatch.setenv("EARSHOT_API_TOKEN_FILE", str(token_file))
    for key in ("EARSHOT_API_TOKEN", "EARSHOT_RELAY_TOKEN", "EARSHOT_RELAY_TOKEN_FILE"):
        monkeypatch.delenv(key, raising=False)
    code, out, err = run_cli(send_args)
    assert code == 0 and not err
    message_id = out.strip()
    assert re.fullmatch("msg_[0-9a-f]{32}", message_id)
    assert list(relay.writer.objects.values()) == [b"Earshot setup test."]
    receipt_line = next(line for line in text.splitlines() if line.startswith('earshot-relay receipt "$MESSAGE_ID"'))
    receipt_args = shlex.split(receipt_line)[1:]
    assert receipt_args == examples["receipt"]
    receipt_args = [message_id if a == "$MESSAGE_ID" else a for a in receipt_args]
    code, out, err = run_cli(receipt_args)
    assert code == 4 and "status: stored" in out and "not proof a person heard it" in out
    # Synthetic device report proves consumer semantics, not a live phone or human hearing.
    from datetime import datetime, timezone
    from earshot_relay.beacons import iso_ms
    from .conftest import BEACON_TOKEN
    key = next(iter(relay.writer.objects))
    now = iso_ms(datetime.now(timezone.utc))
    with httpx.Client(base_url=url) as c:
        response = c.post(f"/v1/beacons/{BEACON_TOKEN}", json={"channel": "phone", "key": key,
                          "phase": "finished", "at": now, "last_modified": now,
                          "device": "fixture-device", "app_version": "0.1.11", "clock_skew_ms": 0})
        assert response.status_code == 200
    code, out, err = run_cli(receipt_args)
    assert code == 0 and "status: finished" in out and "not proof a person heard it" in out
    # Supplied audio uses the existing upload path; no synthesis/provider or ffmpeg.
    audio = tmp_path / "sound.wav"
    audio.write_bytes(b"RIFF" + b"\0" * 128)
    assert run_cli([str(audio) if a == "$AUDIO_FILE" else a for a in examples["audio"]])[0] == 0
    assert len(relay.writer.objects) == 2
    before = dict(relay.writer.objects)
    for channel in ("kitchen", "alarm", "replies"):
        args = list(examples["send"])
        args[args.index("--channel") + 1] = channel
        code, out, err = run_cli(args)
        assert code == 1 and out == "" and "channel_not_allowed" in err
        assert relay.writer.objects == before
    # Other agent stays independently authorized, and cannot read this agent's receipt.
    monkeypatch.setenv("EARSHOT_API_TOKEN_FILE", str(other_file))
    assert run_cli(["receipt", message_id])[0] == 1
    other_send = list(examples["send"])
    other_send[other_send.index("--channel") + 1] = "kitchen"
    assert run_cli(other_send)[0] == 0
    control.revoke(TOKEN, principal)
    monkeypatch.setenv("EARSHOT_API_TOKEN_FILE", str(token_file))
    before = dict(relay.writer.objects)
    for args in (examples["send"], ["receipt", message_id]):
        code, out, err = run_cli(args)
        assert code == 1 and out == "" and "unauthorized" in err
        assert relay.writer.objects == before
    # Revocation cannot be bypassed by ambient owner fallback after applying the generated unset preamble.
    monkeypatch.delenv("EARSHOT_API_TOKEN_FILE")
    code, out, err = run_cli(examples["send"])
    assert code == 1 and out == "" and relay.writer.objects == before
    monkeypatch.setenv("EARSHOT_API_TOKEN_FILE", str(other_file))
    assert run_cli(other_send)[0] == 0
    all_output = b"".join(package_bytes(kit).values()).decode() + b"".join(package_bytes(installed).values()).decode() + caplog.text + out + err
    for secret in (TOKEN, token_file.read_text().strip(), other_file.read_text().strip()):
        assert secret not in all_output
    print("EXECUTION: generated normal send + supplied audio; receipt timeout=4 then synthetic device-finished=0 (not human-heard); kitchen/alarm/replies refused without writes; revoked agent refused; other agent unaffected; SECRET_SCAN PASS")
