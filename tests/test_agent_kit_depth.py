"""EARS-84 S2: depth failures refuse through real CLI before filesystem effects."""
import hashlib
import json

import pytest

from earshot_relay import agent_kit
from earshot_relay.agent_kit import SKILL_NAME
from .test_agent_kit import generate, kit, package_bytes, run_cli

REFUSAL = "earshot-relay: agent kit operation refused; check arguments, provenance, and unchanged local files\n"


@pytest.mark.parametrize("name", ["agent-kit.json", "examples.json", "agents.json"])
@pytest.mark.parametrize("depth", [64, 16000])
@pytest.mark.parametrize("operation", ["inspect", "install", "upgrade", "uninstall"])
def test_deep_json_refuses_without_side_effects(kit, tmp_path, run_cli, name, depth, operation):
    skills = tmp_path / "skills"
    skills.mkdir()
    sentinel = skills / "unrelated.txt"
    sentinel.write_text("preserve")
    target = skills / SKILL_NAME
    install = ["agent-kit", "install", "--kit", str(kit), "--skills-dir", str(skills)]
    if operation in ("upgrade", "uninstall"):
        assert run_cli(install)[0] == 0
    source = target if operation == "uninstall" else kit
    body = ('{"deep":' + "[" * depth + "0" + "]" * depth + "}").encode()
    assert len(body) < 40000
    (source / name).write_bytes(body)
    if name == "examples.json":
        # Matching hashes cannot make an over-depth artifact acceptable.
        manifest = json.loads((source / "agent-kit.json").read_text())
        manifest["sha256"][name] = hashlib.sha256(body).hexdigest()
        (source / "agent-kit.json").write_text(json.dumps(manifest))
    before = {str(p.relative_to(tmp_path)): p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    if operation == "inspect":
        args = ["agent-kit", "inspect", "--kit", str(kit)]
    elif operation == "uninstall":
        args = ["agent-kit", "uninstall", "--skills-dir", str(skills)]
    else:
        args = install + (["--upgrade"] if operation == "upgrade" else [])
    assert run_cli(args) == (1, "", REFUSAL)
    after = {str(p.relative_to(tmp_path)): p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    assert after == before
    assert not list(skills.glob(".earshot-kit-*"))
    if operation == "install":
        assert not target.exists()
    print(f"{operation} {name} depth={depth}: normalized refusal; all files unchanged; no staging")


@pytest.mark.parametrize("call", [1, 2])
@pytest.mark.parametrize("depth", [64, 16000])
def test_generate_validates_all_generated_json_before_output(tmp_path, monkeypatch, run_cli, call, depth):
    original = agent_kit.json.dumps
    calls = []
    def damaged_generator(value, *args, **kwargs):
        calls.append(value)
        return "[" * depth + "0" + "]" * depth if len(calls) == call else original(value, *args, **kwargs)
    monkeypatch.setattr(agent_kit.json, "dumps", damaged_generator)
    destination = tmp_path / "new-kit"
    assert run_cli([*generate(), "--output", str(destination)]) == (1, "", REFUSAL)
    assert not destination.exists() and not list(tmp_path.iterdir())


@pytest.mark.parametrize("flag", ["--workspace", "--endpoint", "--channel", "--normal-channel"])
def test_generate_rejects_deep_json_arguments_without_output(tmp_path, run_cli, flag):
    args = generate()
    args[args.index(flag) + 1] = "[" * 16000 + "0" + "]" * 16000
    assert run_cli([*args, "--output", str(tmp_path / "must-not-exist")]) == (1, "", REFUSAL)
    assert not list(tmp_path.iterdir())


def test_generated_json_and_noncanonical_shapes_use_same_refusal(kit, run_cli):
    for value in ("null", "[]", "1", '"text"', '{"x":NaN}'):
        (kit / "agent-kit.json").write_text(value)
        assert run_cli(["agent-kit", "inspect", "--kit", str(kit)]) == (1, "", REFUSAL)
