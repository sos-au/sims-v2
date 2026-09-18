#!/usr/bin/env python3
"""Extract approved non-person configuration from legacy Django SQLite."""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
from pathlib import Path
from typing import Any

FORBIDDEN_TABLES = frozenset(
    {
        "sangat_person",
        "sevadar",
        "sevamgmt_sevadar",
        "sevamgmt_sevadar_availability",
        "sevamgmt_sevadar_certificate",
        "sevamgmt_sevadar_document",
        "sevamgmt_sevadar_languages",
        "sevamgmt_sevadar_skills",
        "sevamgmt_skill",
        "sevamgmt_sevadar_idcard",
        "sangat_family",
        "sangat_family_member",
        "configmgmt_address",
        "configmgmt_sotsuser",
    }
)

QUERIES = {
    "codes": (
        "configmgmt_codes",
        "SELECT field_name, field_value, sequence, effective_date, effective_status, "
        "long_description, short_description FROM configmgmt_codes "
        "ORDER BY field_name, sequence, field_value",
    ),
    "centres": (
        "configmgmt_centre",
        "SELECT centre_id, centre_name, type_id FROM configmgmt_centre ORDER BY centre_id",
    ),
    "certificates": (
        "sevamgmt_certificate",
        "SELECT id, name, requires_id, requires_exp_dt, add_to_seva_report "
        "FROM sevamgmt_certificate ORDER BY id",
    ),
    "documents": (
        "sevamgmt_sevadardoc",
        "SELECT id, doc_name FROM sevamgmt_sevadardoc ORDER BY id",
    ),
    "seva_area_details": (
        "sevamgmt_seva_area_detail",
        "SELECT id, seva_sub_area, category_id, event_type_id, seva_area_id, status_id "
        "FROM sevamgmt_seva_area_detail ORDER BY id",
    ),
    "events": (
        "sevamgmt_event",
        "SELECT id, name, start_date, end_date, centre_id, type_id FROM sevamgmt_event "
        "ORDER BY start_date, name",
    ),
}

CENTRE_CODES = {
    "sydney": "SYD",
    "melbourne": "MEL",
    "darwin": "DRW",
    "launceston": "LST",
    "hobart": "HBA",
    "adelaide": "ADL",
}

APPROVED_EVENT_NAME = re.compile(
    r"^(?:Master Tour|Regular Satsang|Regular Seva|Annual Satsang) "
    r"(?:Sydney|Melbourne|Darwin|Launceston|Hobart)(?: \d{4})?$|^National Seva Day$"
)
RETIRED_CODE_FIELDS = frozenset({"skill", "skill type", "skill_type"})
REMOVED_DEMO_CERTIFICATE_IDS = frozenset({"5", "6"})
REMOVED_DEMO_CERTIFICATE_NAMES = frozenset({"third booster"})


def _is_removed_demo_certificate(row: dict[str, Any]) -> bool:
    certificate_id = str(row.get("id", "")).strip()
    name = str(row.get("name", "")).strip().casefold()
    return (
        certificate_id in REMOVED_DEMO_CERTIFICATE_IDS
        or name in REMOVED_DEMO_CERTIFICATE_NAMES
        or "covid" in name
    )


def _is_removed_demo_code(row: dict[str, Any]) -> bool:
    return "covid" in str(row.get("field_name", "")).strip().casefold()


PROVENANCE_EXCLUDED_TABLES = frozenset(
    table for table in FORBIDDEN_TABLES if "skill" not in table.casefold()
)


def _rows(connection: sqlite3.Connection, table: str, query: str) -> list[dict[str, Any]]:
    lowered = query.casefold()
    tokens = set(re.findall(r"[a-z0-9_]+", lowered))
    if any(forbidden in tokens for forbidden in FORBIDDEN_TABLES):
        raise RuntimeError(f"forbidden table in query: {table}")
    cursor = connection.execute(query)
    columns = [description[0] for description in cursor.description or []]
    return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]


def _centre_code(name: str) -> str:
    code = CENTRE_CODES.get(name.strip().casefold())
    if code is None:
        raise ValueError(f"unmapped legacy centre: {name}")
    return code


def _is_retired_code(row: dict[str, Any]) -> bool:
    field_name = str(row.get("field_name", "")).strip().casefold()
    return field_name in RETIRED_CODE_FIELDS


def extract(source: Path) -> dict[str, Any]:
    if source.name in {"db.sqlite3", "legacy_db.sqlite3", "sims.db"}:
        source = source.resolve()
    connection = sqlite3.connect(f"file:{source.resolve()}?mode=ro", uri=True)
    connection.execute("PRAGMA query_only = ON")
    try:
        data = {key: _rows(connection, table, query) for key, (table, query) in QUERIES.items()}
    finally:
        connection.close()

    centre_codes = {row["centre_id"]: _centre_code(row["centre_name"]) for row in data["centres"]}
    corrections: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    for row in data["events"]:
        if not APPROVED_EVENT_NAME.fullmatch(str(row["name"])):
            raise ValueError(f"unexpected non-person legacy event name: {row['name']}")
        start_date = row["start_date"]
        end_date = row["end_date"]
        if start_date and end_date and end_date < start_date:
            corrections.append(
                {
                    "event_id": row["id"],
                    "field": "end_date",
                    "original_value": end_date,
                    "corrected_value": start_date,
                    "reason": "legacy end date precedes start date",
                }
            )
            end_date = start_date
        events.append(
            {
                "id": row["id"],
                "name": row["name"],
                "start_date": start_date,
                "end_date": end_date,
                "centre_code": centre_codes[row["centre_id"]],
                "type_code": row["type_id"],
            }
        )
    return {
        "schema_version": 1,
        "provenance": {
            "source": "legacy_django_configuration",
            "contains_person_data": False,
            "excluded_tables": sorted(PROVENANCE_EXCLUDED_TABLES),
        },
        "codes": [
            row
            for row in data["codes"]
            if not _is_retired_code(row) and not _is_removed_demo_code(row)
        ],
        "centres": [
            {
                "code": _centre_code(row["centre_name"]),
                "name": row["centre_name"],
                "type_code": row["type_id"],
            }
            for row in data["centres"]
        ],
        "certificates": [
            row for row in data["certificates"] if not _is_removed_demo_certificate(row)
        ],
        "documents": data["documents"],
        "seva_area_details": data["seva_area_details"],
        "events": events,
        "corrections": corrections,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parents[1]
        / "apps/backend/fixtures/reference/legacy_configuration.json",
    )
    args = parser.parse_args()
    payload = extract(args.source)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    print(f"PASS: extracted non-person configuration to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
