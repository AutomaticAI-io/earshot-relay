"""The strict real-wire gate must be installed in documented test environments."""
from pathlib import Path
import tomllib

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_ci_and_image_test_jobs_install_the_discovery_extra():
    for name in ("ci.yml", "image.yml"):
        workflow = yaml.safe_load((ROOT / ".github/workflows" / name).read_text())
        commands = [step["run"] for step in workflow["jobs"]["test"]["steps"] if "run" in step]
        assert "uv sync --locked --extra discovery" in commands, name
        assert "uv run pytest -q" in commands, name
        assert commands.index("uv sync --locked --extra discovery") < commands.index("uv run pytest -q")


def test_development_installs_extra_without_making_it_a_runtime_dependency():
    development = (ROOT / "README.md").read_text().split("## Development", 1)[1]
    assert "uv sync --locked --extra discovery" in development
    assert "uv run --extra discovery pytest -q" in development
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert any(value.startswith("zeroconf") for value in project["optional-dependencies"]["discovery"])
    assert not any(value.startswith("zeroconf") for value in project["dependencies"])
