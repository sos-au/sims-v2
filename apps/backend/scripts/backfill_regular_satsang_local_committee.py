"""Create Regular Satsang → Local Committee leaves and remigrate skipped Convenor sevas.

Legacy filed Local Committee under Regular Seva (REGS) while assigning people to
Regular Satsang (RESAT) events. v2 rejects that cross-type pair, so those sevas
were skipped. This repair:

1. Ensures each affected centre has ``Satsang`` / ``Local Committee`` under
   ``regular_satsang``
2. Inserts the skipped ``CONV`` sevas on the existing Regular Satsang event +
   new Local Committee leaf

Dry-run by default. Apply with ``--apply``.

Example::

  uv run --project apps/backend python scripts/backfill_regular_satsang_local_committee.py \\
    --legacy-db apps/backend/.local/migration-syd-20261011/db.sqlite3 \\
    --target-db apps/backend/.local/migration-syd-20261011/sims-v2-syd.sqlite \\
    --apply
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

_STATUS_MAP = {
    "ACTV": "ACTIVE",
    "CLOSD": "CLOSED",
    "INACTV": "INACTIVE",
}


def _connect(path: Path, *, readonly: bool) -> sqlite3.Connection:
    if readonly:
        return sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")


def _new_id() -> str:
    return str(uuid.uuid7())


def _sevadar_uuid(target: sqlite3.Connection, legacy_sevadar_id: int | str) -> str | None:
    row = target.execute(
        "SELECT entity_uuid FROM external_identifier_alias "
        "WHERE namespace = 'sevadar' AND identifier_type = 'LEGACY' AND external_id = ?",
        (str(legacy_sevadar_id),),
    ).fetchone()
    return row[0] if row else None


def _centre_for_sevadar(target: sqlite3.Connection, sevadar_id: str) -> tuple[str, str, str]:
    row = target.execute(
        """
        SELECT c.id, c.code, c.name
        FROM sevadar sv
        JOIN sangat s ON s.id = sv.sangat_id
        JOIN centre c ON c.id = s.centre_id
        WHERE sv.id = ?
        """,
        (sevadar_id,),
    ).fetchone()
    if row is None:
        raise RuntimeError(f"centre not found for sevadar {sevadar_id}")
    return str(row[0]), str(row[1]), str(row[2])


def _regular_satsang_type(target: sqlite3.Connection) -> str:
    row = target.execute(
        "SELECT id FROM event_type WHERE code = 'regular_satsang'"
    ).fetchone()
    if row is None:
        raise RuntimeError("event_type regular_satsang is missing")
    return str(row[0])


def _regular_satsang_event(
    target: sqlite3.Connection, *, centre_id: str, centre_name: str
) -> str:
    row = target.execute(
        """
        SELECT e.id FROM event e
        JOIN event_type et ON et.id = e.event_type_id
        WHERE e.centre_id = ? AND et.code = 'regular_satsang'
        ORDER BY CASE WHEN e.name = ? THEN 0 ELSE 1 END, e.name
        """,
        (centre_id, f"Regular Satsang {centre_name}"),
    ).fetchone()
    if row is None:
        raise RuntimeError(f"no Regular Satsang event for centre {centre_name}")
    return str(row[0])


def _find_local_committee(
    target: sqlite3.Connection, *, centre_id: str, event_type_id: str
) -> str | None:
    row = target.execute(
        """
        SELECT id FROM seva_area
        WHERE parent_centre_id = ?
          AND event_type_id = ?
          AND name = 'Local Committee'
        ORDER BY depth DESC, code
        LIMIT 1
        """,
        (centre_id, event_type_id),
    ).fetchone()
    return str(row[0]) if row else None


def _ensure_local_committee(
    target: sqlite3.Connection,
    *,
    centre_id: str,
    event_type_id: str,
) -> tuple[str, bool]:
    """Return Local Committee leaf id; create Satsang category + leaf if missing."""
    existing = _find_local_committee(
        target, centre_id=centre_id, event_type_id=event_type_id
    )
    if existing is not None:
        return existing, False

    now = _now()
    category = target.execute(
        """
        SELECT id FROM seva_area
        WHERE parent_centre_id = ? AND event_type_id = ? AND name = 'Satsang' AND depth = 0
        """,
        (centre_id, event_type_id),
    ).fetchone()
    if category is None:
        category_id = _new_id()
        target.execute(
            """
            INSERT INTO seva_area (
                id, parent_id, event_type_id, name, code, depth, is_active,
                created_by, created_at, updated_by, updated_at,
                parent_centre_id, sort_order
            ) VALUES (?, NULL, ?, 'Satsang', 'regular_satsang.satsang', 0, 1,
                      'backfill_regular_satsang_local_committee', ?,
                      'backfill_regular_satsang_local_committee', ?, ?, 0)
            """,
            (category_id, event_type_id, now, now, centre_id),
        )
    else:
        category_id = str(category[0])

    leaf_id = _new_id()
    target.execute(
        """
        INSERT INTO seva_area (
            id, parent_id, event_type_id, name, code, depth, is_active,
            created_by, created_at, updated_by, updated_at,
            parent_centre_id, sort_order
        ) VALUES (?, ?, ?, 'Local Committee',
                  'regular_satsang.satsang.local_committee', 1, 1,
                  'backfill_regular_satsang_local_committee', ?,
                  'backfill_regular_satsang_local_committee', ?, ?, 0)
        """,
        (leaf_id, category_id, event_type_id, now, now, centre_id),
    )
    return leaf_id, True


def _legacy_conv_rows(legacy: sqlite3.Connection) -> list[sqlite3.Row]:
    legacy.row_factory = sqlite3.Row
    return list(
        legacy.execute(
            """
            SELECT s.id AS legacy_seva_id, s.sevadar_id, s.role_id, s.status_id,
                   s.start_date, s.end_date, s.comments,
                   a.seva_sub_area, e.name AS event_name
            FROM sevamgmt_seva s
            JOIN sevamgmt_seva_area_detail a ON a.id = s.assigned_team_id
            JOIN sevamgmt_event e ON e.id = s.event_id
            WHERE s.role_id = 'CONV'
              AND a.seva_sub_area = 'Local Committee'
              AND e.type_id = 'RESAT'
              AND a.event_type_id = 'REGS'
            ORDER BY s.id
            """
        )
    )


def run(*, legacy_db: Path, target_db: Path, apply: bool) -> int:
    legacy = _connect(legacy_db, readonly=True)
    # Always open writable so dry-run can use a rollback transaction for preview.
    target = _connect(target_db, readonly=False)
    event_type_id = _regular_satsang_type(target)
    rows = _legacy_conv_rows(legacy)

    if not apply:
        target.execute("BEGIN")

    centres_created: set[str] = set()
    inserts = 0
    already = 0
    skipped = 0

    for row in rows:
        sevadar_id = _sevadar_uuid(target, row["sevadar_id"])
        if sevadar_id is None:
            print(f"skip legacy_seva={row['legacy_seva_id']}: sevadar not migrated")
            skipped += 1
            continue

        centre_id, centre_code, centre_name = _centre_for_sevadar(target, sevadar_id)
        event_id = _regular_satsang_event(
            target, centre_id=centre_id, centre_name=centre_name
        )
        leaf_id, created = _ensure_local_committee(
            target, centre_id=centre_id, event_type_id=event_type_id
        )
        if created:
            centres_created.add(centre_code)

        existing = target.execute(
            """
            SELECT id FROM seva
            WHERE sevadar_id = ?
              AND event_id = ?
              AND seva_area_id = ?
              AND ifnull(start_date, '') = ifnull(?, '')
              AND ifnull(end_date, '') = ifnull(?, '')
              AND deleted_at IS NULL
            """,
            (sevadar_id, event_id, leaf_id, row["start_date"], row["end_date"]),
        ).fetchone()
        if existing is not None:
            already += 1
            print(
                f"already legacy_seva={row['legacy_seva_id']} centre={centre_code} "
                f"seva={existing[0]}"
            )
            continue

        status = _STATUS_MAP.get(str(row["status_id"]), "ACTIVE")
        now = _now()
        seva_id = _new_id()
        target.execute(
            """
            INSERT INTO seva (
                id, sevadar_id, event_id, seva_area_id, role, status,
                start_date, end_date, comments, deleted_at,
                created_by, created_at, updated_by, updated_at
            ) VALUES (?, ?, ?, ?, 'CONVENOR', ?, ?, ?, ?, NULL,
                      'backfill_regular_satsang_local_committee', ?,
                      'backfill_regular_satsang_local_committee', ?)
            """,
            (
                seva_id,
                sevadar_id,
                event_id,
                leaf_id,
                status,
                row["start_date"],
                row["end_date"],
                row["comments"] or None,
                now,
                now,
            ),
        )
        inserts += 1
        print(
            f"{'would insert' if not apply else 'inserted'} "
            f"legacy_seva={row['legacy_seva_id']} centre={centre_code} "
            f"role=CONVENOR status={status} "
            f"{row['start_date']}..{row['end_date']} seva={seva_id}"
        )

    print(f"legacy CONV Local Committee RESAT+REGS: {len(rows)}")
    print(f"centres Local Committee created under regular_satsang: {sorted(centres_created)}")
    print(f"seva inserts: {inserts}")
    print(f"already present: {already}")
    print(f"skipped: {skipped}")

    if not apply:
        target.rollback()
        print("dry-run only; pass --apply to write")
        return 0

    target.commit()
    print("applied")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--legacy-db", type=Path, required=True)
    parser.add_argument("--target-db", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    if not args.legacy_db.is_file():
        print(f"legacy db not found: {args.legacy_db}", file=sys.stderr)
        return 2
    if not args.target_db.is_file():
        print(f"target db not found: {args.target_db}", file=sys.stderr)
        return 2
    return run(legacy_db=args.legacy_db, target_db=args.target_db, apply=args.apply)


if __name__ == "__main__":
    raise SystemExit(main())
