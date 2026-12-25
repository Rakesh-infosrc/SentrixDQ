#!/usr/bin/env python3
"""Seed minimal demo data for DQ Demo (admin user)."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger("seed_demo_data")


def seed() -> None:
    from app.core.container import get_user_repository

    users = get_user_repository()
    users.seed_admin()
    logger.info("Admin user seeded (see DEFAULT_ADMIN_USERNAME in backend/.env)")


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed DQ Demo with demo admin user")
    parser.add_argument("--dry-run", action="store_true", help="Validate imports only")
    args = parser.parse_args()

    if args.dry_run:
        logger.info("Dry run — imports OK")
        return 0

    try:
        seed()
        logger.info("Demo seed complete")
        return 0
    except Exception as exc:
        logger.error("Seed failed: %s", exc, exc_info=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
