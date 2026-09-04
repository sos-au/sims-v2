"""Synthetic legacy database used by migration contract tests.

The fixture contains only fictional values.  Media is generated below the
pytest temporary directory and is never stored in the repository.
"""

from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import dataclass
from pathlib import Path


LEGACY_SOURCE_TABLES = (
    "configmgmt_address",
    "configmgmt_centre",
    "configmgmt_codes",
    "configmgmt_sotsuser",
    "sangat_family",
    "sangat_family_member",
    "sangat_person",
    "sevamgmt_certificate",
    "sevamgmt_event",
    "sevamgmt_seva",
    "sevamgmt_seva_area_detail",
    "sevamgmt_sevadar",
    "sevamgmt_sevadar_availability",
    "sevamgmt_sevadar_certificate",
    "sevamgmt_sevadar_document",
    "sevamgmt_sevadar_idcard",
    "sevamgmt_sevadar_languages",
    "attandancemgmt_attendance",
    "attandancemgmt_sangat_attendance",
)


@dataclass(frozen=True, slots=True)
class MediaFixture:
    relative_path: str
    sha256: str
    size: int


@dataclass(frozen=True, slots=True)
class LegacyDatabaseFixture:
    database_path: Path
    media_root: Path
    media_manifest: tuple[MediaFixture, ...]

    @property
    def db_path(self) -> Path:
        return self.database_path

    @property
    def source_tables(self) -> tuple[str, ...]:
        return LEGACY_SOURCE_TABLES

    @property
    def media_manifest_digest(self) -> str:
        payload = "".join(
            f"{item.relative_path}\0{item.sha256}\0{item.size}\n"
            for item in self.media_manifest
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def connect(self) -> sqlite3.Connection:
        """Open the fixture read-only, as a migration source must be."""
        connection = sqlite3.connect(f"file:{self.database_path}?mode=ro", uri=True)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
        return connection


def _create_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        PRAGMA foreign_keys = ON;
        CREATE TABLE configmgmt_address (
            address_id INTEGER PRIMARY KEY,
            street_address TEXT,
            suburb TEXT,
            state_id TEXT,
            pin TEXT
        );
        CREATE TABLE configmgmt_centre (
            centre_id INTEGER PRIMARY KEY,
            centre_name TEXT NOT NULL,
            notes TEXT,
            centre_address_id INTEGER
        );
        CREATE TABLE configmgmt_codes (
            id INTEGER PRIMARY KEY,
            field_name TEXT NOT NULL,
            field_value TEXT NOT NULL,
            short_description TEXT
        );
        CREATE TABLE configmgmt_sotsuser (
            id INTEGER PRIMARY KEY,
            username TEXT NOT NULL,
            is_active INTEGER NOT NULL
        );
        CREATE TABLE sangat_person (
            id INTEGER PRIMARY KEY,
            first_name TEXT NOT NULL,
            middle_name TEXT,
            last_name TEXT NOT NULL,
            nick_name TEXT,
            gender_id TEXT,
            title_id TEXT,
            centre_id INTEGER,
            mobile TEXT,
            home_phone TEXT,
            status_id TEXT,
            comments TEXT,
            contact_preference TEXT,
            address_id INTEGER
        );
        CREATE TABLE sangat_family (
            family_id INTEGER PRIMARY KEY,
            address_id INTEGER,
            comments TEXT
        );
        CREATE TABLE sangat_family_member (
            id INTEGER PRIMARY KEY,
            family_id INTEGER NOT NULL,
            sangat_member_id INTEGER NOT NULL
        );
        CREATE TABLE sevamgmt_certificate (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            requires_id INTEGER NOT NULL,
            requires_exp_dt INTEGER NOT NULL,
            add_to_seva_report INTEGER NOT NULL
        );
        CREATE TABLE sevamgmt_event (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            type_id TEXT NOT NULL,
            centre_id INTEGER NOT NULL,
            start_date TEXT,
            end_date TEXT
        );
        CREATE TABLE sevamgmt_seva_area_detail (
            id INTEGER PRIMARY KEY,
            event_type_id TEXT NOT NULL,
            category_id TEXT NOT NULL,
            seva_area_id TEXT NOT NULL,
            seva_sub_area TEXT,
            status_id TEXT
        );
        CREATE TABLE sevamgmt_sevadar (
            id INTEGER PRIMARY KEY,
            person_id INTEGER NOT NULL,
            simsv1_sevadar_id INTEGER,
            qr_code TEXT,
            previous_qr_code TEXT,
            photo_file_id TEXT,
            emergency_contact_name TEXT,
            emergency_contact_phone TEXT,
            contact_relationship_id TEXT,
            parent_1_name TEXT,
            parent_1_number TEXT,
            parent_2_name TEXT,
            parent_2_number TEXT,
            other_languages TEXT,
            status_id TEXT,
            retired_at TEXT
        );
        CREATE TABLE sevamgmt_sevadar_availability (
            id INTEGER PRIMARY KEY,
            sevadar_id INTEGER NOT NULL,
            weekday INTEGER NOT NULL,
            start_time TEXT,
            end_time TEXT,
            is_active INTEGER NOT NULL,
            retired_at TEXT
        );
        CREATE TABLE sevamgmt_sevadar_certificate (
            id INTEGER PRIMARY KEY,
            sevadar_id INTEGER NOT NULL,
            certificate_id INTEGER NOT NULL,
            id_number TEXT,
            expiry_date TEXT
        );
        CREATE TABLE sevamgmt_sevadar_document (
            id INTEGER PRIMARY KEY,
            sevadar_id INTEGER NOT NULL,
            document_type_id TEXT,
            file_id TEXT,
            is_deleted INTEGER NOT NULL
        );
        CREATE TABLE sevamgmt_sevadar_idcard (
            id INTEGER PRIMARY KEY,
            sevadar_id INTEGER NOT NULL,
            card_number TEXT,
            status_id TEXT,
            issued_at TEXT,
            returned_at TEXT
        );
        CREATE TABLE sevamgmt_sevadar_languages (
            id INTEGER PRIMARY KEY,
            sevadar_id INTEGER NOT NULL,
            codes_id TEXT NOT NULL
        );
        CREATE TABLE sevamgmt_seva (
            id INTEGER PRIMARY KEY,
            sevadar_id INTEGER NOT NULL,
            assigned_team_id INTEGER,
            event_id INTEGER,
            seva_area_detail_id INTEGER,
            status_id TEXT
        );
        CREATE TABLE attandancemgmt_attendance (
            id INTEGER PRIMARY KEY,
            scheduled_time TEXT,
            start_time TEXT,
            end_time TEXT,
            seva_id INTEGER
        );
        CREATE TABLE attandancemgmt_sangat_attendance (
            id INTEGER PRIMARY KEY,
            event_id INTEGER NOT NULL,
            attendance_date TEXT NOT NULL,
            cars INTEGER,
            adults_main_hall INTEGER,
            comments TEXT
        );
        """
    )


def _insert_rows(connection: sqlite3.Connection) -> None:
    connection.executemany(
        "INSERT INTO configmgmt_address VALUES (?, ?, ?, ?, ?)",
        [(1, "10 Synthetic Road", "Fictionville", "VIC", "3000")],
    )
    connection.executemany(
        "INSERT INTO configmgmt_centre VALUES (?, ?, ?, ?)",
        [
            (10, "Example Centre", "Synthetic source row", 1),
            (11, "Example Centre", "Duplicate-looking centre name", 1),
        ],
    )
    connection.executemany(
        "INSERT INTO configmgmt_codes VALUES (?, ?, ?, ?)",
        [
            (1, "Event Type", "REGS", "Regular Seva"),
            (2, "Event Type", "UNKNOWN_EVENT", "Unknown event code"),
            (3, "Gender", "UNKNOWN_CODE", "Unknown gender code"),
            (4, "Status", "RETIRED", "Retired"),
        ],
    )
    connection.execute(
        "INSERT INTO configmgmt_sotsuser VALUES (?, ?, ?)",
        (1, "synthetic_operator", 1),
    )
    connection.executemany(
        "INSERT INTO sangat_person VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                100,
                "Alex",
                None,
                "Example",
                "Lex",
                "F",
                "MS",
                10,
                "0400000001",
                None,
                "ACTV",
                "Synthetic duplicate-name case",
                "SMS",
                1,
            ),
            (
                101,
                "Alex",
                None,
                "Example",
                None,
                "F",
                "MS",
                10,
                "0400000001",
                None,
                "ACTV",
                "Synthetic repeated-phone case",
                "EMAIL",
                1,
            ),
            (
                102,
                "Casey",
                "Unknown",
                "Example",
                None,
                "UNKNOWN_CODE",
                None,
                11,
                None,
                "0300000002",
                "RETIRED",
                "Synthetic retired row",
                None,
                None,
            ),
        ],
    )
    connection.executemany(
        "INSERT INTO sangat_family VALUES (?, ?, ?)",
        [(200, 1, "Synthetic family relationship")],
    )
    connection.executemany(
        "INSERT INTO sangat_family_member VALUES (?, ?, ?)",
        [(201, 200, 100), (202, 200, 101)],
    )
    connection.executemany(
        "INSERT INTO sevamgmt_certificate VALUES (?, ?, ?, ?, ?)",
        [(300, "Synthetic induction", 0, 1, 1)],
    )
    connection.executemany(
        "INSERT INTO sevamgmt_event VALUES (?, ?, ?, ?, ?, ?)",
        [
            (400, "Synthetic regular seva", "REGS", 10, "2024-04-06", "2024-04-07"),
            (401, "Synthetic unknown event", "UNKNOWN_EVENT", 11, "2024-04-07", "2024-04-07"),
        ],
    )
    connection.executemany(
        "INSERT INTO sevamgmt_seva_area_detail VALUES (?, ?, ?, ?, ?, ?)",
        [(500, "REGS", "SYN", "KITCHEN", "Synthetic kitchen", "ACTV")],
    )
    connection.executemany(
        "INSERT INTO sevamgmt_sevadar VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                600,
                100,
                600,
                "synthetic-card-600",
                None,
                "photos/600.bin",
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                "Hindi, UnknownLanguage",
                "ACTV",
                None,
            ),
            (
                601,
                101,
                601,
                "synthetic-card-601",
                "synthetic-card-600-old",
                None,
                "Synthetic Contact",
                "0400000001",
                "UNKNOWN_RELATIONSHIP",
                None,
                None,
                None,
                None,
                None,
                "ACTV",
                None,
            ),
            (
                602,
                102,
                602,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                "RETIRED",
                "2024-04-07T03:00:00",
            ),
        ],
    )
    connection.executemany(
        "INSERT INTO sevamgmt_sevadar_availability VALUES (?, ?, ?, ?, ?, ?, ?)",
        [(700, 602, 0, "09:00", "17:00", 0, "2024-04-07T03:00:00")],
    )
    connection.executemany(
        "INSERT INTO sevamgmt_sevadar_certificate VALUES (?, ?, ?, ?, ?)",
        [(800, 600, 300, "SYN-300", "2025-01-01")],
    )
    connection.executemany(
        "INSERT INTO sevamgmt_sevadar_document VALUES (?, ?, ?, ?, ?)",
        [(900, 600, "PROOF", None, 0)],
    )
    connection.executemany(
        "INSERT INTO sevamgmt_sevadar_idcard VALUES (?, ?, ?, ?, ?, ?)",
        [
            (1000, 600, "CARD-600-OLD", "RETURNED", "2023-01-01", "2023-12-31"),
            (1001, 600, "CARD-600-CURRENT", "ACTIVE", "2024-01-01", None),
        ],
    )
    connection.executemany(
        "INSERT INTO sevamgmt_sevadar_languages VALUES (?, ?, ?)",
        [(1100, 600, "HIN"), (1101, 600, "UNKNOWN_LANGUAGE")],
    )
    connection.executemany(
        "INSERT INTO sevamgmt_seva VALUES (?, ?, ?, ?, ?, ?)",
        [(1200, 600, 10, 400, 500, "ACTV"), (1201, 601, 11, 401, 500, "ACTV")],
    )
    connection.executemany(
        "INSERT INTO attandancemgmt_attendance VALUES (?, ?, ?, ?, ?)",
        [
            (
                1300,
                "2024-04-07T02:30:00",
                "2024-04-07T02:30:00",
                "2024-04-07T03:15:00",
                1200,
            )
        ],
    )
    connection.executemany(
        "INSERT INTO attandancemgmt_sangat_attendance VALUES (?, ?, ?, ?, ?, ?)",
        [(1400, 400, "2024-04-07", 2, 12, "Synthetic attendance")],
    )


def build_legacy_database(tmp_path: Path) -> LegacyDatabaseFixture:
    """Build a disposable, relationship-rich legacy source database."""
    database_path = tmp_path / "legacy_fixture.sqlite3"
    media_root = tmp_path / "legacy_media"
    media_root.mkdir()
    photo_path = media_root / "photos" / "600.bin"
    photo_path.parent.mkdir()
    photo_bytes = b"synthetic-fixture-media-v1"
    photo_path.write_bytes(photo_bytes)

    connection = sqlite3.connect(database_path)
    try:
        _create_schema(connection)
        _insert_rows(connection)
        connection.commit()
    finally:
        connection.close()

    manifest_item = MediaFixture(
        relative_path="photos/600.bin",
        sha256=hashlib.sha256(photo_bytes).hexdigest(),
        size=len(photo_bytes),
    )
    return LegacyDatabaseFixture(
        database_path=database_path,
        media_root=media_root,
        media_manifest=(manifest_item,),
    )
