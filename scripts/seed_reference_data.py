"""Load reference / setup seed data from ``scripts/sql/seed_reference_data.sql``.

Usage:

    docker compose exec -T app python scripts/seed_reference_data.py
"""

from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_SCRIPTS = Path(__file__).resolve().parent
for _p in (_ROOT, _SCRIPTS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from apply_sql import apply_sql_file  # noqa: E402


if __name__ == "__main__":
    apply_sql_file("seed_reference_data.sql")
