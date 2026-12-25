#!/usr/bin/env python3
"""Smoke tests for DQ Demo API (no Databricks required)."""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))


def main() -> int:
    from fastapi.testclient import TestClient
    from app.main import app

    client = TestClient(app)
    failures: list[str] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        if ok:
            print(f"  OK  {name}")
        else:
            print(f"FAIL  {name} {detail}")
            failures.append(name)

    print("DQ Demo smoke tests\n")

    r = client.get("/health")
    check("GET /health", r.status_code == 200 and r.json().get("service") == "dq-demo-backend")

    r = client.get("/api/health")
    check("GET /api/health", r.status_code == 200)

    r = client.get("/api/integrations/databricks/connections")
    check("GET /api/integrations/databricks/connections", r.status_code in (200, 401, 403, 500))

    r = client.get("/openapi.json")
    check("GET /openapi.json", r.status_code == 200)

    print()
    if failures:
        print(f"{len(failures)} check(s) failed")
        return 1
    print("All smoke checks passed")
    print("Note: live catalog/dashboard checks require a saved Databricks connection.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
