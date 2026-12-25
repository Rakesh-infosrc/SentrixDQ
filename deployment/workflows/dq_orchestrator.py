#!/usr/bin/env python3
"""
Databricks Workflow task — Data Sentinel DQ orchestrator.

Invoked by the bundle job ``data-sentinel-dq-orchestrator``. Calls the App's
workflow tick endpoint to enqueue due schedules and process scheduler.queue.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request


def _app_base_url() -> str:
    host = os.getenv("DATABRICKS_APP_HOST") or os.getenv("DATABRICKS_HOST") or "127.0.0.1"
    port = os.getenv("DATABRICKS_APP_PORT") or os.getenv("PORT") or "8000"
    scheme = "https" if str(host).startswith("http") else "http"
    if host.startswith("http"):
        return host.rstrip("/")
    return f"{scheme}://{host}:{port}"


def main() -> int:
    token = os.getenv("SCHEDULER_SECRET_TOKEN", "")
    if not token:
        print("SCHEDULER_SECRET_TOKEN is required", file=sys.stderr)
        return 2
    url = f"{_app_base_url()}/api/scheduler/workflows/tick"
    req = urllib.request.Request(
        url,
        data=b"{}",
        headers={
            "Content-Type": "application/json",
            "X-Scheduler-Token": token,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            body = resp.read().decode("utf-8")
            print(body)
            payload = json.loads(body) if body else {}
            return 0 if resp.status < 300 else 1
    except urllib.error.HTTPError as exc:
        print(exc.read().decode("utf-8", errors="replace"), file=sys.stderr)
        return 1
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
