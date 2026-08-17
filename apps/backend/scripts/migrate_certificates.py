"""Migrate legacy certificates into the certificate tables.

Legacy skills are intentionally excluded. Skills are retired and must not be
written to the v2 database.
"""

from __future__ import annotations

import os
import re
import sqlite3
from collections.abc import Iterable, Mapping
from datetime import date, datetime
from typing import Any

from sqlalchemy import Connection, text

from app.core.database import create_configured_engine
from app.models.base import new_uuid

MAX_CERTIFICATE_CODE_LENGTH = 32


def stable_certificate_code(
    name: str | None,
    legacy_id: int,
    used_codes: Mapping[str, int],
) -> str:
    """Build deterministic, bounded codes for imported certificate types."""
    compact_name = re.sub(r"[^A-Z0-9]", "", (name or "").upper())
    if compact_name == "WWCC" or "WORKINGWITHCHILDREN" in compact_name:
        base = "WWCC"
    else:
        base = re.sub(r"[^A-Z0-9]+", "_", (name or "").upper()).strip("_")
        base = base or f"CERT_{legacy_id}"
        base = base[:MAX_CERTIFICATE_CODE_LENGTH].rstrip("_")

    if base not in used_codes or used_codes[base] == legacy_id:
        return base

    for attempt in range(1000):
        suffix = f"_{legacy_id}" if attempt == 0 else f"_{legacy_id}_{attempt}"
        prefix_length = MAX_CERTIFICATE_CODE_LENGTH - len(suffix)
        if prefix_length < 1:
            candidate = f"CERT_{legacy_id}_{attempt}"[:MAX_CERTIFICATE_CODE_LENGTH]
        else:
            candidate = f"{base[:prefix_length].rstrip('_')}{suffix}"
        if candidate not in used_codes or used_codes[candidate] == legacy_id:
            return candidate
    raise RuntimeError(f"Could not allocate certificate code for legacy ID {legacy_id}")


def build_certificate_codes(rows: Iterable[Mapping[str, Any]]) -> dict[int, str]:
    """Map legacy certificate IDs to stable unique codes."""
    codes: dict[int, str] = {}
    used_codes: dict[str, int] = {}
    for row in sorted(rows, key=lambda item: int(item["id"])):
        legacy_id = int(row["id"])
        code = stable_certificate_code(row["name"], legacy_id, used_codes)
        codes[legacy_id] = code
        used_codes[code] = legacy_id
    return codes


def validate_legacy_certificate_catalog(rows: Iterable[Mapping[str, Any]]) -> None:
    """Reject duplicate legacy names before target catalogue writes."""
    seen_names: dict[str, int] = {}
    for row in rows:
        name = str(row["name"] or "").strip().casefold()
        legacy_id = int(row["id"])
        if name in seen_names:
            raise RuntimeError(
                "Cannot migrate certificates: duplicate legacy certificate name "
                f"{row['name']!r} for IDs {seen_names[name]} and {legacy_id}"
            )
        seen_names[name] = legacy_id


def require_complete_certificate_type_mapping(
    certificate_rows: Iterable[Mapping[str, Any]],
    catalogue_rows: Iterable[Mapping[str, Any]],
) -> None:
    """Reject source certificate rows whose type is absent from the catalogue."""
    catalogue_ids = {int(row["id"]) for row in catalogue_rows}
    source_ids: set[int] = set()
    for row in certificate_rows:
        if row["cert_type_legacy_id"] is None:
            raise RuntimeError("Cannot migrate certificates: legacy row has no certificate type")
        source_ids.add(int(row["cert_type_legacy_id"]))
    missing_ids = sorted(source_ids - catalogue_ids)
    if missing_ids:
        values = ", ".join(str(value) for value in missing_ids[:20])
        suffix = "..." if len(missing_ids) > 20 else ""
        raise RuntimeError(
            "Cannot migrate certificates: source rows reference missing certificate types "
            f"({values}{suffix})"
        )


def parse_legacy_expiry(value: object, legacy_certificate_id: object) -> date | None:
    """Parse source expiry dates without silently discarding malformed values."""
    if value is None:
        return None
    raw_value = str(value).strip()
    if not raw_value:
        return None
    try:
        return date.fromisoformat(raw_value)
    except ValueError as exc:
        try:
            return datetime.fromisoformat(raw_value).date()
        except ValueError:
            raise RuntimeError(
                "Cannot migrate certificates: invalid expiry date for legacy certificate "
                f"{legacy_certificate_id}"
            ) from exc


