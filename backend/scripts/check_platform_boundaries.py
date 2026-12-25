#!/usr/bin/env python3
"""
Platform boundary checker — ensures business layers do not import GCP SDKs directly.

Run from backend/:
  python scripts/check_platform_boundaries.py
  python scripts/check_platform_boundaries.py --strict
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
APP_ROOT = BACKEND_ROOT / "app"

BANNED_PATTERNS = (
    re.compile(r"^\s*from\s+google\.cloud\b"),
    re.compile(r"^\s*import\s+google\.cloud\b"),
    re.compile(r"^\s*from\s+google\.auth\b"),
    re.compile(r"^\s*import\s+google\.auth\b"),
    re.compile(r"^\s*from\s+vertexai\b"),
    re.compile(r"^\s*import\s+vertexai\b"),
)

SCAN_DIRS = ("api", "services", "workers", "core", "domain", "middleware", "telemetry")

ALLOWED_PATH_FRAGMENTS = (
    "services/gcp/",
    "services/dependency/gcp_checker.py",
    "services/bi_connectors/",
    "services/integrations/",
    "services/lineage/extractors/",
    "services/platform/ai_feedback_store.py",
    "services/platform/catalog_stores.py",
)

GRANDFATHERED_FILES = {
    "api/routes_rules.py",
    "api/routes_integrations_connections.py",
    "api/routes_history.py",
    "api/routes_business.py",
    "api/routes_scheduler.py",
    "api/routes_lineage.py",
    "api/routes_sla.py",
    "api/routes_slo.py",
    "api/routes_admin.py",
    "api/routes_kpi.py",
    "api/routes_dashboard.py",
}


def _relative(path: Path) -> str:
    return path.relative_to(APP_ROOT).as_posix()


def _is_allowed(path: Path) -> bool:
    rel = _relative(path)
    if rel in GRANDFATHERED_FILES:
        return True
    return any(fragment in rel.replace("\\", "/") for fragment in ALLOWED_PATH_FRAGMENTS)


def scan_file(path: Path) -> list[tuple[int, str]]:
    violations: list[tuple[int, str]] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return violations
    for idx, line in enumerate(lines, start=1):
        if any(pattern.search(line) for pattern in BANNED_PATTERNS):
            violations.append((idx, line.strip()))
    return violations


def main() -> int:
    parser = argparse.ArgumentParser(description="Check platform import boundaries.")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero on any violation.")
    args = parser.parse_args()

    violations_by_file: dict[str, list[tuple[int, str]]] = {}
    for dirname in SCAN_DIRS:
        root = APP_ROOT / dirname
        if not root.exists():
            continue
        for path in root.rglob("*.py"):
            if _is_allowed(path):
                continue
            hits = scan_file(path)
            if hits:
                violations_by_file[_relative(path)] = hits

    if not violations_by_file:
        print("Platform boundary check: OK (no violations in scanned paths)")
        return 0

    print("Platform boundary check: violations found")
    for rel, hits in sorted(violations_by_file.items()):
        print(f"\n{rel}")
        for line_no, text in hits:
            print(f"  L{line_no}: {text}")

    if args.strict:
        print(f"\nFAILED: {len(violations_by_file)} file(s) with direct GCP SDK imports.")
        return 1

    print(f"\nReport only: {len(violations_by_file)} file(s) grandfathered or pending migration.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
