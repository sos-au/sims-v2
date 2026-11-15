"""Backfill legacy ``django_admin_log`` into v2 ``audit_log``.

Overrides the archive ``SECURITY_RETIRED`` disposition for this table only:
insert-only rows with ``source=MIGRATION``, idempotent via
``correlation_id=legacy-admin-log:<id>``. Original UTC timestamps preserved.
Never copies raw ``object_repr`` (PII).

Entity IDs are remapped when a unique v2 counterpart can be resolved; otherwise
the row is still inserted under ``entity_type=legacy_unknown`` (unattached).

Dry-run by default. Apply with ``--apply``.

Example::

  uv run --project apps/backend python scripts/backfill_django_admin_log.py \\
    --legacy-db apps/backend/.local/migration-syd-20261011/db.sqlite3 \\
    --target-db apps/backend/.local/migration-syd-20261011/migrated-db.sqlite3 \\
    --apply
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_LEGACY_NS = uuid.UUID("8d5f0fd7-7a8f-5f24-8c62-8ee49d99e3c0")
_CORR_PREFIX = "legacy-admin-log:"
_UNMAPPED_ENTITY = "legacy_unknown"

# Django admin action_flag
_ADD, _CHANGE, _DELETE = 1, 2, 3

# content_type app_label.model → v2 entity_type + action codes (create/change/delete)
_TYPE_SPEC: dict[str, tuple[str, str, str, str]] = {
    "attandancemgmt.attendance": (
        "sevadar_attendance",
        "attendance.record",
        "attendance.correct",
        "attendance.void",
    ),
    "attandancemgmt.sangat_attendance": (
        "sangat_attendance",
        "sangat_attendance.create",
        "sangat_attendance.update",
        "sangat_attendance.delete",
    ),
    "sevamgmt.sevadar": ("sevadar", "sevadar.create", "sevadar.update", "sevadar.update"),
    "sangat.person": ("sangat", "sangat.create", "sangat.update", "sangat.update"),
    "sevamgmt.seva": ("seva", "seva.create", "seva.update", "seva.update"),
    "sangat.family": ("family", "family.create", "family.update", "family.update"),
    "configmgmt.sotsuser": ("user", "user.create", "user.create", "user.deactivate"),
    "configmgmt.centre": ("centre", "centre.create", "centre.create", "centre.create"),
    "sevamgmt.event": ("event", "event.create", "event.update", "event.update"),
    "sevamgmt.waitlist": (
        "waitlist_entry",
        "waitlist.create",
        "waitlist.update",
        "waitlist.remove",
    ),
    "sevamgmt.sevadar_idcard": ("id_card", "id_card.issue", "id_card.transition", "id_card.revoke"),
    "sevamgmt.sevadar_certificate": (
        "sevadar_certificate",
        "sevadar.subresource_update",
        "sevadar.subresource_update",
        "sevadar.subresource_update",
    ),
    "sevamgmt.sevadar_document": (
        "sevadar_document",
        "sevadar.subresource_update",
        "sevadar.subresource_update",
        "sevadar.subresource_update",
    ),
}

_FIELD_RE = re.compile(r"[^A-Za-z0-9]+")


def _connect(path: Path, *, readonly: bool) -> sqlite3.Connection:
    if readonly:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    else:
        conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def _uuid5(key: str) -> str:
    return str(uuid.uuid5(_LEGACY_NS, key))


def _norm_name(value: object) -> str:
    return str(value or "").strip().lower()


def _person_key(fn: object, ln: object, mob: object) -> tuple[str, str, str]:
    return (_norm_name(fn), _norm_name(ln), str(mob or "").strip())


def _snake_field(label: str) -> str:
    cleaned = _FIELD_RE.sub("_", label.strip()).strip("_").lower()
    return (cleaned or "field")[:60]


def _parse_fields(change_message: str | None) -> list[str]:
    raw = (change_message or "").strip()
    if not raw:
        return []
    if raw.startswith("["):
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            return []
        fields: list[str] = []
        if isinstance(payload, list):
            for item in payload:
                if not isinstance(item, dict):
                    continue
                changed = item.get("changed")
                if isinstance(changed, dict):
                    for label in changed.get("fields") or []:
                        if isinstance(label, str) and label.strip():
                            fields.append(label.strip())
        return fields
    # Free-text Django messages (often QR churn) — labels only, no payload.
    lower = raw.lower()
    if "qr" in lower:
        return ["qr_code"]
    return []


def _reason_for(flag: int, fields: list[str], change_message: str | None) -> str | None:
    if flag == _ADD:
        if fields == ["qr_code"]:
            return "QR code issued/replaced (legacy admin)"
        return None
    if flag == _DELETE:
        return "Deleted (legacy admin)"
    if fields:
        joined = ", ".join(fields)
        return ("Changed: " + joined)[:500]
    raw = (change_message or "").strip()
    if raw and not raw.startswith("["):
        if "qr" in raw.lower():
            return "QR code issued/replaced (legacy admin)"
        return "Changed (legacy admin)"
    return None


@dataclass(frozen=True)
class ResolvedEntity:
    entity_type: str
    entity_id: str
    centre_id: str | None
    mapped: bool


class EntityResolver:
    def __init__(self, legacy: sqlite3.Connection, target: sqlite3.Connection) -> None:
        self.legacy = legacy
        self.target = target
        self.default_centre_id = self._default_centre()
        self.centre_by_legacy = self._centres()
        self.user_by_legacy = self._users()
        self.actor_by_legacy_user = dict(self.user_by_legacy)
        self.sevadar_by_legacy = self._sevadars()
        self.sevadar_centre = {
            sid: cid
            for sid, cid in target.execute(
                "SELECT sd.id, sg.centre_id FROM sevadar sd JOIN sangat sg ON sg.id = sd.sangat_id"
            )
        }
        self.sangat_by_legacy = self._sangat()
        self.sangat_centre = {
            sid: cid for sid, cid in target.execute("SELECT id, centre_id FROM sangat")
        }
        self.attendance_by_legacy = self._attendance()
        self.attendance_centre = {
            aid: cid for aid, cid in target.execute("SELECT id, centre_id FROM sevadar_attendance")
        }
        self.seva_by_legacy = self._seva()
        self.seva_centre = {
            sid: self.sevadar_centre.get(sev)
            for sid, sev in target.execute("SELECT id, sevadar_id FROM seva")
        }
        self.sangat_att_by_legacy = self._sangat_attendance()
        self.sangat_att_centre = {
            aid: cid for aid, cid in target.execute("SELECT id, centre_id FROM sangat_attendance")
        }
        self.family_by_legacy = self._families()
        self.family_centre = {
            fid: cid for fid, cid in target.execute("SELECT id, centre_id FROM family")
        }
        self.event_by_legacy = self._events()
        self.event_centre = {
            eid: cid for eid, cid in target.execute("SELECT id, centre_id FROM event")
        }
        self.waitlist_by_legacy = self._waitlist()
        self.waitlist_centre = {
            wid: cid for wid, cid in target.execute("SELECT id, centre_id FROM waitlist_entry")
        }
        self.id_card_by_legacy = self._id_cards()
        self.id_card_centre = {
            cid: centre for cid, centre in target.execute("SELECT id, centre_id FROM id_card")
        }
        self.content_types = {
            row["id"]: f"{row['app_label']}.{row['model']}"
            for row in legacy.execute("SELECT id, app_label, model FROM django_content_type")
        }

    def _default_centre(self) -> str | None:
        row = self.target.execute(
            "SELECT id FROM centre "
            "WHERE code = 'SYD' OR name = 'Sydney' "
            "ORDER BY code = 'SYD' DESC LIMIT 1"
        ).fetchone()
        return row["id"] if row else None

    def _centres(self) -> dict[int, str]:
        name_to_id = {
            _norm_name(name): cid
            for cid, name in self.target.execute("SELECT id, name FROM centre")
        }
        out: dict[int, str] = {}
        for row in self.legacy.execute("SELECT centre_id, centre_name FROM configmgmt_centre"):
            hit = name_to_id.get(_norm_name(row["centre_name"]))
            if hit:
                out[int(row["centre_id"])] = hit
        return out

    def _users(self) -> dict[int, str]:
        by_name = {
            _norm_name(username): uid
            for username, uid in self.target.execute("SELECT username, id FROM user")
        }
        out: dict[int, str] = {}
        for row in self.legacy.execute("SELECT id, username FROM configmgmt_sotsuser"):
            hit = by_name.get(_norm_name(row["username"]))
            if hit:
                out[int(row["id"])] = hit
        return out

    def _sevadars(self) -> dict[int, str]:
        return {
            int(external_id): entity_uuid
            for external_id, entity_uuid in self.target.execute(
                "SELECT external_id, entity_uuid FROM external_identifier_alias "
                "WHERE identifier_type = 'LEGACY' AND entity_type = 'sevadar'"
            )
            if str(external_id).isdigit()
        }

    def _sangat(self) -> dict[int, str]:
        idx: dict[tuple[str, str, str], list[str]] = defaultdict(list)
        for row in self.target.execute("SELECT id, first_name, last_name, mobile FROM sangat"):
            idx[_person_key(row["first_name"], row["last_name"], row["mobile"])].append(row["id"])
        out: dict[int, str] = {}
        for row in self.legacy.execute(
            "SELECT id, first_name, last_name, mobile FROM sangat_person"
        ):
            hits = idx.get(_person_key(row["first_name"], row["last_name"], row["mobile"]), [])
            if len(hits) == 1:
                out[int(row["id"])] = hits[0]
        return out

    def _attendance(self) -> dict[int, str]:
        idx: dict[tuple[str, str], list[str]] = defaultdict(list)
        for row in self.target.execute(
            "SELECT id, sevadar_id, start_time, scheduled_time FROM sevadar_attendance "
            "WHERE source = 'LEGACY'"
        ):
            for ts in (row["start_time"], row["scheduled_time"]):
                if ts:
                    idx[(row["sevadar_id"], str(ts)[:19])].append(row["id"])
        unique = {key: ids[0] for key, ids in idx.items() if len(set(ids)) == 1}
        out: dict[int, str] = {}
        for row in self.legacy.execute(
            """
            SELECT a.id, a.start_time, a.scheduled_time, s.sevadar_id
            FROM attandancemgmt_attendance a
            JOIN sevamgmt_seva s ON s.id = a.seva_id
            """
        ):
            sevadar_uuid = self.sevadar_by_legacy.get(int(row["sevadar_id"]))
            if not sevadar_uuid:
                continue
            for ts in (row["start_time"], row["scheduled_time"]):
                if not ts:
                    continue
                hit = unique.get((sevadar_uuid, str(ts)[:19]))
                if hit:
                    out[int(row["id"])] = hit
                    break
        return out

    def _seva(self) -> dict[int, str]:
        area_leaf = {
            int(row["id"]): str(row["seva_sub_area"] or "")
            for row in self.legacy.execute(
                "SELECT id, seva_sub_area FROM sevamgmt_seva_area_detail"
            )
        }
        idx: dict[tuple[str, str, str, str], list[str]] = defaultdict(list)
        for row in self.target.execute(
            """
            SELECT sv.id, sv.sevadar_id, sv.start_date, sv.end_date, sa.name AS area_name
            FROM seva sv
            JOIN seva_area sa ON sa.id = sv.seva_area_id
            WHERE sv.deleted_at IS NULL
            """
        ):
            key = (
                row["sevadar_id"],
                str(row["start_date"] or ""),
                str(row["end_date"] or ""),
                str(row["area_name"] or ""),
            )
            idx[key].append(row["id"])
        unique = {key: ids[0] for key, ids in idx.items() if len(ids) == 1}
        out: dict[int, str] = {}
        for row in self.legacy.execute(
            "SELECT id, sevadar_id, start_date, end_date, assigned_team_id FROM sevamgmt_seva"
        ):
            sevadar_uuid = self.sevadar_by_legacy.get(int(row["sevadar_id"]))
            if not sevadar_uuid:
                continue
            leaf = area_leaf.get(int(row["assigned_team_id"] or 0), "")
            hit = unique.get(
                (
                    sevadar_uuid,
                    str(row["start_date"] or ""),
                    str(row["end_date"] or ""),
                    leaf,
                )
            )
            if hit:
                out[int(row["id"])] = hit
        return out

    def _sangat_attendance(self) -> dict[int, str]:
        by_centre_date = {
            (row["centre_id"], str(row["attendance_date"])): row["id"]
            for row in self.target.execute(
                "SELECT id, centre_id, attendance_date FROM sangat_attendance"
            )
        }
        event_centre = {
            int(row["id"]): int(row["centre_id"])
            for row in self.legacy.execute("SELECT id, centre_id FROM sevamgmt_event")
        }
        out: dict[int, str] = {}
        for row in self.legacy.execute(
            "SELECT id, event_id, event_date FROM attandancemgmt_sangat_attendance"
        ):
            legacy_centre = event_centre.get(int(row["event_id"]))
            centre_uuid = self.centre_by_legacy.get(legacy_centre) if legacy_centre else None
            if not centre_uuid:
                continue
            hit = by_centre_date.get((centre_uuid, str(row["event_date"])))
            if hit:
                out[int(row["id"])] = hit
        return out

    def _families(self) -> dict[str, str]:
        member_to_fams: dict[str, set[str]] = defaultdict(set)
        for family_id, sangat_id in self.target.execute(
            "SELECT family_id, sangat_id FROM family_sangat"
        ):
            member_to_fams[sangat_id].add(family_id)

        legacy_members: dict[str, set[str]] = defaultdict(set)
        for row in self.legacy.execute(
            "SELECT family_id, sangat_member_id FROM sangat_family_member"
        ):
            sangat_uuid = self.sangat_by_legacy.get(int(row["sangat_member_id"]))
            if sangat_uuid:
                legacy_members[str(row["family_id"])].add(sangat_uuid)

        out: dict[str, str] = {}
        for legacy_family_id, members in legacy_members.items():
            if not members:
                continue
            candidates: set[str] | None = None
            for member in members:
                families = member_to_fams.get(member, set())
                candidates = families if candidates is None else candidates & families
            if candidates and len(candidates) == 1:
                out[legacy_family_id] = next(iter(candidates))
            elif len(members) == 1:
                families = member_to_fams.get(next(iter(members)), set())
                if len(families) == 1:
                    out[legacy_family_id] = next(iter(families))
        return out

    def _events(self) -> dict[int, str]:
        idx: dict[tuple[str, str, str, str], list[str]] = defaultdict(list)
        for row in self.target.execute(
            "SELECT id, centre_id, name, start_date, end_date FROM event"
        ):
            idx[
                (
                    row["centre_id"],
                    _norm_name(row["name"]),
                    str(row["start_date"] or ""),
                    str(row["end_date"] or ""),
                )
            ].append(row["id"])
        out: dict[int, str] = {}
        for row in self.legacy.execute(
            "SELECT id, centre_id, name, start_date, end_date FROM sevamgmt_event"
        ):
            centre_uuid = self.centre_by_legacy.get(int(row["centre_id"]))
            if not centre_uuid:
                continue
            hits = idx.get(
                (
                    centre_uuid,
                    _norm_name(row["name"]),
                    str(row["start_date"] or ""),
                    str(row["end_date"] or ""),
                ),
                [],
            )
            if len(hits) == 1:
                out[int(row["id"])] = hits[0]
        return out

    def _waitlist(self) -> dict[int, str]:
        by_sangat = {
            row["sangat_id"]: row["id"]
            for row in self.target.execute(
                "SELECT id, sangat_id FROM waitlist_entry WHERE deleted_at IS NULL"
            )
        }
        sevadar_sangat = {
            row["id"]: row["sangat_id"]
            for row in self.target.execute("SELECT id, sangat_id FROM sevadar")
        }
        out: dict[int, str] = {}
        for row in self.legacy.execute("SELECT id, sevadar_id FROM sevamgmt_waitlist"):
            sevadar_uuid = self.sevadar_by_legacy.get(int(row["sevadar_id"]))
            if not sevadar_uuid:
                continue
            sangat_id = sevadar_sangat.get(sevadar_uuid)
            hit = by_sangat.get(sangat_id) if sangat_id else None
            if hit:
                out[int(row["id"])] = hit
        return out

    def _id_cards(self) -> dict[int, str]:
        by_sevadar: dict[str, list[str]] = defaultdict(list)
        for card_id, sevadar_id in self.target.execute("SELECT id, sevadar_id FROM id_card"):
            by_sevadar[sevadar_id].append(card_id)
        out: dict[int, str] = {}
        for row in self.legacy.execute("SELECT id, sevadar_id FROM sevamgmt_sevadar_idcard"):
            sevadar_uuid = self.sevadar_by_legacy.get(int(row["sevadar_id"]))
            if not sevadar_uuid:
                continue
            hits = by_sevadar.get(sevadar_uuid, [])
            if len(hits) == 1:
                out[int(row["id"])] = hits[0]
        return out

    def resolve(self, content_type_id: int | None, object_id: str | None) -> ResolvedEntity:
        model = (
            self.content_types.get(int(content_type_id)) if content_type_id is not None else None
        )
        spec = _TYPE_SPEC.get(model or "")
        entity_type = spec[0] if spec else _UNMAPPED_ENTITY
        oid = str(object_id or "").strip()
        mapped_id: str | None = None
        centre_id: str | None = None

        if model == "attandancemgmt.attendance" and oid.isdigit():
            mapped_id = self.attendance_by_legacy.get(int(oid))
            centre_id = self.attendance_centre.get(mapped_id) if mapped_id else None
        elif model == "attandancemgmt.sangat_attendance" and oid.isdigit():
            mapped_id = self.sangat_att_by_legacy.get(int(oid))
            centre_id = self.sangat_att_centre.get(mapped_id) if mapped_id else None
        elif model == "sevamgmt.sevadar" and oid.isdigit():
            mapped_id = self.sevadar_by_legacy.get(int(oid))
            centre_id = self.sevadar_centre.get(mapped_id) if mapped_id else None
        elif model == "sangat.person" and oid.isdigit():
            mapped_id = self.sangat_by_legacy.get(int(oid))
            centre_id = self.sangat_centre.get(mapped_id) if mapped_id else None
        elif model == "sevamgmt.seva" and oid.isdigit():
            mapped_id = self.seva_by_legacy.get(int(oid))
            centre_id = self.seva_centre.get(mapped_id) if mapped_id else None
        elif model == "sangat.family":
            mapped_id = self.family_by_legacy.get(oid)
            centre_id = self.family_centre.get(mapped_id) if mapped_id else None
        elif model == "configmgmt.sotsuser" and oid.isdigit():
            mapped_id = self.user_by_legacy.get(int(oid))
            centre_id = self.default_centre_id
        elif model == "configmgmt.centre" and oid.isdigit():
            mapped_id = self.centre_by_legacy.get(int(oid))
            centre_id = mapped_id
        elif model == "sevamgmt.event" and oid.isdigit():
            mapped_id = self.event_by_legacy.get(int(oid))
            centre_id = self.event_centre.get(mapped_id) if mapped_id else None
        elif model == "sevamgmt.waitlist" and oid.isdigit():
            mapped_id = self.waitlist_by_legacy.get(int(oid))
            centre_id = self.waitlist_centre.get(mapped_id) if mapped_id else None
        elif model == "sevamgmt.sevadar_idcard" and oid.isdigit():
            mapped_id = self.id_card_by_legacy.get(int(oid))
            centre_id = self.id_card_centre.get(mapped_id) if mapped_id else None

        if mapped_id:
            return ResolvedEntity(entity_type, mapped_id, centre_id or self.default_centre_id, True)

        # Unattached legacy tier — stable synthetic id, no false link.
        synthetic = _uuid5(f"django_admin_log:unmapped:{model or 'unknown'}:{oid or 'none'}")
        return ResolvedEntity(_UNMAPPED_ENTITY, synthetic, self.default_centre_id, False)

    def action_for(self, content_type_id: int | None, flag: int) -> str:
        model = (
            self.content_types.get(int(content_type_id)) if content_type_id is not None else None
        )
        spec = _TYPE_SPEC.get(model or "")
        if not spec:
            if flag == _ADD:
                return "legacy.import.create"
            if flag == _DELETE:
                return "legacy.import.delete"
            return "legacy.import.change"
        _, create, change, delete = spec
        if flag == _ADD:
            return create[:40]
        if flag == _DELETE:
            return delete[:40]
        return change[:40]


def run(*, legacy_db: Path, target_db: Path, apply: bool) -> int:
    legacy = _connect(legacy_db, readonly=True)
    target = _connect(target_db, readonly=not apply)
    try:
        print("Building entity maps…", flush=True)
        resolver = EntityResolver(legacy, target)
        existing = {
            row[0]
            for row in target.execute(
                "SELECT correlation_id FROM audit_log WHERE correlation_id LIKE ?",
                (_CORR_PREFIX + "%",),
            )
        }
        rows = legacy.execute(
            """
            SELECT id, action_time, object_id, change_message, content_type_id, user_id, action_flag
            FROM django_admin_log
            ORDER BY id
            """
        ).fetchall()

        by_model_mapped: Counter[str] = Counter()
        by_model_unmapped: Counter[str] = Counter()
        insert_rows: list[tuple[Any, ...]] = []
        skipped = 0
        actor_missing = 0

        for row in rows:
            corr = f"{_CORR_PREFIX}{row['id']}"
            if corr in existing:
                skipped += 1
                continue
            model = resolver.content_types.get(int(row["content_type_id"] or -1), "unknown")
            resolved = resolver.resolve(row["content_type_id"], row["object_id"])
            if resolved.mapped:
                by_model_mapped[model] += 1
            else:
                by_model_unmapped[model] += 1

            actor = None
            if row["user_id"] is not None:
                actor = resolver.actor_by_legacy_user.get(int(row["user_id"]))
            if actor is None:
                actor_missing += 1

            fields = _parse_fields(row["change_message"])
            reason = _reason_for(int(row["action_flag"]), fields, row["change_message"])
            field = _snake_field(fields[0]) if len(fields) == 1 else None
            action_time = str(row["action_time"])
            insert_rows.append(
                (
                    _uuid5(f"django_admin_log:id:{row['id']}"),
                    resolved.entity_type,
                    resolved.entity_id,
                    resolver.action_for(row["content_type_id"], int(row["action_flag"])),
                    field,
                    None,  # old_value — Django never stored diffs
                    None,  # new_value
                    resolved.centre_id,
                    actor,
                    action_time,
                    actor,
                    action_time,
                    "SYSTEM_IMPORT",
                    "MIGRATION",
                    1,
                    corr,
                    reason,
                    None,
                    "default-v1",
                )
            )

        mapped_total = sum(by_model_mapped.values())
        unmapped_total = sum(by_model_unmapped.values())
        print(
            f"Source rows: {len(rows)} | already present: {skipped} | "
            f"to insert: {len(insert_rows)} | "
            f"entity mapped: {mapped_total} | entity unmapped: {unmapped_total} | "
            f"actor missing: {actor_missing}",
            flush=True,
        )
        print("\nMapped by content type:", flush=True)
        for model, count in by_model_mapped.most_common():
            print(f"  {model}: {count}", flush=True)
        print("\nUnmapped by content type:", flush=True)
        for model, count in by_model_unmapped.most_common():
            print(f"  {model}: {count}", flush=True)

        if not apply:
            print("\nDry-run only. Re-run with --apply to insert.", flush=True)
            return 0

        print("\nInserting…", flush=True)
        target.execute("PRAGMA foreign_keys = ON")
        target.executemany(
            """
            INSERT INTO audit_log (
                id, entity_type, entity_id, action, field, old_value, new_value,
                centre_id, created_by, created_at, updated_by, updated_at,
                event_class, source, schema_version, correlation_id, reason,
                subject_version, redaction_policy
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            insert_rows,
        )
        target.commit()
        stored = target.execute(
            "SELECT COUNT(*) FROM audit_log WHERE correlation_id LIKE ?",
            (_CORR_PREFIX + "%",),
        ).fetchone()[0]
        print(
            f"Done. audit_log rows with {_CORR_PREFIX}* correlation_id: {stored}",
            flush=True,
        )
        print(
            f"SUMMARY mapped={mapped_total} unmapped={unmapped_total} "
            f"inserted={len(insert_rows)} skipped_existing={skipped}",
            flush=True,
        )
        return 0
    finally:
        legacy.close()
        target.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--legacy-db", type=Path, required=True)
    parser.add_argument("--target-db", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    if not args.legacy_db.is_file():
        print(f"Legacy DB not found: {args.legacy_db}", file=sys.stderr)
        return 2
    if not args.target_db.is_file():
        print(f"Target DB not found: {args.target_db}", file=sys.stderr)
        return 2
    return run(legacy_db=args.legacy_db, target_db=args.target_db, apply=args.apply)


if __name__ == "__main__":
    raise SystemExit(main())