def build_sevadar_map(rows: Iterable[Mapping[str, Any]]) -> dict[int, tuple[str, str]]:
    """Map unique legacy sevadar IDs to target IDs and centre IDs."""
    result: dict[int, tuple[str, str]] = {}
    for row in rows:
        legacy_id = int(row["legacy_sevadar_id"])
        current = (str(row["sid"]), str(row["centre_id"]))
        existing = result.get(legacy_id)
        if existing and existing != current:
            raise RuntimeError(f"Ambiguous target sevadar mapping for legacy ID {legacy_id}")
        result[legacy_id] = current
    return result


def require_complete_sevadar_mapping(
    certificate_rows: Iterable[Mapping[str, Any]],
    sevadar_by_legacy_id: Mapping[int, tuple[str, str]],
) -> None:
    """Reject certificate migration when any source sevadar cannot be resolved."""
    legacy_ids: set[int] = set()
    for row in certificate_rows:
        if row["legacy_sevadar_id"] is None:
            raise RuntimeError("Cannot migrate certificates: legacy row has no sevadar ID")
        legacy_ids.add(int(row["legacy_sevadar_id"]))
    missing_ids = sorted(legacy_ids - sevadar_by_legacy_id.keys())
    if missing_ids:
        preview = ", ".join(str(value) for value in missing_ids[:20])
        suffix = "..." if len(missing_ids) > 20 else ""
        raise RuntimeError(
            f"Cannot migrate certificates: target sevadars missing legacy IDs ({preview}{suffix})"
        )


def _certificate_exists(
    conn: Connection,
    *,
    sevadar_id: str,
    certificate_type_id: str,
    id_number: str | None,
    expiry_date: date | None,
) -> bool:
    row = conn.execute(
        text(
            "SELECT 1 FROM sevadar_certificate "
            "WHERE sevadar_id = :sevadar_id "
            "AND certificate_type_id = :certificate_type_id "
            "AND (id_number = :id_number OR (:id_number IS NULL AND id_number IS NULL)) "
            "AND (expiry_date = :expiry_date OR (:expiry_date IS NULL AND expiry_date IS NULL)) "
            "LIMIT 1"
        ),
        {
            "sevadar_id": sevadar_id,
            "certificate_type_id": certificate_type_id,
            "id_number": id_number,
            "expiry_date": expiry_date,
        },
    ).first()
    return row is not None


