"""Migrate legacy weekday availability into sevadar_availability.

RETIRED (Decision 028 / Plan 24 Package 2): this script must not recreate
availability rows. Historical Django source remains migration evidence only;
forward schema cleanup waits on Plan 24 ``RETIREMENT_ACTIVE`` handoffs.

Previously:

    docker compose exec -T -e PYTHONPATH=/app -w /app app python scripts/migrate_availability.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.availability_retirement import deny_availability_import  # noqa: E402

if __name__ == "__main__":
    deny_availability_import(writer="scripts/migrate_availability.py")
