"""Synthetic legacy Django/SQLite source used by migration contract tests."""

from __future__ import annotations

import hashlib
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator


LEGACY_SOURCE_TABLES = (
    "configmgmt_sotsuser", "configmgmt_sotsgroup", "configmgmt_sotsuser_groups",
    "configmgmt_sotsuser_user_permissions", "auth_group", "auth_group_permissions",
    "auth_permission", "django_content_type", "configmgmt_centre", "configmgmt_address",
    "configmgmt_codes", "sangat_person", "sangat_family", "sangat_family_member",
    "sevamgmt_sevadar", "sevamgmt_sevadar_languages", "sevamgmt_certificate",
    "sevamgmt_sevadar_certificate", "sevamgmt_sevadardoc", "sevamgmt_sevadar_document",
    "sevamgmt_event", "sevamgmt_seva_area_detail", "sevamgmt_seva", "sevamgmt_waitlist",
    "sevamgmt_sevadar_idcard", "attandancemgmt_attendance", "attandancemgmt_sangat_attendance",
    "sevamgmt_sevadar_availability", "sevamgmt_skill", "sevamgmt_sevadar_skills",
    "configmgmt_dataimport", "django_admin_log", "django_migrations", "django_session",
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
        payload = "".join(f"{item.relative_path}\0{item.sha256}\0{item.size}\n" for item in self.media_manifest)
        return hashlib.sha256(payload.encode()).hexdigest()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """Open and always close the fixture read-only."""
        connection = sqlite3.connect(f"file:{self.database_path}?mode=ro", uri=True)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
        try:
            yield connection
        finally:
            connection.close()


def _create_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        PRAGMA foreign_keys = ON;
        CREATE TABLE django_content_type (id INTEGER PRIMARY KEY, app_label TEXT NOT NULL, model TEXT NOT NULL);
        CREATE TABLE auth_permission (id INTEGER PRIMARY KEY, name TEXT NOT NULL, content_type_id INTEGER NOT NULL REFERENCES django_content_type(id), codename TEXT NOT NULL);
        CREATE TABLE auth_group (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
        CREATE TABLE auth_group_permissions (id INTEGER PRIMARY KEY, group_id INTEGER NOT NULL REFERENCES auth_group(id), permission_id INTEGER NOT NULL REFERENCES auth_permission(id));
        CREATE TABLE configmgmt_sotsgroup (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
        CREATE TABLE configmgmt_sotsuser (id INTEGER PRIMARY KEY, username TEXT NOT NULL, password TEXT, last_login TEXT, is_superuser INTEGER, first_name TEXT, last_name TEXT, email TEXT, is_staff INTEGER, is_active INTEGER NOT NULL, date_joined TEXT);
        CREATE TABLE configmgmt_sotsuser_groups (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES configmgmt_sotsuser(id), group_id INTEGER NOT NULL REFERENCES configmgmt_sotsgroup(id));
        CREATE TABLE configmgmt_sotsuser_user_permissions (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES configmgmt_sotsuser(id), permission_id INTEGER NOT NULL REFERENCES auth_permission(id));
        CREATE TABLE configmgmt_address (address_id INTEGER PRIMARY KEY, street_address TEXT, suburb TEXT, state_id TEXT, pin TEXT);
        CREATE TABLE configmgmt_centre (centre_id INTEGER PRIMARY KEY, centre_name TEXT NOT NULL, notes TEXT, centre_address_id INTEGER REFERENCES configmgmt_address(address_id));
        CREATE TABLE configmgmt_codes (id INTEGER PRIMARY KEY, field_name TEXT NOT NULL, field_value TEXT NOT NULL, short_description TEXT);
        CREATE TABLE sangat_person (id INTEGER PRIMARY KEY, first_name TEXT NOT NULL, middle_name TEXT, last_name TEXT NOT NULL, nick_name TEXT, gender_id TEXT, title_id TEXT, centre_id INTEGER REFERENCES configmgmt_centre(centre_id), mobile TEXT, home_phone TEXT, status_id TEXT, comments TEXT, contact_preference TEXT, address_id INTEGER REFERENCES configmgmt_address(address_id), UNIQUE(first_name, last_name, mobile));
        CREATE TABLE sangat_family (family_id INTEGER PRIMARY KEY, address_id INTEGER REFERENCES configmgmt_address(address_id), comments TEXT);
        CREATE TABLE sangat_family_member (id INTEGER PRIMARY KEY, family_id INTEGER NOT NULL REFERENCES sangat_family(family_id), sangat_member_id INTEGER NOT NULL REFERENCES sangat_person(id));
        CREATE TABLE sevamgmt_certificate (id INTEGER PRIMARY KEY, name TEXT NOT NULL, requires_id INTEGER NOT NULL, requires_exp_dt INTEGER NOT NULL, add_to_seva_report INTEGER NOT NULL);
        CREATE TABLE sevamgmt_sevadar (id INTEGER PRIMARY KEY, person_id INTEGER NOT NULL REFERENCES sangat_person(id), status_id TEXT, birth_year INTEGER, initiated INTEGER, current_occupation TEXT, previous_occupation TEXT, relevant_experience INTEGER, induction_completed INTEGER, qr_code TEXT, general_comments TEXT, email TEXT, image TEXT, emergency_contact_name TEXT, emergency_contact_phone TEXT, contact_relationship_id TEXT, parent_1_name TEXT, parent_1_number TEXT, parent_2_name TEXT, parent_2_number TEXT, other_languages TEXT, retired_at TEXT);
        CREATE TABLE sevamgmt_sevadar_languages (id INTEGER PRIMARY KEY, sevadar_id INTEGER NOT NULL REFERENCES sevamgmt_sevadar(id), codes_id TEXT NOT NULL);
        CREATE TABLE sevamgmt_sevadar_certificate (id INTEGER PRIMARY KEY, sevadar_id INTEGER NOT NULL REFERENCES sevamgmt_sevadar(id), cert_name_id INTEGER NOT NULL REFERENCES sevamgmt_certificate(id), cert_id TEXT, expiry_date TEXT);
        CREATE TABLE sevamgmt_sevadardoc (id INTEGER PRIMARY KEY, name TEXT NOT NULL, status_id TEXT);
        CREATE TABLE sevamgmt_sevadar_document (id INTEGER PRIMARY KEY, sevadar_id INTEGER NOT NULL REFERENCES sevamgmt_sevadar(id), sevadardoc_name_id INTEGER NOT NULL REFERENCES sevamgmt_sevadardoc(id), document_path TEXT NOT NULL, status_id TEXT, created_at TEXT, updated_at TEXT);
        CREATE TABLE sevamgmt_event (id INTEGER PRIMARY KEY, name TEXT NOT NULL, type_id TEXT NOT NULL, centre_id INTEGER NOT NULL REFERENCES configmgmt_centre(centre_id), start_date TEXT, end_date TEXT);
        CREATE TABLE sevamgmt_seva_area_detail (id INTEGER PRIMARY KEY, event_type_id TEXT NOT NULL, category_id TEXT NOT NULL, seva_area_id TEXT NOT NULL, seva_sub_area TEXT, status_id TEXT);
        CREATE TABLE sevamgmt_seva (id INTEGER PRIMARY KEY, sevadar_id INTEGER NOT NULL REFERENCES sevamgmt_sevadar(id), event_id INTEGER REFERENCES sevamgmt_event(id), assigned_team_id INTEGER, role_id TEXT, status_id TEXT, start_date TEXT, end_date TEXT, comments TEXT, seva_area_detail_id INTEGER REFERENCES sevamgmt_seva_area_detail(id));
        CREATE TABLE sevamgmt_waitlist (id INTEGER PRIMARY KEY, sevadar_id INTEGER NOT NULL REFERENCES sevamgmt_sevadar(id), can_reach_on_time INTEGER, transport_id TEXT, family_dependent INTEGER, family_arrangement TEXT, caller_comments TEXT, caller_attempts INTEGER, original_waitlist_on TEXT, revised_waitlist_on TEXT, available INTEGER, status_id TEXT);
        CREATE TABLE sevamgmt_sevadar_idcard (id INTEGER PRIMARY KEY, sevadar_id INTEGER NOT NULL REFERENCES sevamgmt_sevadar(id), card_number TEXT, status_id TEXT, issued_date TEXT, returned_date TEXT, issued_at TEXT, returned_at TEXT);
        CREATE TABLE attandancemgmt_attendance (id INTEGER PRIMARY KEY, scheduled_time TEXT, start_time TEXT, end_time TEXT, seva_id INTEGER REFERENCES sevamgmt_seva(id), timezone TEXT, fold INTEGER);
        CREATE TABLE attandancemgmt_sangat_attendance (id INTEGER PRIMARY KEY, event_id INTEGER NOT NULL REFERENCES sevamgmt_event(id), event_date TEXT NOT NULL, cars INTEGER, adults_main_hall INTEGER, adults_family_area INTEGER, children_family_area INTEGER, children_lwr_story_time INTEGER, children_life_talk INTEGER, sangat_in_buses INTEGER, comments TEXT);
        CREATE TABLE sevamgmt_sevadar_availability (id INTEGER PRIMARY KEY, sevadar_id INTEGER NOT NULL REFERENCES sevamgmt_sevadar(id), day INTEGER NOT NULL, weekday INTEGER, start_time TEXT, end_time TEXT, status_id TEXT, is_active INTEGER, retired_at TEXT);
        CREATE TABLE sevamgmt_skill (id INTEGER PRIMARY KEY, name TEXT NOT NULL, status_id TEXT);
        CREATE TABLE sevamgmt_sevadar_skills (id INTEGER PRIMARY KEY, sevadar_id INTEGER NOT NULL REFERENCES sevamgmt_sevadar(id), skill_id INTEGER NOT NULL REFERENCES sevamgmt_skill(id));
        CREATE TABLE configmgmt_dataimport (id INTEGER PRIMARY KEY, model_name TEXT NOT NULL, source_file TEXT, status_id TEXT, created_at TEXT);
        CREATE TABLE django_admin_log (id INTEGER PRIMARY KEY, action_time TEXT NOT NULL, user_id INTEGER REFERENCES configmgmt_sotsuser(id), content_type_id INTEGER REFERENCES django_content_type(id), object_id TEXT, object_repr TEXT, action_flag INTEGER NOT NULL, change_message TEXT);
        CREATE TABLE django_migrations (id INTEGER PRIMARY KEY, app TEXT NOT NULL, name TEXT NOT NULL, applied TEXT NOT NULL);
        CREATE TABLE django_session (session_key TEXT PRIMARY KEY, session_data TEXT NOT NULL, expire_date TEXT NOT NULL);
        """
    )


def _insert_rows(connection: sqlite3.Connection) -> None:
    connection.execute("INSERT INTO django_content_type VALUES (?, ?, ?)", (1, "sots", "user"))
    connection.execute("INSERT INTO auth_permission VALUES (?, ?, ?, ?)", (1, "Can view user", 1, "view_user"))
    connection.execute("INSERT INTO auth_group VALUES (?, ?)", (1, "Synthetic group"))
    connection.execute("INSERT INTO auth_group_permissions VALUES (?, ?, ?)", (1, 1, 1))
    connection.execute("INSERT INTO configmgmt_sotsgroup VALUES (?, ?)", (1, "Synthetic operators"))
    connection.execute("INSERT INTO configmgmt_sotsuser VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (1, "synthetic_operator", "!disabled", None, None, "Synthetic", "Operator", "synthetic@example.invalid", 1, 1, "2024-01-01"))
    connection.execute("INSERT INTO configmgmt_sotsuser_groups VALUES (?, ?, ?)", (1, 1, 1))
    connection.execute("INSERT INTO configmgmt_sotsuser_user_permissions VALUES (?, ?, ?)", (1, 1, 1))
    connection.execute("INSERT INTO configmgmt_address VALUES (?, ?, ?, ?, ?)", (1, "10 Synthetic Road", "Fictionville", "VIC", "3000"))
    connection.executemany("INSERT INTO configmgmt_centre VALUES (?, ?, ?, ?)", [(10, "Example Centre", "Synthetic source row", 1), (11, "Example Centre", "Duplicate-looking centre name", 1)])
    connection.executemany("INSERT INTO configmgmt_codes VALUES (?, ?, ?, ?)", [(1, "Event Type", "REGS", "Regular Seva"), (2, "Event Type", "UNKNOWN_EVENT", "Unknown event code"), (3, "Gender", "UNKNOWN_CODE", "Unknown gender code"), (4, "Status", "RETIRED", "Retired")])
    connection.executemany("INSERT INTO sangat_person VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", [(100, "Alex", None, "Example", "Lex", "F", "MS", 10, "0400000001", None, "ACTV", "Synthetic repeated-phone case A", "SMS", 1), (101, "Alex", None, "Example-Senior", None, "F", "MS", 10, "0400000001", None, "ACTV", "Synthetic repeated-phone case B", "EMAIL", 1), (102, "Casey", "Unknown", "Example", None, "UNKNOWN_CODE", None, 11, None, "0300000002", "RETIRED", "Synthetic retired row", None, None)])
    connection.execute("INSERT INTO sangat_family VALUES (?, ?, ?)", (200, 1, "Synthetic family relationship"))
    connection.executemany("INSERT INTO sangat_family_member VALUES (?, ?, ?)", [(201, 200, 100), (202, 200, 101)])
    connection.execute("INSERT INTO sevamgmt_certificate VALUES (?, ?, ?, ?, ?)", (300, "Synthetic induction", 0, 1, 1))
    connection.executemany("INSERT INTO sevamgmt_event VALUES (?, ?, ?, ?, ?, ?)", [(400, "Synthetic regular seva", "REGS", 10, "2024-04-06", "2024-04-07"), (401, "Synthetic unknown event", "UNKNOWN_EVENT", 11, "2024-04-07", "2024-04-07")])
    connection.execute("INSERT INTO sevamgmt_sevadar VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (600, 100, "ACTV", 1980, 1, "Synthetic occupation", "Synthetic previous occupation", 2, 1, "synthetic-card-600", "Synthetic comments", "alex@example.invalid", "photos/600.bin", None, None, None, None, None, None, None, "Hindi, UnknownLanguage", None))
    connection.execute("INSERT INTO sevamgmt_sevadar VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (601, 101, "ACTV", 1981, 0, None, None, None, 0, "synthetic-card-601", "Synthetic comments", "alex2@example.invalid", "photos/missing.bin", "Synthetic Contact", "0400000001", "UNKNOWN_RELATIONSHIP", None, None, None, None, None, None))
    connection.execute("INSERT INTO sevamgmt_sevadar VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (602, 102, "RETIRED", None, 0, None, None, None, 0, None, "Synthetic retired row", None, None, None, None, None, None, None, None, None, None, "2024-04-07T03:00:00"))
    connection.executemany("INSERT INTO sevamgmt_sevadar_languages VALUES (?, ?, ?)", [(1100, 600, "HIN"), (1101, 600, "UNKNOWN_LANGUAGE")])
    connection.execute("INSERT INTO sevamgmt_sevadar_certificate VALUES (?, ?, ?, ?, ?)", (800, 600, 300, "SYN-300", "2025-01-01"))
    connection.execute("INSERT INTO sevamgmt_sevadardoc VALUES (?, ?, ?)", (900, "Synthetic proof", "ACTV"))
    connection.execute("INSERT INTO sevamgmt_sevadar_document VALUES (?, ?, ?, ?, ?, ?, ?)", (901, 600, 900, "docs/901.pdf", "ACTV", "2024-01-01", "2024-01-01"))
    connection.execute("INSERT INTO sevamgmt_seva_area_detail VALUES (?, ?, ?, ?, ?, ?)", (500, "REGS", "SYN", "KITCHEN", "Synthetic kitchen", "ACTV"))
    connection.executemany("INSERT INTO sevamgmt_seva VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", [(1200, 600, 400, 10, "SEVADAR", "ACTV", "2024-04-06", "2024-04-07", "Synthetic assignment", 500), (1201, 601, 401, 11, "SEVADAR", "ACTV", "2024-04-07", "2024-04-07", "Synthetic assignment", 500)])
    connection.execute("INSERT INTO sevamgmt_waitlist VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (1250, 601, 1, "CAR", 0, "Synthetic arrangement", "Synthetic call", 1, "2024-01-01", None, 1, "WAITING"))
    connection.executemany("INSERT INTO sevamgmt_sevadar_idcard VALUES (?, ?, ?, ?, ?, ?, ?, ?)", [(1000, 600, "CARD-600-OLD", "RETURNED", "2023-01-01", "2023-12-31", None, None), (1001, 600, "CARD-600-CURRENT", "ACTIVE", "2024-01-01", None, None, None)])
    connection.execute("INSERT INTO attandancemgmt_attendance VALUES (?, ?, ?, ?, ?, ?, ?)", (1300, "2024-04-07T02:30:00", "2024-04-07T02:30:00", "2024-04-07T03:15:00", 1200, "Australia/Melbourne", 0))
    connection.execute("INSERT INTO attandancemgmt_sangat_attendance VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (1400, 400, "2024-04-07", 2, 12, 3, 1, 2, 1, 4, "Synthetic attendance"))
    connection.execute("INSERT INTO sevamgmt_sevadar_availability VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (700, 602, 0, 0, "09:00", "17:00", "RETIRED", 0, "2024-04-07T03:00:00"))
    connection.execute("INSERT INTO sevamgmt_skill VALUES (?, ?, ?)", (1500, "Synthetic skill", "RETIRED"))
    connection.execute("INSERT INTO sevamgmt_sevadar_skills VALUES (?, ?, ?)", (1501, 600, 1500))
    connection.execute("INSERT INTO configmgmt_dataimport VALUES (?, ?, ?, ?, ?)", (1600, "sangat_person", "synthetic.csv", "COMPLETE", "2024-01-01"))
    connection.execute("INSERT INTO django_admin_log VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (1700, "2024-01-01T00:00:00", 1, 1, "100", "Synthetic person", 1, "Synthetic change"))
    connection.execute("INSERT INTO django_migrations VALUES (?, ?, ?, ?)", (1800, "sangat", "0001_initial", "2024-01-01T00:00:00"))
    connection.execute("INSERT INTO django_session VALUES (?, ?, ?)", ("synthetic-session", "encoded-synthetic-session", "2099-01-01T00:00:00"))


def build_legacy_database(tmp_path: Path) -> LegacyDatabaseFixture:
    """Build a disposable source database and generated synthetic media."""
    tmp_path.mkdir(parents=True, exist_ok=True)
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
    return LegacyDatabaseFixture(database_path, media_root, (MediaFixture("photos/600.bin", hashlib.sha256(photo_bytes).hexdigest(), len(photo_bytes)),))