def _insert_certificate_rows(
    conn: Connection,
    rows: Iterable[Mapping[str, Any]],
    sevadar_by_legacy_id: Mapping[int, tuple[str, str]],
    certificate_type_ids: Mapping[tuple[int, str], str],
) -> tuple[int, int]:
    inserted = 0
    existing = 0
    for row in rows:
        legacy_sevadar_id = int(row["legacy_sevadar_id"])
        sevadar = sevadar_by_legacy_id.get(legacy_sevadar_id)
        if not sevadar:
            raise RuntimeError(
                "Cannot migrate certificates: target sevadar disappeared for legacy ID "
                f"{legacy_sevadar_id}"
            )
        sevadar_id, centre_id = sevadar
        certificate_type_id = certificate_type_ids.get((int(row["cert_type_legacy_id"]), centre_id))
        if not certificate_type_id:
            raise RuntimeError(
                "Cannot migrate certificates: target certificate type missing for "
                f"legacy type {row['cert_type_legacy_id']} and centre {centre_id}"
            )

        id_number = row["cert_id_str"]
        if id_number is not None:
            id_number = str(id_number).strip() or None
        expiry_date = parse_legacy_expiry(row["expiry_date"], row["legacy_certificate_id"])

        if _certificate_exists(
            conn,
            sevadar_id=sevadar_id,
            certificate_type_id=certificate_type_id,
            id_number=id_number,
            expiry_date=expiry_date,
        ):
            existing += 1
            continue

        conn.execute(
            text(
                "INSERT INTO sevadar_certificate "
                "(id, sevadar_id, certificate_type_id, id_number, expiry_date, file_id, "
                "created_at, updated_at) "
                "VALUES (:id, :sid, :ctid, :id_num, :exp_dt, NULL, "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {
                "id": new_uuid(),
                "sid": sevadar_id,
                "ctid": certificate_type_id,
                "id_num": id_number,
                "exp_dt": expiry_date,
            },
        )
        inserted += 1
    return inserted, existing


def main(*, legacy_path: str = "/app/legacy_db.sqlite3", db_url: str | None = None) -> None:
    lite = sqlite3.connect(legacy_path)
    lite.row_factory = sqlite3.Row
    engine = create_configured_engine(db_url or os.environ["DB_URL"])
    try:
        legacy_certs = lite.execute(
            "SELECT id, name, requires_id, requires_exp_dt, add_to_seva_report "
            "FROM sevamgmt_certificate ORDER BY id"
        ).fetchall()
        certificate_codes = build_certificate_codes(legacy_certs)
        validate_legacy_certificate_catalog(legacy_certs)
        cert_rows = lite.execute(
            """
            SELECT sc.sevadar_id AS legacy_sevadar_id,
                   sc.id AS legacy_certificate_id,
                   sc.cert_name_id AS cert_type_legacy_id,
                   sc.cert_id AS cert_id_str,
                   sc.expiry_date AS expiry_date
            FROM sevamgmt_sevadar_certificate sc
            """
        ).fetchall()
        require_complete_certificate_type_mapping(cert_rows, legacy_certs)

        with engine.connect() as conn:
            sevadar_by_legacy_id = build_sevadar_map(
                conn.execute(
                    text(
                        "SELECT sv.id AS sid, sv.legacy_sevadar_id, m.centre_id "
                        "FROM sevadar sv JOIN sangat m ON m.id = sv.sangat_id "
                        "WHERE sv.legacy_sevadar_id IS NOT NULL"
                    )
                ).mappings()
            )
        require_complete_sevadar_mapping(cert_rows, sevadar_by_legacy_id)

        cert_type_uuid_by_legacy_id: dict[tuple[int, str], str] = {}
        cert_types_inserted = 0
        cert_types_reused = 0

        with engine.begin() as conn:
            centre_ids = [row[0] for row in conn.execute(text("SELECT id FROM centre"))]
            existing_types = conn.execute(
                text("SELECT id, centre_id, name, code FROM certificate_type")
            ).mappings()
            types_by_code = {
                (row["centre_id"], row["code"]): row for row in existing_types if row["code"]
            }
            existing_types = conn.execute(
                text("SELECT id, centre_id, name, code FROM certificate_type")
            ).mappings()
            types_by_name = {(row["centre_id"], row["name"]): row for row in existing_types}

            for centre_id in centre_ids:
                for row in legacy_certs:
                    legacy_id = int(row["id"])
                    name = str(row["name"] or "").strip()
                    code = certificate_codes[legacy_id]
                    existing = types_by_code.get((centre_id, code))
                    if (
                        existing is not None
                        and str(existing["name"]).strip().casefold() != name.casefold()
                    ):
                        raise RuntimeError(
                            "Certificate code collision with unrelated target name: "
                            f"centre {centre_id}, code {code}"
                        )
                    if existing is None:
                        existing = types_by_name.get((centre_id, name))
                    if existing is not None:
                        existing_code = existing["code"]
                        if existing_code and existing_code != code:
                            code = existing_code
                        elif not existing_code:
                            conflicting = types_by_code.get((centre_id, code))
                            if conflicting and conflicting["id"] != existing["id"]:
                                raise RuntimeError(
                                    f"Certificate code collision for centre {centre_id}: {code}"
                                )
                            conn.execute(
                                text(
                                    "UPDATE certificate_type SET code = :code, "
                                    "updated_at = CURRENT_TIMESTAMP WHERE id = :id"
                                ),
                                {"code": code, "id": existing["id"]},
                            )
                        cert_type_uuid_by_legacy_id[(legacy_id, centre_id)] = existing["id"]
                        types_by_code[(centre_id, code)] = {
                            **existing,
                            "code": code,
                        }
                        types_by_name[(centre_id, name)] = {
                            **existing,
                            "code": code,
                        }
                        cert_types_reused += 1
                        continue

                    new_id = new_uuid()
                    conn.execute(
                        text(
                            "INSERT INTO certificate_type "
                            "(id, centre_id, name, code, requires_id_number, requires_expiry, "
                            "show_on_report, created_at, updated_at) "
                            "VALUES (:id, :centre_id, :name, :code, :req_id, :req_exp, "
                            ":report, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                        ),
                        {
                            "id": new_id,
                            "centre_id": centre_id,
                            "name": name,
                            "code": code,
                            "req_id": bool(row["requires_id"]),
                            "req_exp": bool(row["requires_exp_dt"]),
                            "report": bool(row["add_to_seva_report"]),
                        },
                    )
                    cert_type_uuid_by_legacy_id[(legacy_id, centre_id)] = new_id
                    types_by_code[(centre_id, code)] = {
                        "id": new_id,
                        "centre_id": centre_id,
                        "name": name,
                        "code": code,
                    }
                    types_by_name[(centre_id, name)] = types_by_code[(centre_id, code)]
                    cert_types_inserted += 1

            certs_inserted, certs_existing = _insert_certificate_rows(
                conn,
                cert_rows,
                sevadar_by_legacy_id,
                cert_type_uuid_by_legacy_id,
            )

        print(f"legacy sevadar_cert rows: {len(cert_rows)}")
        print(f"sevadar_certs inserted:   {certs_inserted}")
        print(f"sevadar_certs existing:   {certs_existing}")
    finally:
        lite.close()
        engine.dispose()


if __name__ == "__main__":
    main()
