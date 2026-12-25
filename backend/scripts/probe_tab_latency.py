#!/usr/bin/env python3
"""Quick latency + cache probe for the three demo tabs. Run from backend/ with API up."""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = os.environ.get("DQ_API_BASE", "http://127.0.0.1:8002/api")


def get(path: str, timeout: float = 120.0) -> tuple[int, float, bytes]:
    url = f"{BASE}{path}"
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            body = resp.read()
            return resp.status, (time.perf_counter() - started) * 1000, body
    except urllib.error.HTTPError as exc:
        return exc.code, (time.perf_counter() - started) * 1000, exc.read(400)
    except Exception as exc:
        return 0, (time.perf_counter() - started) * 1000, str(exc).encode()


def main() -> int:
    print(f"API base: {BASE}\n")
    endpoints = [
        ("Integrations", "/integrations/databricks/connections", 45),
        ("Catalog settings", "/catalog/settings", 15),
        ("Configured tables", "/tables/databricks/list", 120),
        ("Dashboard shell", "/dashboard/shell?connection_ids=c4fce040-f105-40dd-ab85-7eee34d4fe09", 60),
    ]
    for label, path, timeout in endpoints:
        status, ms, body = get(path, timeout)
        extra = ""
        if status == 200:
            try:
                data = json.loads(body)
                if "connections" in data:
                    extra = f" count={len(data.get('connections') or [])}"
                elif "tables" in data:
                    extra = f" count={len(data.get('tables') or [])}"
            except Exception:
                pass
        print(f"  {label:20} {ms:8.0f} ms  HTTP {status}{extra}")
        if status == 0:
            print("    -> Backend unreachable or still starting. Stop --reload churn and wait for startup complete.")
            return 1

    print("\nSecond pass (cache warm):")
    for label, path, timeout in endpoints:
        status, ms, _ = get(path, min(timeout, 60))
        print(f"  {label:20} {ms:8.0f} ms  HTTP {status}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
