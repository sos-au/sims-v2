"""Synthetic legacy Django/SQLite source used by migration contract tests."""

# ruff: noqa: E501
# Long SQL literals preserve the legacy schema and row shapes used by tests.
from __future__ import annotations

import hashlib
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from app.legacy_migration.types import canonical_media_manifest_digest

LEGACY_SOURCE_TABLES = (
    "configmgmt_sotsuser",
    "configmgmt_sotsgroup",
    "configmgmt_sotsuser_groups",
    "configmgmt_sotsuser_user_permissions",
    "auth_group",
    "auth_group_permissions",
    "auth_permission",
    "django_content_type",
    "configmgmt_centre",
    "configmgmt_address",
    "configmgmt_codes",
    "sangat_person",
    "sangat_family",
    "sangat_family_member",
    "sevamgmt_sevadar",
    "sevamgmt_sevadar_languages",
    "sevamgmt_certificate",
    "sevamgmt_sevadar_certificate",
    "sevamgmt_sevadardoc",
    "sevamgmt_sevadar_document",
    "sevamgmt_event",
    "sevamgmt_seva_area_detail",
    "sevamgmt_seva",
    "sevamgmt_waitlist",
    "sevamgmt_sevadar_idcard",
    "attandancemgmt_attendance",
    "attandancemgmt_sangat_attendance",
    "sevamgmt_sevadar_availability",
    "sevamgmt_skill",
    "sevamgmt_sevadar_skills",
    "configmgmt_dataimport",
    "django_admin_log",
    "django_migrations",
    "django_session",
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
        return canonical_media_manifest_digest(
            tuple((item.relative_path, item.sha256, item.size) for item in self.media_manifest)
        )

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


LEGACY_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS "django_migrations" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "app" varchar(255) NOT NULL, "name" varchar(255) NOT NULL, "applied" datetime NOT NULL);
CREATE TABLE IF NOT EXISTS "django_content_type" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "app_label" varchar(100) NOT NULL, "model" varchar(100) NOT NULL);
CREATE UNIQUE INDEX "django_content_type_app_label_model_76bd3d3b_uniq" ON "django_content_type" ("app_label", "model");
CREATE TABLE IF NOT EXISTS "auth_group_permissions" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "group_id" integer NOT NULL REFERENCES "auth_group" ("id") DEFERRABLE INITIALLY DEFERRED, "permission_id" integer NOT NULL REFERENCES "auth_permission" ("id") DEFERRABLE INITIALLY DEFERRED);
CREATE UNIQUE INDEX "auth_group_permissions_group_id_permission_id_0cd325b0_uniq" ON "auth_group_permissions" ("group_id", "permission_id");
CREATE INDEX "auth_group_permissions_group_id_b120cbf9" ON "auth_group_permissions" ("group_id");
CREATE INDEX "auth_group_permissions_permission_id_84c5c92e" ON "auth_group_permissions" ("permission_id");
CREATE TABLE IF NOT EXISTS "auth_permission" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "content_type_id" integer NOT NULL REFERENCES "django_content_type" ("id") DEFERRABLE INITIALLY DEFERRED, "codename" varchar(100) NOT NULL, "name" varchar(255) NOT NULL);
CREATE UNIQUE INDEX "auth_permission_content_type_id_codename_01ab375a_uniq" ON "auth_permission" ("content_type_id", "codename");
CREATE INDEX "auth_permission_content_type_id_2f476e4b" ON "auth_permission" ("content_type_id");
CREATE TABLE IF NOT EXISTS "auth_group" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "name" varchar(150) NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS "configmgmt_sotsgroup" ("group_ptr_id" integer NOT NULL PRIMARY KEY REFERENCES "auth_group" ("id") DEFERRABLE INITIALLY DEFERRED);
CREATE TABLE IF NOT EXISTS "configmgmt_centre" ("created_by" varchar(50) NOT NULL, "created_dttm" datetime NOT NULL, "updated_by" varchar(50) NOT NULL, "updated_dttm" datetime NOT NULL, "centre_id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "centre_name" varchar(50) NOT NULL, "notes" text NULL, "centre_address_id" integer NOT NULL REFERENCES "configmgmt_address" ("address_id") DEFERRABLE INITIALLY DEFERRED, "type_id" varchar(7) NULL REFERENCES "configmgmt_codes" ("field_value") DEFERRABLE INITIALLY DEFERRED);
CREATE UNIQUE INDEX "configmgmt_centre_centre_name_type_id_3239ad6f_uniq" ON "configmgmt_centre" ("centre_name", "type_id");
CREATE INDEX "configmgmt_centre_centre_address_id_2f8db331" ON "configmgmt_centre" ("centre_address_id");
CREATE INDEX "configmgmt_centre_type_id_88f9ebde" ON "configmgmt_centre" ("type_id");
CREATE TABLE IF NOT EXISTS "configmgmt_sotsuser_groups" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "sotsuser_id" integer NOT NULL REFERENCES "configmgmt_sotsuser" ("id") DEFERRABLE INITIALLY DEFERRED, "group_id" integer NOT NULL REFERENCES "auth_group" ("id") DEFERRABLE INITIALLY DEFERRED);
CREATE TABLE IF NOT EXISTS "configmgmt_sotsuser_user_permissions" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "sotsuser_id" integer NOT NULL REFERENCES "configmgmt_sotsuser" ("id") DEFERRABLE INITIALLY DEFERRED, "permission_id" integer NOT NULL REFERENCES "auth_permission" ("id") DEFERRABLE INITIALLY DEFERRED);
CREATE UNIQUE INDEX "configmgmt_sotsuser_groups_sotsuser_id_group_id_f5d1df8c_uniq" ON "configmgmt_sotsuser_groups" ("sotsuser_id", "group_id");
CREATE INDEX "configmgmt_sotsuser_groups_sotsuser_id_42acce16" ON "configmgmt_sotsuser_groups" ("sotsuser_id");
CREATE INDEX "configmgmt_sotsuser_groups_group_id_6f2a234d" ON "configmgmt_sotsuser_groups" ("group_id");
CREATE UNIQUE INDEX "configmgmt_sotsuser_user_permissions_sotsuser_id_permission_id_4d1b8131_uniq" ON "configmgmt_sotsuser_user_permissions" ("sotsuser_id", "permission_id");
CREATE INDEX "configmgmt_sotsuser_user_permissions_sotsuser_id_79ace1e5" ON "configmgmt_sotsuser_user_permissions" ("sotsuser_id");
CREATE INDEX "configmgmt_sotsuser_user_permissions_permission_id_09370ba9" ON "configmgmt_sotsuser_user_permissions" ("permission_id");
CREATE TABLE IF NOT EXISTS "django_admin_log" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "action_time" datetime NOT NULL, "object_id" text NULL, "object_repr" varchar(200) NOT NULL, "change_message" text NOT NULL, "content_type_id" integer NULL REFERENCES "django_content_type" ("id") DEFERRABLE INITIALLY DEFERRED, "user_id" integer NOT NULL REFERENCES "configmgmt_sotsuser" ("id") DEFERRABLE INITIALLY DEFERRED, "action_flag" smallint unsigned NOT NULL CHECK ("action_flag" >= 0));
CREATE INDEX "django_admin_log_content_type_id_c4bce8eb" ON "django_admin_log" ("content_type_id");
CREATE INDEX "django_admin_log_user_id_c564eba6" ON "django_admin_log" ("user_id");
CREATE TABLE IF NOT EXISTS "sevamgmt_skill" ("created_by" varchar(50) NOT NULL, "created_dttm" datetime NOT NULL, "updated_by" varchar(50) NOT NULL, "updated_dttm" datetime NOT NULL, "id" varchar(10) NOT NULL PRIMARY KEY, "name" varchar(50) NOT NULL, "demand" varchar(10) NOT NULL, "status" bool NOT NULL, "type_id" varchar(7) NOT NULL REFERENCES "configmgmt_codes" ("field_value") DEFERRABLE INITIALLY DEFERRED);
CREATE INDEX "sevamgmt_skill_type_id_35a22df1" ON "sevamgmt_skill" ("type_id");
CREATE TABLE IF NOT EXISTS "sevamgmt_sevadar_languages" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "sevadar_id" integer NOT NULL REFERENCES "sevamgmt_sevadar" ("id") DEFERRABLE INITIALLY DEFERRED, "codes_id" varchar(7) NOT NULL REFERENCES "configmgmt_codes" ("field_value") DEFERRABLE INITIALLY DEFERRED);
CREATE UNIQUE INDEX "sevamgmt_sevadar_languages_sevadar_id_codes_id_aaf1f9ac_uniq" ON "sevamgmt_sevadar_languages" ("sevadar_id", "codes_id");
CREATE INDEX "sevamgmt_sevadar_languages_sevadar_id_a2172c64" ON "sevamgmt_sevadar_languages" ("sevadar_id");
CREATE INDEX "sevamgmt_sevadar_languages_codes_id_0a071a0b" ON "sevamgmt_sevadar_languages" ("codes_id");
CREATE TABLE IF NOT EXISTS "django_session" ("session_key" varchar(40) NOT NULL PRIMARY KEY, "session_data" text NOT NULL, "expire_date" datetime NOT NULL);
CREATE INDEX "django_session_expire_date_a5c62663" ON "django_session" ("expire_date");
CREATE TABLE IF NOT EXISTS "configmgmt_address" ("created_by" varchar(50) NOT NULL, "created_dttm" datetime NOT NULL, "updated_by" varchar(50) NOT NULL, "updated_dttm" datetime NOT NULL, "address_id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "street_address" varchar(50) NULL, "suburb" varchar(30) NOT NULL, "pin" varchar(4) NOT NULL, "country_id" varchar(7) NOT NULL REFERENCES "configmgmt_codes" ("field_value") DEFERRABLE INITIALLY DEFERRED, "state_id" varchar(7) NOT NULL REFERENCES "configmgmt_codes" ("field_value") DEFERRABLE INITIALLY DEFERRED);
CREATE UNIQUE INDEX "configmgmt_address_street_address_suburb_state_id_2c2c8f10_uniq" ON "configmgmt_address" ("street_address", "suburb", "state_id");
CREATE INDEX "configmgmt_address_country_id_9dbed5d3" ON "configmgmt_address" ("country_id");
CREATE INDEX "configmgmt_address_state_id_1f5590fc" ON "configmgmt_address" ("state_id");
CREATE TABLE IF NOT EXISTS "sevamgmt_sevadar_skills" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "sevadar_id" integer NOT NULL REFERENCES "sevamgmt_sevadar" ("id") DEFERRABLE INITIALLY DEFERRED, "skill_id" varchar(10) NOT NULL REFERENCES "sevamgmt_skill" ("id") DEFERRABLE INITIALLY DEFERRED);
CREATE UNIQUE INDEX "sevamgmt_sevadar_skills_sevadar_id_skill_id_7273bf4e_uniq" ON "sevamgmt_sevadar_skills" ("sevadar_id", "skill_id");
CREATE INDEX "sevamgmt_sevadar_skills_sevadar_id_27b601de" ON "sevamgmt_sevadar_skills" ("sevadar_id");
CREATE INDEX "sevamgmt_sevadar_skills_skill_id_2fc57c89" ON "sevamgmt_sevadar_skills" ("skill_id");
CREATE TABLE IF NOT EXISTS "configmgmt_codes" ("created_by" varchar(50) NOT NULL, "created_dttm" datetime NOT NULL, "updated_by" varchar(50) NOT NULL, "updated_dttm" datetime NOT NULL, "field_name" varchar(250) NOT NULL, "field_value" varchar(7) NOT NULL PRIMARY KEY, "sequence" integer NOT NULL, "effective_date" date NOT NULL, "effective_status" varchar(1) NOT NULL, "long_description" varchar(50) NOT NULL, "short_description" varchar(50) NOT NULL);
CREATE UNIQUE INDEX "configmgmt_codes_field_name_sequence_b3a463a0_uniq" ON "configmgmt_codes" ("field_name", "sequence");
CREATE UNIQUE INDEX "configmgmt_codes_field_name_field_value_2c0967bc_uniq" ON "configmgmt_codes" ("field_name", "field_value");
CREATE INDEX "configmgmt_codes_short_description_7c156884" ON "configmgmt_codes" ("short_description");
CREATE TABLE IF NOT EXISTS "attandancemgmt_attendance" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "created_by" varchar(50) NOT NULL, "updated_by" varchar(50) NOT NULL, "scheduled_time" datetime NULL, "start_time" datetime NULL, "end_time" datetime NULL, "created_dttm" datetime NOT NULL, "updated_dttm" datetime NOT NULL, "seva_id" integer NOT NULL REFERENCES "sevamgmt_seva" ("id") DEFERRABLE INITIALLY DEFERRED);
CREATE INDEX "attandancemgmt_attendance_seva_id_89b88806" ON "attandancemgmt_attendance" ("seva_id");
CREATE TABLE IF NOT EXISTS "configmgmt_dataimport" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "created_by" varchar(50) NOT NULL, "created_dttm" datetime NOT NULL, "updated_by" varchar(50) NOT NULL, "updated_dttm" datetime NOT NULL, "input_file" varchar(100) NULL, "import_date" date NULL, "total_rows" varchar(10) NULL, "row_created" varchar(10) NULL, "row_errors" varchar(10) NULL, "import_type_id" varchar(7) NULL REFERENCES "configmgmt_codes" ("field_value") DEFERRABLE INITIALLY DEFERRED, "error_log" varchar(100) NULL, "info_log" varchar(100) NULL);
CREATE INDEX "configmgmt_dataimport_import_type_id_89dce88a" ON "configmgmt_dataimport" ("import_type_id");
CREATE TABLE IF NOT EXISTS "sevamgmt_event" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "created_by" varchar(50) NOT NULL, "created_dttm" datetime NOT NULL, "updated_by" varchar(50) NOT NULL, "updated_dttm" datetime NOT NULL, "name" varchar(100) NOT NULL, "start_date" date NULL, "end_date" date NULL, "centre_id" integer NOT NULL REFERENCES "configmgmt_centre" ("centre_id") DEFERRABLE INITIALLY DEFERRED, "type_id" varchar(7) NOT NULL REFERENCES "configmgmt_codes" ("field_value") DEFERRABLE INITIALLY DEFERRED);
CREATE INDEX "sevamgmt_event_name_538756f3" ON "sevamgmt_event" ("name");
CREATE INDEX "sevamgmt_event_centre_id_6266f443" ON "sevamgmt_event" ("centre_id");
CREATE INDEX "sevamgmt_event_type_id_66d3d91d" ON "sevamgmt_event" ("type_id");
CREATE TABLE IF NOT EXISTS "sevamgmt_seva_area_detail" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "created_by" varchar(50) NOT NULL, "created_dttm" datetime NOT NULL, "updated_by" varchar(50) NOT NULL, "updated_dttm" datetime NOT NULL, "seva_sub_area" varchar(50) NOT NULL, "category_id" varchar(7) NOT NULL REFERENCES "configmgmt_codes" ("field_value") DEFERRABLE INITIALLY DEFERRED, "event_type_id" varchar(7) NOT NULL REFERENCES "configmgmt_codes" ("field_value") DEFERRABLE INITIALLY DEFERRED, "seva_area_id" varchar(7) NOT NULL REFERENCES "configmgmt_codes" ("field_value") DEFERRABLE INITIALLY DEFERRED, "status_id" varchar(7) NOT NULL REFERENCES "configmgmt_codes" ("field_value") DEFERRABLE INITIALLY DEFERRED);
CREATE UNIQUE INDEX "sevamgmt_seva_area_detail_event_type_id_category_id_seva_area_id_seva_sub_area_295525cc_uniq" ON "sevamgmt_seva_area_detail" ("event_type_id", "category_id", "seva_area_id", "seva_sub_area");
CREATE INDEX "sevamgmt_seva_area_detail_category_id_b78f42c0" ON "sevamgmt_seva_area_detail" ("category_id");
CREATE INDEX "sevamgmt_seva_area_detail_event_type_id_929c9058" ON "sevamgmt_seva_area_detail" ("event_type_id");
CREATE INDEX "sevamgmt_seva_area_detail_seva_area_id_8d681a8a" ON "sevamgmt_seva_area_detail" ("seva_area_id");
CREATE INDEX "sevamgmt_seva_area_detail_status_id_d25ace24" ON "sevamgmt_seva_area_detail" ("status_id");
CREATE TABLE IF NOT EXISTS "sevamgmt_sevadar_availability" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "created_by" varchar(50) NOT NULL, "created_dttm" datetime NOT NULL, "updated_by" varchar(50) NOT NULL, "updated_dttm" datetime NOT NULL, "centre_id" integer NOT NULL REFERENCES "configmgmt_centre" ("centre_id") DEFERRABLE INITIALLY DEFERRED, "seva_type_id" varchar(7) NOT NULL REFERENCES "configmgmt_codes" ("field_value") DEFERRABLE INITIALLY DEFERRED, "sevadar_id" bigint NOT NULL REFERENCES "sevamgmt_sevadar" ("id") DEFERRABLE INITIALLY DEFERRED, "weekday_id" varchar(7) NOT NULL REFERENCES "configmgmt_codes" ("field_value") DEFERRABLE INITIALLY DEFERRED);
CREATE UNIQUE INDEX "sevamgmt_sevadar_availability_sevadar_id_seva_type_id_centre_id_weekday_id_9d398739_uniq" ON "sevamgmt_sevadar_availability" ("sevadar_id", "seva_type_id", "centre_id", "weekday_id");
CREATE INDEX "sevamgmt_sevadar_availability_centre_id_16ef305e" ON "sevamgmt_sevadar_availability" ("centre_id");
CREATE INDEX "sevamgmt_sevadar_availability_seva_type_id_8c2d1d7f" ON "sevamgmt_sevadar_availability" ("seva_type_id");
CREATE INDEX "sevamgmt_sevadar_availability_sevadar_id_744cafd9" ON "sevamgmt_sevadar_availability" ("sevadar_id");
CREATE INDEX "sevamgmt_sevadar_availability_weekday_id_315b5d47" ON "sevamgmt_sevadar_availability" ("weekday_id");
CREATE TABLE IF NOT EXISTS "sevamgmt_sevadar_certificate" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "created_by" varchar(50) NOT NULL, "created_dttm" datetime NOT NULL, "updated_by" varchar(50) NOT NULL, "updated_dttm" datetime NOT NULL, "cert_id" varchar(50) NULL, "expiry_date" date NULL, "cert_name_id" bigint NOT NULL REFERENCES "sevamgmt_certificate" ("id") DEFERRABLE INITIALLY DEFERRED, "sevadar_id" bigint NOT NULL REFERENCES "sevamgmt_sevadar" ("id") DEFERRABLE INITIALLY DEFERRED, "document" varchar(100) NULL);
CREATE INDEX "sevamgmt_sevadar_certificate_cert_name_id_0711e674" ON "sevamgmt_sevadar_certificate" ("cert_name_id");
CREATE INDEX "sevamgmt_sevadar_certificate_sevadar_id_bd56d1ea" ON "sevamgmt_sevadar_certificate" ("sevadar_id");
CREATE TABLE IF NOT EXISTS "sevamgmt_waitlist" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "created_by" varchar(50) NOT NULL, "created_dttm" datetime NOT NULL, "updated_by" varchar(50) NOT NULL, "updated_dttm" datetime NOT NULL, "can_reach_on_time" bool NULL, "family_dependent" bool NULL, "family_arrangement" varchar(255) NULL, "caller_comments" text NULL, "caller_attempts" smallint unsigned NOT NULL CHECK ("caller_attempts" >= 0), "original_waitlist_on" date NOT NULL, "revised_waitlist_on" date NOT NULL, "available" bool NULL, "revised_waitlist_by_id" bigint NULL REFERENCES "sevamgmt_sevadar" ("id") DEFERRABLE INITIALLY DEFERRED, "sevadar_id" bigint NOT NULL UNIQUE REFERENCES "sevamgmt_sevadar" ("id") DEFERRABLE INITIALLY DEFERRED, "status_id" varchar(7) NOT NULL REFERENCES "configmgmt_codes" ("field_value") DEFERRABLE INITIALLY DEFERRED, "transport_id" varchar(7) NULL REFERENCES "configmgmt_codes" ("field_value") DEFERRABLE INITIALLY DEFERRED);
CREATE INDEX "sevamgmt_waitlist_revised_waitlist_by_id_697d49a0" ON "sevamgmt_waitlist" ("revised_waitlist_by_id");
CREATE INDEX "sevamgmt_waitlist_status_id_978cd106" ON "sevamgmt_waitlist" ("status_id");
CREATE INDEX "sevamgmt_waitlist_transport_id_8513eedb" ON "sevamgmt_waitlist" ("transport_id");
CREATE TABLE IF NOT EXISTS "sevamgmt_sevadar" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "created_by" varchar(50) NOT NULL, "created_dttm" datetime NOT NULL, "updated_by" varchar(50) NOT NULL, "updated_dttm" datetime NOT NULL, "image" varchar(100) NULL, "birth_year" integer unsigned NOT NULL CHECK ("birth_year" >= 0), "email" varchar(255) NULL, "emergency_contact_name" varchar(30) NULL, "emergency_contact_phone" varchar(10) NULL, "initiated" bool NOT NULL, "year_initiated" integer unsigned NULL CHECK ("year_initiated" >= 0), "current_occupation" varchar(50) NULL, "previous_occupation" varchar(50) NULL, "other_languages" varchar(250) NULL, "other_skill" varchar(250) NULL, "general_comments" text NULL, "verified" bool NOT NULL, "last_verify_date" date NULL, "contact_relationship_id" varchar(7) NULL REFERENCES "configmgmt_codes" ("field_value") DEFERRABLE INITIALLY DEFERRED, "person_id" bigint NOT NULL UNIQUE REFERENCES "sangat_person" ("id") DEFERRABLE INITIALLY DEFERRED, "status_id" varchar(7) NOT NULL REFERENCES "configmgmt_codes" ("field_value") DEFERRABLE INITIALLY DEFERRED, "induction_completed" bool NOT NULL, "waitlisted_for_satsang_seva" bool NOT NULL, "qr_code" varchar(64) NOT NULL, "parent_1_name" varchar(50) NULL, "parent_1_number" varchar(15) NULL, "parent_2_name" varchar(50) NULL, "parent_2_number" varchar(15) NULL, "relevant_experience" decimal NULL);
CREATE INDEX "sevamgmt_sevadar_contact_relationship_id_759020e9" ON "sevamgmt_sevadar" ("contact_relationship_id");
CREATE INDEX "sevamgmt_sevadar_status_id_fa02de86" ON "sevamgmt_sevadar" ("status_id");
CREATE TABLE IF NOT EXISTS "sevamgmt_sevadardoc" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "created_by" varchar(50) NOT NULL, "created_dttm" datetime NOT NULL, "updated_by" varchar(50) NOT NULL, "updated_dttm" datetime NOT NULL, "doc_name" varchar(50) NOT NULL);
CREATE TABLE IF NOT EXISTS "sevamgmt_sevadar_document" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "created_by" varchar(50) NOT NULL, "created_dttm" datetime NOT NULL, "updated_by" varchar(50) NOT NULL, "updated_dttm" datetime NOT NULL, "doc_date" date NULL, "sevadar_id" bigint NOT NULL REFERENCES "sevamgmt_sevadar" ("id") DEFERRABLE INITIALLY DEFERRED, "sevadardoc_name_id" bigint NOT NULL REFERENCES "sevamgmt_sevadardoc" ("id") DEFERRABLE INITIALLY DEFERRED, "document_path" varchar(100) NOT NULL);
CREATE INDEX "sevamgmt_sevadar_document_sevadar_id_a7de0aeb" ON "sevamgmt_sevadar_document" ("sevadar_id");
CREATE INDEX "sevamgmt_sevadar_document_sevadardoc_name_id_56a9cb86" ON "sevamgmt_sevadar_document" ("sevadardoc_name_id");
CREATE TABLE IF NOT EXISTS "attandancemgmt_sangat_attendance" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "created_by" varchar(50) NOT NULL, "created_dttm" datetime NOT NULL, "updated_by" varchar(50) NOT NULL, "updated_dttm" datetime NOT NULL, "event_date" date NOT NULL, "cars" integer unsigned NOT NULL CHECK ("cars" >= 0), "adults_main_hall" integer unsigned NOT NULL CHECK ("adults_main_hall" >= 0), "adults_family_area" integer unsigned NOT NULL CHECK ("adults_family_area" >= 0), "children_family_area" integer unsigned NOT NULL CHECK ("children_family_area" >= 0), "children_lwr_story_time" integer unsigned NOT NULL CHECK ("children_lwr_story_time" >= 0), "children_life_talk" integer unsigned NOT NULL CHECK ("children_life_talk" >= 0), "event_id" bigint NOT NULL REFERENCES "sevamgmt_event" ("id") DEFERRABLE INITIALLY DEFERRED, "sangat_in_buses" integer unsigned NOT NULL CHECK ("sangat_in_buses" >= 0), "comments" text NULL);
CREATE UNIQUE INDEX "attandancemgmt_sangat_attendance_event_id_event_date_e21b52cf_uniq" ON "attandancemgmt_sangat_attendance" ("event_id", "event_date");
CREATE INDEX "attandancemgmt_sangat_attendance_event_id_fc72caeb" ON "attandancemgmt_sangat_attendance" ("event_id");
CREATE INDEX "attandancem_start_t_321e14_idx" ON "attandancemgmt_attendance" ("start_time");
CREATE TABLE IF NOT EXISTS "configmgmt_sotsuser" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "password" varchar(128) NOT NULL, "last_login" datetime NULL, "is_superuser" bool NOT NULL, "username" varchar(150) NOT NULL UNIQUE, "first_name" varchar(150) NOT NULL, "last_name" varchar(150) NOT NULL, "email" varchar(254) NOT NULL, "is_staff" bool NOT NULL, "is_active" bool NOT NULL, "date_joined" datetime NOT NULL, "designation" varchar(50) NULL, "centre_id" integer NULL REFERENCES "configmgmt_centre" ("centre_id") DEFERRABLE INITIALLY DEFERRED, "must_change_password" bool NOT NULL);
CREATE INDEX "configmgmt_sotsuser_centre_id_8c58632c" ON "configmgmt_sotsuser" ("centre_id");
CREATE TABLE IF NOT EXISTS "sevamgmt_sevadar_idcard" ("updated_by" varchar(50) NOT NULL, "created_by" varchar(50) NOT NULL, "id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "distribution_status" bool NOT NULL, "card_number" varchar(20) NOT NULL, "issue_date" date NULL, "expiry_date" date NULL, "handed_to" varchar(10) NOT NULL, "handover_details" varchar(255) NOT NULL, "comments" varchar(255) NOT NULL, "created_dttm" datetime NOT NULL, "updated_dttm" datetime NOT NULL, "sevadar_id" bigint NOT NULL REFERENCES "sevamgmt_sevadar" ("id") DEFERRABLE INITIALLY DEFERRED);
CREATE INDEX "sevamgmt_sevadar_idcard_sevadar_id_b5555119" ON "sevamgmt_sevadar_idcard" ("sevadar_id");
CREATE TABLE IF NOT EXISTS "sevamgmt_seva" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "created_by" varchar(50) NOT NULL, "created_dttm" datetime NOT NULL, "updated_by" varchar(50) NOT NULL, "updated_dttm" datetime NOT NULL, "start_date" date NULL, "end_date" date NULL, "assigned_team_id" bigint NOT NULL REFERENCES "sevamgmt_seva_area_detail" ("id") DEFERRABLE INITIALLY DEFERRED, "centre_id" integer NOT NULL REFERENCES "configmgmt_centre" ("centre_id") DEFERRABLE INITIALLY DEFERRED, "event_id" bigint NOT NULL REFERENCES "sevamgmt_event" ("id") DEFERRABLE INITIALLY DEFERRED, "role_id" varchar(7) NOT NULL REFERENCES "configmgmt_codes" ("field_value") DEFERRABLE INITIALLY DEFERRED, "sevadar_id" bigint NOT NULL REFERENCES "sevamgmt_sevadar" ("id") DEFERRABLE INITIALLY DEFERRED, "status_id" varchar(7) NOT NULL REFERENCES "configmgmt_codes" ("field_value") DEFERRABLE INITIALLY DEFERRED, "comments" varchar(255) NOT NULL);
CREATE INDEX "sevamgmt_seva_assigned_team_id_75fa810b" ON "sevamgmt_seva" ("assigned_team_id");
CREATE INDEX "sevamgmt_seva_centre_id_823fb5da" ON "sevamgmt_seva" ("centre_id");
CREATE INDEX "sevamgmt_seva_event_id_111335ff" ON "sevamgmt_seva" ("event_id");
CREATE INDEX "sevamgmt_seva_role_id_bda19675" ON "sevamgmt_seva" ("role_id");
CREATE INDEX "sevamgmt_seva_sevadar_id_814d5508" ON "sevamgmt_seva" ("sevadar_id");
CREATE INDEX "sevamgmt_seva_status_id_b19c609b" ON "sevamgmt_seva" ("status_id");
CREATE TABLE IF NOT EXISTS "sevamgmt_certificate" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "created_by" varchar(50) NOT NULL, "created_dttm" datetime NOT NULL, "updated_by" varchar(50) NOT NULL, "updated_dttm" datetime NOT NULL, "name" varchar(50) NOT NULL, "requires_id" bool NOT NULL, "requires_exp_dt" bool NOT NULL, "add_to_seva_report" bool NOT NULL);
CREATE TABLE IF NOT EXISTS "sangat_family" ("created_by" varchar(50) NOT NULL, "created_dttm" datetime NOT NULL, "updated_by" varchar(50) NOT NULL, "updated_dttm" datetime NOT NULL, "family_id" varchar(10) NOT NULL PRIMARY KEY, "family_phonetree_form" varchar(100) NULL, "comments" text NULL, "address_id" integer NOT NULL REFERENCES "configmgmt_address" ("address_id") DEFERRABLE INITIALLY DEFERRED);
CREATE TABLE IF NOT EXISTS "sangat_family_member" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "created_by" varchar(50) NOT NULL, "created_dttm" datetime NOT NULL, "updated_by" varchar(50) NOT NULL, "updated_dttm" datetime NOT NULL, "family_id" varchar(10) NOT NULL REFERENCES "sangat_family" ("family_id") DEFERRABLE INITIALLY DEFERRED, "sangat_member_id" bigint NOT NULL UNIQUE REFERENCES "sangat_person" ("id") DEFERRABLE INITIALLY DEFERRED);
CREATE INDEX "sangat_family_address_id_a16d4ae3" ON "sangat_family" ("address_id");
CREATE INDEX "sangat_family_member_family_id_239d8e04" ON "sangat_family_member" ("family_id");
CREATE TABLE IF NOT EXISTS "sangat_person" ("id" integer NOT NULL PRIMARY KEY AUTOINCREMENT, "created_by" varchar(50) NOT NULL, "created_dttm" datetime NOT NULL, "updated_by" varchar(50) NOT NULL, "updated_dttm" datetime NOT NULL, "first_name" varchar(50) NULL, "middle_name" varchar(50) NULL, "last_name" varchar(255) NOT NULL, "nick_name" varchar(255) NULL, "mobile" varchar(17) NULL, "home_phone" varchar(12) NULL, "address_id" integer NULL REFERENCES "configmgmt_address" ("address_id") DEFERRABLE INITIALLY DEFERRED, "centre_id" integer NOT NULL REFERENCES "configmgmt_centre" ("centre_id") DEFERRABLE INITIALLY DEFERRED, "gender_id" varchar(7) NOT NULL REFERENCES "configmgmt_codes" ("field_value") DEFERRABLE INITIALLY DEFERRED, "title_id" varchar(7) NOT NULL REFERENCES "configmgmt_codes" ("field_value") DEFERRABLE INITIALLY DEFERRED, "comments" text NULL, "status_id" varchar(7) NOT NULL REFERENCES "configmgmt_codes" ("field_value") DEFERRABLE INITIALLY DEFERRED, "phonetree_form" varchar(100) NULL, "contact_preference" bool NULL);
CREATE UNIQUE INDEX "sangat_person_first_name_mobile_1cad8006_uniq" ON "sangat_person" ("first_name", "mobile");
CREATE INDEX "sangat_person_address_id_516c0884" ON "sangat_person" ("address_id");
CREATE INDEX "sangat_person_centre_id_94412c2b" ON "sangat_person" ("centre_id");
CREATE INDEX "sangat_person_gender_id_8b36bfc5" ON "sangat_person" ("gender_id");
CREATE INDEX "sangat_person_title_id_e41c3a66" ON "sangat_person" ("title_id");
CREATE INDEX "sangat_person_status_id_1450875c" ON "sangat_person" ("status_id");
"""


def _create_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(LEGACY_SCHEMA_SQL)


def _insert_rows(connection: sqlite3.Connection) -> None:
    stamp = "2024-01-01T00:00:00"
    code_rows = [
        (
            "system",
            stamp,
            "system",
            stamp,
            "Country",
            "AUS",
            1,
            "2024-01-01",
            "A",
            "Australia",
            "Australia",
        ),
        (
            "system",
            stamp,
            "system",
            stamp,
            "State",
            "VIC",
            2,
            "2024-01-01",
            "A",
            "Victoria",
            "Victoria",
        ),
        ("system", stamp, "system", stamp, "Gender", "F", 3, "2024-01-01", "A", "Female", "Female"),
        ("system", stamp, "system", stamp, "Title", "MS", 4, "2024-01-01", "A", "Ms", "Ms"),
        (
            "system",
            stamp,
            "system",
            stamp,
            "Status",
            "ACTIVE",
            5,
            "2024-01-01",
            "A",
            "Active",
            "Active",
        ),
        (
            "system",
            stamp,
            "system",
            stamp,
            "Status",
            "CLOSED",
            6,
            "2024-01-01",
            "A",
            "Retired",
            "Retired",
        ),
        (
            "system",
            stamp,
            "system",
            stamp,
            "Status",
            "INACTIV",
            17,
            "2024-01-01",
            "A",
            "Inactive",
            "Inactive",
        ),
        (
            "system",
            stamp,
            "system",
            stamp,
            "Status",
            "ONBREAK",
            18,
            "2024-01-01",
            "A",
            "On break",
            "On break",
        ),
        (
            "system",
            stamp,
            "system",
            stamp,
            "Status",
            "DRAFT",
            19,
            "2024-01-01",
            "A",
            "Draft",
            "Draft",
        ),
        (
            "system",
            stamp,
            "system",
            stamp,
            "Status",
            "BLOCK",
            20,
            "2024-01-01",
            "A",
            "Blocked",
            "Blocked",
        ),
        (
            "system",
            stamp,
            "system",
            stamp,
            "Status",
            "SACTIVE",
            21,
            "2024-01-01",
            "A",
            "Sangat active",
            "Sangat active",
        ),
        (
            "system",
            stamp,
            "system",
            stamp,
            "Status",
            "SINACTI",
            22,
            "2024-01-01",
            "A",
            "Sangat inactive",
            "Sangat inactive",
        ),
        (
            "system",
            stamp,
            "system",
            stamp,
            "Status",
            "ACTV",
            23,
            "2024-01-01",
            "A",
            "Seva active",
            "Seva active",
        ),
        (
            "system",
            stamp,
            "system",
            stamp,
            "Event Type",
            "REGS",
            7,
            "2024-01-01",
            "A",
            "Regular Seva",
            "Regular Seva",
        ),
        (
            "system",
            stamp,
            "system",
            stamp,
            "Event Type",
            "UNKNOWN_EVENT",
            8,
            "2024-01-01",
            "A",
            "Unknown event",
            "Unknown event",
        ),
        (
            "system",
            stamp,
            "system",
            stamp,
            "Category",
            "SYN",
            9,
            "2024-01-01",
            "A",
            "Synthetic category",
            "Synthetic category",
        ),
        (
            "system",
            stamp,
            "system",
            stamp,
            "Seva Area",
            "KITCHEN",
            10,
            "2024-01-01",
            "A",
            "Kitchen",
            "Kitchen",
        ),
        (
            "system",
            stamp,
            "system",
            stamp,
            "Role",
            "SEVADAR",
            11,
            "2024-01-01",
            "A",
            "Sevadar",
            "Sevadar",
        ),
        ("system", stamp, "system", stamp, "Transport", "CAR", 12, "2024-01-01", "A", "Car", "Car"),
        (
            "system",
            stamp,
            "system",
            stamp,
            "Language",
            "HIN",
            13,
            "2024-01-01",
            "A",
            "Hindi",
            "Hindi",
        ),
        (
            "system",
            stamp,
            "system",
            stamp,
            "Language",
            "UNKNOWN_LANGUAGE",
            14,
            "2024-01-01",
            "A",
            "Unknown language",
            "Unknown language",
        ),
        (
            "system",
            stamp,
            "system",
            stamp,
            "Gender",
            "UNKNOWN_CODE",
            15,
            "2024-01-01",
            "A",
            "Unknown code",
            "Unknown code",
        ),
        (
            "system",
            stamp,
            "system",
            stamp,
            "Waitlist",
            "WAITING",
            16,
            "2024-01-01",
            "A",
            "Waiting",
            "Waiting",
        ),
    ]
    connection.executemany(
        "INSERT INTO configmgmt_codes VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", code_rows
    )
    connection.execute(
        "INSERT INTO configmgmt_address(created_by,created_dttm,updated_by,updated_dttm,address_id,street_address,suburb,pin,country_id,state_id) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (
            "system",
            stamp,
            "system",
            stamp,
            1,
            "10 Synthetic Road",
            "Fictionville",
            "3000",
            "AUS",
            "VIC",
        ),
    )
    connection.executemany(
        "INSERT INTO configmgmt_centre(created_by,created_dttm,updated_by,updated_dttm,centre_id,centre_name,notes,centre_address_id,type_id) VALUES (?,?,?,?,?,?,?,?,?)",
        [
            (
                "system",
                stamp,
                "system",
                stamp,
                10,
                "Example Centre",
                "Synthetic source row",
                1,
                "REGS",
            ),
            (
                "system",
                stamp,
                "system",
                stamp,
                11,
                "Example Centre",
                "Duplicate-looking centre name",
                1,
                "UNKNOWN_EVENT",
            ),
        ],
    )
    connection.execute("INSERT INTO auth_group(id,name) VALUES (?,?)", (1, "Synthetic group"))
    connection.execute(
        "INSERT INTO django_content_type(id,app_label,model) VALUES (?,?,?)", (1, "sots", "user")
    )
    connection.execute(
        "INSERT INTO auth_permission(id,content_type_id,codename,name) VALUES (?,?,?,?)",
        (1, 1, "view_user", "Can view user"),
    )
    connection.execute("INSERT INTO configmgmt_sotsgroup(group_ptr_id) VALUES (?)", (1,))
    connection.execute(
        "INSERT INTO configmgmt_sotsuser(id,password,last_login,is_superuser,username,first_name,last_name,email,is_staff,is_active,date_joined,designation,centre_id,must_change_password) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            1,
            "!disabled",
            None,
            0,
            "synthetic_operator",
            "Synthetic",
            "Operator",
            "synthetic@example.invalid",
            1,
            1,
            stamp,
            None,
            10,
            0,
        ),
    )
    connection.execute(
        "INSERT INTO configmgmt_sotsuser_groups(id,sotsuser_id,group_id) VALUES (?,?,?)", (1, 1, 1)
    )
    connection.execute(
        "INSERT INTO configmgmt_sotsuser_user_permissions(id,sotsuser_id,permission_id) VALUES (?,?,?)",
        (1, 1, 1),
    )
    people = [
        (
            100,
            "Alex",
            "Example",
            "Lex",
            "0400000001",
            "F",
            "MS",
            "Synthetic repeated-phone case A",
            "ACTV",
        ),
        (
            101,
            "Alexa",
            "Example-Senior",
            None,
            "0400000001",
            "F",
            "MS",
            "Synthetic repeated-phone case B",
            "ACTV",
        ),
        (
            102,
            "Casey",
            "Example",
            None,
            "0300000002",
            "UNKNOWN_CODE",
            "MS",
            "Synthetic retired row",
            "RETIRED",
        ),
    ]
    for person_id, first, last, nick, mobile, gender, title, comments, status in people:
        connection.execute(
            "INSERT INTO sangat_person(created_by,created_dttm,updated_by,updated_dttm,id,first_name,middle_name,last_name,nick_name,mobile,home_phone,address_id,centre_id,gender_id,title_id,comments,status_id,phonetree_form,contact_preference) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "system",
                stamp,
                "system",
                stamp,
                person_id,
                first,
                None,
                last,
                nick,
                mobile,
                None,
                1,
                10 if person_id != 102 else 11,
                gender,
                title,
                comments,
                {"ACTV": "SACTIVE", "RETIRED": "SINACTI"}.get(status, status),
                None,
                None,
            ),
        )
    connection.execute(
        "INSERT INTO sangat_family(created_by,created_dttm,updated_by,updated_dttm,family_id,family_phonetree_form,comments,address_id) VALUES (?,?,?,?,?,?,?,?)",
        ("system", stamp, "system", stamp, "200", None, "Synthetic family relationship", 1),
    )
    connection.executemany(
        "INSERT INTO sangat_family_member(created_by,created_dttm,updated_by,updated_dttm,id,family_id,sangat_member_id) VALUES (?,?,?,?,?,?,?)",
        [
            ("system", stamp, "system", stamp, 201, "200", 100),
            ("system", stamp, "system", stamp, 202, "200", 101),
        ],
    )
    connection.execute(
        "INSERT INTO sevamgmt_certificate(created_by,created_dttm,updated_by,updated_dttm,id,name,requires_id,requires_exp_dt,add_to_seva_report) VALUES (?,?,?,?,?,?,?,?,?)",
        ("system", stamp, "system", stamp, 300, "Synthetic induction", 0, 1, 1),
    )
    sevadar_rows = [
        (
            600,
            100,
            "photos/600.bin",
            1980,
            "alex@example.invalid",
            1,
            "ACTIVE",
            "synthetic-card-600",
            1,
        ),
        (
            601,
            101,
            "photos/missing.bin",
            1981,
            "alex2@example.invalid",
            0,
            "DRAFT",
            "synthetic-card-601",
            0,
        ),
        (602, 102, None, 2000, None, 0, "CLOSED", "synthetic-card-602", 0),
    ]
    for sid, pid, image, birth, email, initiated, status, qr, induction in sevadar_rows:
        connection.execute(
            "INSERT INTO sevamgmt_sevadar(created_by,created_dttm,updated_by,updated_dttm,id,image,birth_year,email,emergency_contact_name,emergency_contact_phone,initiated,year_initiated,current_occupation,previous_occupation,other_languages,other_skill,general_comments,verified,last_verify_date,contact_relationship_id,person_id,status_id,induction_completed,waitlisted_for_satsang_seva,qr_code,parent_1_name,parent_1_number,parent_2_name,parent_2_number,relevant_experience) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "system",
                stamp,
                "system",
                stamp,
                sid,
                image,
                birth,
                email,
                "Synthetic Contact" if sid == 601 else None,
                "0400000001" if sid == 601 else None,
                initiated,
                None,
                "Synthetic occupation" if sid == 600 else None,
                None,
                "Hindi, UnknownLanguage" if sid == 600 else None,
                None,
                "Synthetic comments",
                1,
                None,
                None,
                pid,
                status,
                induction,
                0,
                qr,
                None,
                None,
                None,
                None,
                2 if sid == 600 else None,
            ),
        )
    connection.executemany(
        "INSERT INTO sevamgmt_sevadar_languages(id,sevadar_id,codes_id) VALUES (?,?,?)",
        [(1100, 600, "HIN"), (1101, 600, "UNKNOWN_LANGUAGE")],
    )
    connection.execute(
        "INSERT INTO sevamgmt_sevadar_certificate(created_by,created_dttm,updated_by,updated_dttm,id,cert_id,expiry_date,cert_name_id,sevadar_id,document) VALUES (?,?,?,?,?,?,?,?,?,?)",
        ("system", stamp, "system", stamp, 800, "SYN-300", "2025-01-01", 300, 600, None),
    )
    connection.execute(
        "INSERT INTO sevamgmt_sevadardoc(created_by,created_dttm,updated_by,updated_dttm,id,doc_name) VALUES (?,?,?,?,?,?)",
        ("system", stamp, "system", stamp, 900, "Synthetic proof"),
    )
    connection.execute(
        "INSERT INTO sevamgmt_sevadar_document(created_by,created_dttm,updated_by,updated_dttm,id,doc_date,sevadar_id,sevadardoc_name_id,document_path) VALUES (?,?,?,?,?,?,?,?,?)",
        ("system", stamp, "system", stamp, 901, "2024-01-01", 600, 900, "docs/901.pdf"),
    )
    connection.executemany(
        "INSERT INTO sevamgmt_event(created_by,created_dttm,updated_by,updated_dttm,id,name,start_date,end_date,centre_id,type_id) VALUES (?,?,?,?,?,?,?,?,?,?)",
        [
            (
                "system",
                stamp,
                "system",
                stamp,
                400,
                "Synthetic regular seva",
                "2024-04-06",
                "2024-04-07",
                10,
                "REGS",
            ),
            (
                "system",
                stamp,
                "system",
                stamp,
                401,
                "Synthetic unknown event",
                "2024-04-07",
                "2024-04-07",
                11,
                "UNKNOWN_EVENT",
            ),
        ],
    )
    connection.execute(
        "INSERT INTO sevamgmt_seva_area_detail(created_by,created_dttm,updated_by,updated_dttm,id,seva_sub_area,category_id,event_type_id,seva_area_id,status_id) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (
            "system",
            stamp,
            "system",
            stamp,
            500,
            "Synthetic kitchen",
            "SYN",
            "REGS",
            "KITCHEN",
            "ACTV",
        ),
    )
    connection.executemany(
        "INSERT INTO sevamgmt_seva(created_by,created_dttm,updated_by,updated_dttm,id,start_date,end_date,assigned_team_id,centre_id,event_id,role_id,sevadar_id,status_id,comments) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (
                "system",
                stamp,
                "system",
                stamp,
                1200,
                "2024-04-06",
                "2024-04-07",
                500,
                10,
                400,
                "SEVADAR",
                600,
                "ACTV",
                "Synthetic assignment",
            ),
            (
                "system",
                stamp,
                "system",
                stamp,
                1201,
                "2024-04-07",
                "2024-04-07",
                500,
                11,
                401,
                "SEVADAR",
                601,
                "ACTV",
                "Synthetic assignment",
            ),
        ],
    )
    connection.execute(
        "INSERT INTO sevamgmt_waitlist(created_by,created_dttm,updated_by,updated_dttm,id,can_reach_on_time,family_dependent,family_arrangement,caller_comments,caller_attempts,original_waitlist_on,revised_waitlist_on,available,revised_waitlist_by_id,sevadar_id,status_id,transport_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            "system",
            stamp,
            "system",
            stamp,
            1250,
            1,
            0,
            "Synthetic arrangement",
            "Synthetic call",
            1,
            "2024-01-01",
            "2024-01-02",
            1,
            None,
            601,
            "WAITING",
            "CAR",
        ),
    )
    connection.executemany(
        "INSERT INTO sevamgmt_sevadar_idcard(updated_by,created_by,id,distribution_status,card_number,issue_date,expiry_date,handed_to,handover_details,comments,created_dttm,updated_dttm,sevadar_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (
                "system",
                "system",
                1000,
                0,
                "CARD-600-OLD",
                "2023-01-01",
                "2023-12-31",
                "staff",
                "Synthetic handover",
                "Synthetic old card",
                stamp,
                stamp,
                600,
            ),
            (
                "system",
                "system",
                1001,
                1,
                "CARD-600-CURRENT",
                "2024-01-01",
                None,
                "staff",
                "Synthetic handover",
                "Synthetic current card",
                stamp,
                stamp,
                600,
            ),
        ],
    )
    connection.execute(
        "INSERT INTO attandancemgmt_attendance(id,created_by,updated_by,scheduled_time,start_time,end_time,created_dttm,updated_dttm,seva_id) VALUES (?,?,?,?,?,?,?,?,?)",
        (
            1300,
            "system",
            "system",
            "2024-04-07T02:30:00",
            "2024-04-07T02:30:00",
            "2024-04-07T03:15:00",
            stamp,
            stamp,
            1200,
        ),
    )
    connection.execute(
        "INSERT INTO attandancemgmt_sangat_attendance(id,created_by,created_dttm,updated_by,updated_dttm,event_date,cars,adults_main_hall,adults_family_area,children_family_area,children_lwr_story_time,children_life_talk,event_id,sangat_in_buses,comments) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            1400,
            "system",
            stamp,
            "system",
            stamp,
            "2024-04-07",
            2,
            12,
            3,
            1,
            2,
            1,
            400,
            4,
            "Synthetic attendance",
        ),
    )
    connection.execute(
        "INSERT INTO sevamgmt_sevadar_availability(created_by,created_dttm,updated_by,updated_dttm,id,centre_id,seva_type_id,sevadar_id,weekday_id) VALUES (?,?,?,?,?,?,?,?,?)",
        ("system", stamp, "system", stamp, 700, 11, "REGS", 602, "REGS"),
    )
    connection.execute(
        "INSERT INTO sevamgmt_skill(created_by,created_dttm,updated_by,updated_dttm,id,name,demand,status,type_id) VALUES (?,?,?,?,?,?,?,?,?)",
        ("system", stamp, "system", stamp, "SKILL1", "Synthetic skill", "0", 1, "REGS"),
    )
    connection.execute(
        "INSERT INTO sevamgmt_sevadar_skills(id,sevadar_id,skill_id) VALUES (?,?,?)",
        (1501, 600, "SKILL1"),
    )
    connection.execute(
        "INSERT INTO configmgmt_dataimport(id,created_by,created_dttm,updated_by,updated_dttm,input_file,import_date,total_rows,row_created,row_errors,import_type_id,error_log,info_log) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            1600,
            "system",
            stamp,
            "system",
            stamp,
            "synthetic.csv",
            "2024-01-01",
            "3",
            "3",
            "0",
            "REGS",
            None,
            None,
        ),
    )
    connection.execute(
        "INSERT INTO django_admin_log(id,action_time,object_id,object_repr,change_message,content_type_id,user_id,action_flag) VALUES (?,?,?,?,?,?,?,?)",
        (1700, stamp, "100", "Synthetic person", "Synthetic change", 1, 1, 1),
    )
    connection.execute(
        "INSERT INTO django_migrations(id,app,name,applied) VALUES (?,?,?,?)",
        (1800, "sangat", "0001_initial", stamp),
    )
    connection.execute(
        "INSERT INTO django_session(session_key,session_data,expire_date) VALUES (?,?,?)",
        ("synthetic-session", "encoded-synthetic-session", "2099-01-01T00:00:00"),
    )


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
    return LegacyDatabaseFixture(
        database_path,
        media_root,
        (
            MediaFixture(
                "photos/600.bin", hashlib.sha256(photo_bytes).hexdigest(), len(photo_bytes)
            ),
        ),
    )
