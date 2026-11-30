"""Reproduce EARS-91 frozen-source gates, including the full default relay suite.

Archive the candidate to RUN/tree. Make RUN/{home,hermes,tmp,cache} mode 0700.
Invoke with python -I -B in env -i; see docs/verification/ears-91-protected-receipts.md.
The reviewed EARS-84 full-suite boundary remains byte-for-byte unchanged. Python
children inherit it through sitecustomize; the parent explicitly loads it because
-I intentionally ignores PYTHONPATH. This is a Python guard, not an OS sandbox.
"""
from __future__ import annotations

import argparse
import ast
import faulthandler
import os
from pathlib import Path
import runpy
import shutil
import socket
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-root", type=Path, required=True)
    parser.add_argument("--mode", choices=("full", "openapi", "syntax"), required=True)
    args = parser.parse_args()
    run = args.run_root.resolve()
    tree = Path(__file__).resolve().parents[1]
    assert tree == run / "tree" and run.stat().st_mode & 0o077 == 0
    required = {"AWS_ACCESS_KEY_ID": "fixture", "AWS_SECRET_ACCESS_KEY": "fixture-secret",
                "AWS_EC2_METADATA_DISABLED": "true", "NO_PROXY": "*", "LC_CTYPE": "C.UTF-8"}
    assert set(os.environ) <= {*required, "PATH", "HOME", "HERMES_HOME", "TMPDIR", "XDG_CACHE_HOME", "GIT_DIR"}
    assert all(os.environ.get(k) == v for k, v in required.items())
    for name in ("HOME", "HERMES_HOME", "TMPDIR", "XDG_CACHE_HOME"):
        path = Path(os.environ[name]).resolve()
        assert path.is_relative_to(run) and path.is_dir() and path.stat().st_mode & 0o077 == 0
    guard = run / "guard"
    guard.mkdir(mode=0o700, exist_ok=True)
    shutil.copyfile(tree / "docs/verification/ears-84-evidence/full-suite-guard.py", guard / "sitecustomize.py")
    os.environ.update(PYTHONPATH=os.pathsep.join(map(str, (guard, tree / "src", tree))),
                      PYTHONDONTWRITEBYTECODE="1", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
    runpy.run_path(str(guard / "sitecustomize.py"), run_name="ears91_guard")
    # Prove denial before importing application/tests. No arbitrary subprocess,
    # shell, DNS, unrelated loopback or external IP may reach a live service.
    for address in (("127.0.0.1", 9), ("203.0.113.1", 443)):
        try:
            with socket.socket() as probe:
                probe.connect(address)
        except ConnectionRefusedError:
            pass
        else:
            raise AssertionError("fixture destination guard missing")
    for action in (lambda: socket.getaddrinfo("fixture.invalid", 443),
                   lambda: subprocess.Popen(["/bin/true"]), lambda: os.system("true")):
        try:
            action()
        except (OSError, AssertionError):
            pass
        else:
            raise AssertionError("operational guard missing")
    print("GUARD self-check PASS: external IP, unrelated loopback, DNS, subprocess, shell refused", flush=True)
    sys.path[:0] = [str(tree / "src"), str(tree)]
    os.chdir(tree)
    faulthandler.dump_traceback_later(240)
    try:
        if args.mode == "full":
            import pytest
            return pytest.main(["-q", "-p", "no:cacheprovider", "--basetemp", str(run / "tmp/full-pytest"), "tests"])
        if args.mode == "openapi":
            sys.argv = [str(tree / "scripts/gen_openapi.py"), "--check"]
            runpy.run_path(sys.argv[0], run_name="__main__")
        else:
            files = [*tree.glob("src/**/*.py"), *tree.glob("tests/**/*.py"), *tree.glob("scripts/**/*.py")]
            for file in files:
                ast.parse(file.read_bytes(), filename=str(file))
            print(f"AST syntax: {len(files)} Python files passed; no configured standalone linter")
    finally:
        faulthandler.cancel_dump_traceback_later()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
