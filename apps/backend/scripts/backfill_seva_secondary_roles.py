"""Repair seva.role for tour secondary / third-incharge codes collapsed to SEVADAR.

Sydney-style ``migrate_legacy`` imports mapped unknown Role codes to SEVADAR.
Match migrated rows by sevadar LEGACY alias + start/end dates + area name.

When several legacy rows share that key (e.g. SECSEV + SECSEVB, or HSEVADR +
SEVADAR), resolve against the full legacy peer set: claim unique
already-correct roles first, then pair leftovers by legacy id ↔ target
created_at (import order).

Dry-run by default. Apply with ``--apply``.

Example::

  uv run --project apps/backend python scripts/backfill_seva_secondary_roles.py \\
    --legacy-db apps/backend/.local/migration-syd-20261011/db.sqlite3 \\
    --target-db apps/backend/.local/migration-syd-20261011/sims-v2-syd.sqlite
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

# Legacy Role codes that should become first-class SevaRole values.
_ROLE_MAP = {
    "SECSEV": "SECONDARY",
    "SECSEVB": "SECONDARY_BEFORE",
    "SECSEVA": "SECONDARY_AFTER",
    "3rd_INC": "THIRD_INCHARGE",
    "SECR": "SECRETARY",
    "ASSI": "ASSISTANT_SECRETARY",
    "TREA": "TREASURER",
    "CONV": "CONVENOR",
    "NATITRS": "NATIONAL_TREASURER",
    "CHAIR": "CHAIRMAN",
    "REPR": "REPRESENTATIVE",
    "HSEVADR": "HEAD_SEVADAR",
    "2ND_INC": "SECOND_INCHARGE",
    "RELISVDR": "RELIEF_SEVADAR",
}

# Peers that share an area/date with a mapped role and help disambiguate.
_PEER_ROLES = frozenset({*_ROLE_MAP, "SEVADAR"})


def _connect(path: Path, *, readonly: bool) -> sqlite3.Connection:
    if readonly:
        return sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    return sqlite3.connect(path)


def _sevadar_uuid(target: sqlite3.Connection, legacy_sevadar_id: int | str) -> str | None:
    row = target.execute(
        "SELECT entity_uuid FROM external_identifier_alias "
        "WHERE namespace = 'sevadar' AND identifier_type = 'LEGACY' AND external_id = ?",
        (str(legacy_sevadar_id),),
    ).fetchone()
    return row[0] if row else None


def _wanted(role_id: str) -> str:
    return _ROLE_MAP.get(role_id, "SEVADAR")


def _target_rows(
    target: sqlite3.Connection,
    *,
    sevadar_id: str,
    start_date: str | None,
    end_date: str | None,
    area_name: str | None,
) -> list[tuple[str, str, str]]:
    """Return (seva_id, role, created_at) for the match key."""
    rows = target.execute(
        """
        SELECT sv.id, sv.role, sv.created_at, sa.name
        FROM seva sv
        JOIN seva_area sa ON sa.id = sv.seva_area_id
        WHERE sv.sevadar_id = ?
          AND ifnull(sv.start_date, '') = ifnull(?, '')
          AND ifnull(sv.end_date, '') = ifnull(?, '')
          AND sv.deleted_at IS NULL
        ORDER BY sv.created_at, sv.id
        """,
        (sevadar_id, start_date, end_date),
    ).fetchall()
    if area_name:
        by_area = [r for r in rows if r[3] == area_name]
        rows = by_area or rows
    return [(r[0], r[1], r[2]) for r in rows]


def _pair_group(
    legacy_peers: list[tuple[int, str]],
    targets: list[tuple[str, str, str]],
) -> tuple[dict[int, tuple[str, str, str]], list[int]]:
    """Pair legacy peers to targets.

    Returns (legacy_id -> (target_id, current_role, wanted), unpaired_legacy_ids).
    """
    unused = list(targets)
    assigned: dict[int, tuple[str, str, str]] = {}

    peers = [(lid, role_id, _wanted(role_id)) for lid, role_id in sorted(legacy_peers)]

    # Prefer a unique already-correct role match (lead + sevadar duplicates).
    for lid, role_id, wanted in peers:
        hits = [t for t in unused if t[1] == wanted]
        if len(hits) == 1:
            assigned[lid] = (hits[0][0], hits[0][1], wanted)
            unused.remove(hits[0])

    remaining = [(lid, role_id, wanted) for lid, role_id, wanted in peers if lid not in assigned]
    if not remaining:
        return assigned, []
    if len(remaining) != len(unused):
        return assigned, [lid for lid, _, _ in remaining]

    unused.sort(key=lambda t: (t[2], t[0]))
    for (lid, _role_id, wanted), target_row in zip(remaining, unused, strict=True):
        assigned[lid] = (target_row[0], target_row[1], wanted)
    return assigned, []


def run(*, legacy_db: Path, target_db: Path, apply: bool) -> int:
    legacy = _connect(legacy_db, readonly=True)
    target = _connect(target_db, readonly=not apply)

    peer_roles = tuple(_PEER_ROLES)
    placeholders = ",".join("?" * len(peer_roles))
    # All peers (mapped roles + SEVADAR) so duplicate area/date rows can be paired.
    peer_rows = list(
        legacy.execute(
            f"""
            SELECT s.id, s.sevadar_id, s.role_id, s.start_date, s.end_date,
                   a.seva_sub_area
            FROM sevamgmt_seva s
            LEFT JOIN sevamgmt_seva_area_detail a ON a.id = s.assigned_team_id
            WHERE s.role_id IN ({placeholders})
            ORDER BY s.id
            """,
            peer_roles,
        )
    )

    # Group by sevadar + dates + area (legacy sevadar id until alias resolved).
    groups: dict[tuple[int, str | None, str | None, str | None], list[tuple[int, str]]] = (
        defaultdict(list)
    )
    for legacy_id, sevadar_id, role_id, start_date, end_date, area_name in peer_rows:
        groups[(sevadar_id, start_date, end_date, area_name)].append((legacy_id, role_id))

    updated: Counter[str] = Counter()
    already: Counter[str] = Counter()
    unmatched: Counter[str] = Counter()
    ambiguous: Counter[str] = Counter()
    plans: list[tuple[str, str, str]] = []
    planned_targets: set[str] = set()
    considered = 0

    for (sevadar_id, start_date, end_date, area_name), peers in groups.items():
        mapped_peers = [(lid, rid) for lid, rid in peers if rid in _ROLE_MAP]
        if not mapped_peers:
            continue

        alias = _sevadar_uuid(target, sevadar_id)
        if alias is None:
            for _lid, role_id in mapped_peers:
                unmatched[role_id] += 1
                considered += 1
            continue

        targets = _target_rows(
            target,
            sevadar_id=alias,
            start_date=start_date,
            end_date=end_date,
            area_name=area_name,
        )
        if not targets:
            for _lid, role_id in mapped_peers:
                unmatched[role_id] += 1
                considered += 1
            continue

        assigned, unpaired = _pair_group(peers, targets)
        unpaired_set = set(unpaired)

        for lid, role_id in mapped_peers:
            considered += 1
            if lid in unpaired_set or lid not in assigned:
                ambiguous[role_id] += 1
                continue
            seva_id, current_role, wanted = assigned[lid]
            if current_role == wanted:
                already[role_id] += 1
                continue
            if current_role not in {"SEVADAR", "SECRETARY"} and current_role != wanted:
                unmatched[role_id] += 1
                continue
            if seva_id in planned_targets:
                ambiguous[role_id] += 1
                continue
            plans.append((seva_id, wanted, role_id))
            planned_targets.add(seva_id)
            updated[role_id] += 1

    print(f"legacy mapped rows considered: {considered}")
    print(f"would update: {dict(updated)} sum={sum(updated.values())}")
    print(f"already correct: {dict(already)} sum={sum(already.values())}")
    print(f"unmatched: {dict(unmatched)} sum={sum(unmatched.values())}")
    print(f"ambiguous: {dict(ambiguous)} sum={sum(ambiguous.values())}")

    if not apply:
        print("dry-run only; pass --apply to write")
        return 0

    for seva_id, wanted, _role_id in plans:
        target.execute("UPDATE seva SET role = ? WHERE id = ?", (wanted, seva_id))
    target.commit()
    print(f"applied: {len(plans)}")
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
