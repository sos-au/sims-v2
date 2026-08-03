"""Bounded legacy headshot backfill.

Dry-run is default. Apply one bounded batch with ``--apply``:

    python scripts/backfill_headshots.py --apply --limit 100
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import asdict

from sqlmodel import Session  # noqa: E402

# Make the repo root importable when run as `python scripts/...`.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app.models  # noqa: E402, F401
from app.core.database import engine  # noqa: E402
from app.services.headshot_backfill import backfill_headshots  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Backfill legacy sangat headshots.")
    parser.add_argument("--apply", action="store_true", help="Write changes; dry-run is default")
    parser.add_argument(
        "--limit", type=int, default=100, help="Process at most N rows (maximum 500)"
    )
    parser.add_argument(
        "--after-id", help="Resume scan after this master file ID returned by a previous run"
    )
    args = parser.parse_args()

    with Session(engine) as db:
        report = backfill_headshots(
            db, limit=args.limit, dry_run=not args.apply, after_id=args.after_id
        )
    mode = "apply" if args.apply else "dry-run"
    print(f"mode: {mode}")
    for key, value in asdict(report).items():
        print(f"{key}: {value}")
    return 1 if report.errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
