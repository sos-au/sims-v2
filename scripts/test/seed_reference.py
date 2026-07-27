"""Load reference / setup seed data from ``scripts/test/sql/seed_reference.sql``.

Usage:

    docker compose exec -T app python scripts/test/seed_reference.py
"""

from __future__ import annotations

import sys
from pathlib import Path

_TEST = Path(__file__).resolve().parent
_ROOT = _TEST.parent.parent
for _p in (_ROOT, _TEST):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from apply_sql import apply_sql_file  # noqa: E402


if __name__ == "__main__":
    apply_sql_file("seed_reference.sql")
