"""Host notify client. The caller retains IDs for a retry of the same action."""
from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx

from .event_door import MEDIA_TYPE


def main(argv=None):
    p = argparse.ArgumentParser(prog="earshot notify")
    p.add_argument("--project-file", required=True, help="trusted registered project's .project.json")
    p.add_argument("--source", required=True)
    p.add_argument("--type", required=True)
    p.add_argument("--data", default="{}", help="JSON object")
    p.add_argument("--subject")
    p.add_argument("--id", help="reuse on retries")
    p.add_argument("--correlationid", help="reuse on retries")
    p.add_argument("--time", help="reuse on retries")
    p.add_argument("--url", default="http://127.0.0.1:8766")
    p.add_argument("--token-env", required=True)
    a = p.parse_args(argv)
    try:
        with Path(a.project_file).open("rb") as manifest:
            raw_manifest = manifest.read(65537)
        if len(raw_manifest) > 65536:
            raise ValueError("project manifest too large")
        project = json.loads(raw_manifest)
        name = project.get("project_name") if isinstance(project, dict) else None
        if not isinstance(name, str) or not name.strip():
            raise ValueError("registered project name unavailable")
        token = os.environ.get(a.token_env)
        if not token:
            raise ValueError("credential unavailable")
        data = json.loads(a.data)
        if not isinstance(data, dict):
            raise ValueError("data must be a JSON object")
        event = {"id": a.id or str(uuid.uuid4()), "source": a.source, "type": a.type,
                 "time": a.time or datetime.now(timezone.utc).isoformat(), "subject": a.subject or name,
                 "correlationid": a.correlationid or str(uuid.uuid4()), "data": data}
        # Emit identity before the request so that even an unknown outcome can be retried.
        print(json.dumps({"id": event["id"], "correlationid": event["correlationid"], "time": event["time"]}), flush=True)
        response = httpx.post(a.url.rstrip("/") + "/events", content=json.dumps(event).encode(),
                              headers={"Authorization": "Bearer " + token, "Content-Type": MEDIA_TYPE}, timeout=10,
                              trust_env=False)
        received = response.json()
        code = received.get("code") if isinstance(received, dict) else None
        if code not in {"admitted", "retry", "invalid", "unsupported", "too_large", "conflict",
                        "unauthorized", "forbidden", "temporarily_unavailable", "backpressure"}:
            code = "temporarily_unavailable"
        print(json.dumps({"status": response.status_code, "code": code}))
        return 0 if response.status_code == 202 and code in {"admitted", "retry"} else 1
    except (OSError, ValueError, httpx.HTTPError):
        print("earshot notify: request unavailable or invalid; retain IDs for reconciliation", file=sys.stderr)
        return 1
