"""Permanent person deletion contract tests."""

from __future__ import annotations

import json
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import text
from sqlmodel import Session, select

from app.models.attendance import SevadarAttendance
from app.models.attendance_review import AttendanceReviewEntry
from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.comms import CommsAudience, CommsListEntry
from app.models.duplicate_review import DuplicateReview
from app.models.family import Family, FamilySangat
from app.models.file import File
from app.models.person_deletion import DeletionOperation, DeletionOperationStatus, DeletionType
from app.models.role_enum import Role as RoleEnum
from app.models.sangat import GenderEnum, Sangat
from app.models.seva import Seva
from app.models.seva_area import Event, EventType, SevaArea
from app.models.sevadar import Language, Sevadar, SevadarLanguage, SevadarStatus
from app.models.user import Role as RoleModel
from app.models.user import User, UserCentreRole
from app.models.waitlist import WaitlistEntry, WaitlistType
from app.services.person_deletion import (
    _duplicate_review,
    _scrub_card_batch_snapshots,
    commit_person_deletion,
    preflight_person_deletion,
    retry_person_deletion_purge,
    stage_person_files,
)
from app.services.sangat_identity import DuplicateCandidate

pytestmark = pytest.mark.integration


def test_cross_centre_contact_only_match_does_not_require_national_review(
    migrated_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_centre = Centre(name="Source Centre", code="SOURCE")
    other_centre = Centre(name="Other Centre", code="OTHER")
    sangat = Sangat(
        centre_id=source_centre.id,
        first_name="Source",
        last_name="Person",
        mobile="0412345678",
        gender=GenderEnum.FEMALE,
    )
    sevadar = Sevadar(sangat_id=sangat.id, email="source@example.com")
    migrated_session.add_all([source_centre, other_centre, sangat, sevadar])
    migrated_session.flush()
    candidate = DuplicateCandidate(
        candidate_id="other-person",
        first_name="Different",
        last_name="Name",
        mobile="0412345678",
        email="source@example.com",
        score=90,
        reasons=("mobile_exact", "email_exact"),
        centre_id=other_centre.id,
    )
    monkeypatch.setattr(
        "app.services.person_deletion.find_duplicate_candidates",
        lambda *args, **kwargs: [candidate],
    )

    review = _duplicate_review(
        migrated_session,
        DeletionType.SEVADAR,
        sevadar.id,
        source_centre.id,
    )

    assert review is None
    assert migrated_session.exec(select(DuplicateReview)).all() == []


def test_cross_centre_name_and_contact_match_requires_national_review(
    migrated_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_centre = Centre(name="Source Centre", code="SOURCE")
    other_centre = Centre(name="Other Centre", code="OTHER")
    sangat = Sangat(
        centre_id=source_centre.id,
        first_name="Source",
        last_name="Person",
        mobile="0412345678",
        gender=GenderEnum.FEMALE,
    )
    sevadar = Sevadar(sangat_id=sangat.id, email="source@example.com")
    migrated_session.add_all([source_centre, other_centre, sangat, sevadar])
    migrated_session.flush()
    candidate = DuplicateCandidate(
        candidate_id="other-person",
        first_name="Source",
        last_name="Person",
        mobile="0412345678",
        email="source@example.com",
        score=90,
        reasons=("name_exact", "mobile_exact"),
        centre_id=other_centre.id,
    )
    monkeypatch.setattr(
        "app.services.person_deletion.find_duplicate_candidates",
        lambda *args, **kwargs: [candidate],
    )

    review = _duplicate_review(
        migrated_session,
        DeletionType.SEVADAR,
        sevadar.id,
        source_centre.id,
    )

    assert review is not None
    assert review.action == "PERSON_DELETE_REVIEW_REQUIRED"


class _Storage:
    def __init__(self) -> None:
        self.blobs: dict[str, bytes] = {}
        self.fail_stage = True
        self.fail_restore = True

    def exists(self, key: str) -> bool:
        return key in self.blobs

    def move(self, source: str, destination: str) -> None:
        if self.fail_stage and source.startswith("source/"):
            self.blobs[destination] = self.blobs.pop(source)
            raise OSError("stage failed")
        if self.fail_restore and source.startswith("__deletion_staging/"):
            raise OSError("restore failed")
        self.blobs[destination] = self.blobs.pop(source)

    def delete(self, key: str) -> None:
        self.blobs.pop(key, None)


def test_sevadar_delete_retains_sangat_family_and_waitlist(migrated_session: Session):
    role = migrated_session.exec(
        select(RoleModel).where(RoleModel.name == RoleEnum.NATIONAL_ADMIN.value)
    ).one()
    migrated_session.add(UserCentreRole(user_id="actor-1", role_id=role.id, centre_id=None))
    centre = Centre(name="Test Centre", code="TST")
    migrated_session.add(User(id="actor-1", username="actor-1"))
    migrated_session.add(centre)
    migrated_session.flush()
    sangat = Sangat(
        centre_id=centre.id,
        first_name="Test",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    family = Family(centre_id=centre.id, suburb="Test suburb")
    waitlist_type = WaitlistType(code="TEST", name="Test waitlist", centre_id=centre.id)
    migrated_session.add_all([sangat, family, waitlist_type])
    migrated_session.flush()
    sevadar = Sevadar(sangat_id=sangat.id)
    family_link = FamilySangat(family_id=family.id, sangat_id=sangat.id)
    waitlist = WaitlistEntry(
        sangat_id=sangat.id,
        waitlist_type_id=waitlist_type.id,
        centre_id=centre.id,
        original_waitlisted_at=date(2026, 1, 1),
    )
    migrated_session.add_all([sevadar, family_link, waitlist])
    migrated_session.commit()
    sevadar_id = sevadar.id

    preflight = preflight_person_deletion(
        migrated_session, DeletionType.SEVADAR, sevadar_id, "actor-1"
    )

    assert preflight.subject_type == DeletionType.SEVADAR
    assert preflight.counts["waitlist"] == 1
    assert "WAITLIST" in preflight.required_confirmations
    stage_person_files(migrated_session, DeletionType.SEVADAR, sevadar_id, "operation-1")
    commit_person_deletion(migrated_session, preflight, "operation-1")

    assert migrated_session.get(Sevadar, sevadar_id) is None
    assert migrated_session.get(Sangat, sangat.id) is not None
    assert migrated_session.get(Family, family.id) is not None
    assert migrated_session.get(WaitlistEntry, waitlist.id) is not None


def test_sevadar_delete_removes_their_comms_entries_and_keeps_numbers(migrated_session: Session):
    role = migrated_session.exec(
        select(RoleModel).where(RoleModel.name == RoleEnum.NATIONAL_ADMIN.value)
    ).one()
    centre = Centre(name="Comms Centre", code="COMMS")
    event_type = EventType(code="COMMS-EVENT", name="Comms event")
    migrated_session.add_all(
        [
            centre,
            event_type,
            User(id="actor-1", username="actor-1"),
            UserCentreRole(user_id="actor-1", role_id=role.id, centre_id=None),
        ]
    )
    migrated_session.flush()
    category = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event_type.id,
        name="Comms category",
        code="COMMS.CAT",
        depth=0,
    )
    migrated_session.add(category)
    migrated_session.flush()
    team = SevaArea(
        parent_centre_id=centre.id,
        parent_id=category.id,
        event_type_id=event_type.id,
        name="Comms team",
        code="COMMS.CAT.TEAM",
        depth=1,
    )
    erased_person = Sangat(centre_id=centre.id, first_name="Erased", last_name="Person")
    other_person = Sangat(centre_id=centre.id, first_name="Other", last_name="Person")
    migrated_session.add_all([team, erased_person, other_person])
    migrated_session.flush()
    erased = Sevadar(sangat_id=erased_person.id)
    other = Sevadar(sangat_id=other_person.id)
    audience = CommsAudience(
        centre_id=centre.id,
        name="Pool list",
        purpose="POOL_COMMUNITY",
        category_area_id=category.id,
        team_area_id=team.id,
        membership_mode="ONLY_SELECTED_IN_CATEGORY",
    )
    migrated_session.add_all([erased, other, audience])
    migrated_session.flush()

    def entry(**values: str) -> CommsListEntry:
        return CommsListEntry(audience_id=audience.id, reason="Test reason", **values)

    erased_entry = entry(list_kind="INCLUDE", target_kind="SEVADAR", sevadar_id=erased.id)
    other_entry = entry(list_kind="INCLUDE", target_kind="SEVADAR", sevadar_id=other.id)
    number_entry = entry(list_kind="EXCLUDE", target_kind="NUMBER", phone_e164="+61412000001")
    migrated_session.add_all([erased_entry, other_entry, number_entry])
    migrated_session.flush()
    migrated_session.add_all(
        [
            AuditLog(entity_type="comms_list_entry", entity_id=erased_entry.id, action="add"),
            AuditLog(entity_type="comms_list_entry", entity_id=number_entry.id, action="add"),
        ]
    )
    migrated_session.commit()
    erased_id = erased.id
    erased_entry_id, other_entry_id, number_entry_id = (
        erased_entry.id,
        other_entry.id,
        number_entry.id,
    )

    preflight = preflight_person_deletion(
        migrated_session, DeletionType.SEVADAR, erased_id, "actor-1"
    )
    assert not preflight.blockers
    assert preflight.counts["comms_list_entries"] == 1
    stage_person_files(migrated_session, DeletionType.SEVADAR, erased_id, "operation-comms")
    commit_person_deletion(migrated_session, preflight, "operation-comms")

    assert migrated_session.get(Sevadar, erased_id) is None
    assert migrated_session.get(CommsListEntry, erased_entry_id) is None
    assert migrated_session.get(CommsListEntry, other_entry_id) is not None
    # An opted-out number must keep blocking after the person is erased.
    assert migrated_session.get(CommsListEntry, number_entry_id) is not None
    remaining_audits = migrated_session.exec(
        select(AuditLog.entity_id).where(AuditLog.entity_type == "comms_list_entry")
    ).all()
    assert remaining_audits == [number_entry_id]


def _review_entry(
    sevadar: Sevadar, centre: Centre, *, status: str, attendance_id: str | None = None
) -> AttendanceReviewEntry:
    when = datetime(2026, 10, 1, 1, tzinfo=timezone.utc)
    return AttendanceReviewEntry(
        centre_id=centre.id,
        sevadar_id=sevadar.id,
        start_time=when,
        event_time=when,
        business_day=date(2026, 10, 1),
        reason="Late entry",
        days_back=40,
        limit_days=10,
        back_dated=True,
        over_daily_cap=False,
        daily_count=0,
        daily_cap=10,
        route="DIRECT" if attendance_id else "QUEUED",
        status=status,
        requested_by="actor-1",
        attendance_id=attendance_id,
    )


def test_sevadar_delete_removes_their_attendance_review_entries(migrated_session: Session):
    role = migrated_session.exec(
        select(RoleModel).where(RoleModel.name == RoleEnum.NATIONAL_ADMIN.value)
    ).one()
    centre = Centre(name="Review Centre", code="REVIEW")
    migrated_session.add_all(
        [
            centre,
            User(id="actor-1", username="actor-1"),
            UserCentreRole(user_id="actor-1", role_id=role.id, centre_id=None),
        ]
    )
    migrated_session.flush()
    person = Sangat(centre_id=centre.id, first_name="Late", last_name="Entry")
    migrated_session.add(person)
    migrated_session.flush()
    sevadar = Sevadar(sangat_id=person.id)
    migrated_session.add(sevadar)
    migrated_session.flush()
    row = SevadarAttendance(
        sevadar_id=sevadar.id,
        centre_id=centre.id,
        business_day=date(2026, 10, 1),
        back_dated=True,
    )
    migrated_session.add(row)
    migrated_session.flush()
    approved = _review_entry(sevadar, centre, status="APPROVED", attendance_id=row.id)
    pending = _review_entry(sevadar, centre, status="PENDING")
    migrated_session.add_all([approved, pending])
    migrated_session.flush()
    migrated_session.add(
        AuditLog(entity_type="attendance_review_entry", entity_id=pending.id, action="submit")
    )
    migrated_session.commit()
    sevadar_id, entry_ids = sevadar.id, [approved.id, pending.id]

    preflight = preflight_person_deletion(
        migrated_session, DeletionType.SEVADAR, sevadar_id, "actor-1"
    )
    assert not preflight.blockers
    stage_person_files(migrated_session, DeletionType.SEVADAR, sevadar_id, "operation-review")
    commit_person_deletion(migrated_session, preflight, "operation-review")

    assert migrated_session.get(Sevadar, sevadar_id) is None
    assert all(migrated_session.get(AttendanceReviewEntry, i) is None for i in entry_ids)
    assert (
        migrated_session.exec(
            select(AuditLog).where(AuditLog.entity_type == "attendance_review_entry")
        ).all()
        == []
    )


def test_sangat_delete_blocks_active_seva(migrated_session: Session):
    centre = Centre(name="Seva Centre", code="SEVA")
    event_type = EventType(code="SEVA-EVENT", name="Seva event")
    migrated_session.add_all([centre, event_type])
    migrated_session.flush()
    area = SevaArea(
        parent_centre_id=centre.id,
        event_type_id=event_type.id,
        name="Seva area",
        code="SEVA.AREA",
        depth=2,
    )
    event = Event(
        centre_id=centre.id,
        event_type_id=event_type.id,
        name="Active event",
        is_active=True,
    )
    sangat = Sangat(
        centre_id=centre.id,
        first_name="Active",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    migrated_session.add_all([area, event, sangat])
    migrated_session.flush()
    sevadar = Sevadar(sangat_id=sangat.id, status=SevadarStatus.ACTIVE)
    migrated_session.add(sevadar)
    migrated_session.flush()
    migrated_session.add(
        Seva(
            sevadar_id=sevadar.id,
            event_id=event.id,
            seva_area_id=area.id,
        )
    )
    migrated_session.commit()

    preflight = preflight_person_deletion(
        migrated_session, DeletionType.SANGAT, sangat.id, "actor-1"
    )
    assert any(item.code == "ACTIVE_SEVA" for item in preflight.blockers)
    assert "ACTIVE_SEVADAR" in preflight.required_confirmations


def test_sangat_delete_removes_owned_graph(migrated_session: Session):
    centre = Centre(name="Owned Centre", code="OWNED")
    role = migrated_session.exec(
        select(RoleModel).where(RoleModel.name == RoleEnum.NATIONAL_ADMIN.value)
    ).one()
    migrated_session.add_all(
        [
            centre,
            User(id="actor-1", username="actor-1"),
            UserCentreRole(user_id="actor-1", role_id=role.id, centre_id=None),
        ]
    )
    migrated_session.flush()
    sangat = Sangat(
        centre_id=centre.id,
        first_name="Owned",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    family = Family(centre_id=centre.id)
    waitlist_type = WaitlistType(code="OWNED", name="Owned waitlist", centre_id=centre.id)
    migrated_session.add_all([sangat, family, waitlist_type])
    migrated_session.flush()
    sevadar = Sevadar(sangat_id=sangat.id)
    family_link = FamilySangat(family_id=family.id, sangat_id=sangat.id)
    waitlist = WaitlistEntry(
        sangat_id=sangat.id,
        waitlist_type_id=waitlist_type.id,
        centre_id=centre.id,
        original_waitlisted_at=date(2026, 1, 1),
    )
    migrated_session.add_all([sevadar, family_link, waitlist])
    sangat_id, sevadar_id, family_id = sangat.id, sevadar.id, family.id
    family_link_id, waitlist_id = family_link.id, waitlist.id
    migrated_session.commit()

    preflight = preflight_person_deletion(
        migrated_session, DeletionType.SANGAT, sangat_id, "actor-1"
    )
    assert not preflight.blockers
    stage_person_files(migrated_session, DeletionType.SANGAT, sangat_id, "operation-owned")
    commit_person_deletion(migrated_session, preflight, "operation-owned")

    assert migrated_session.get(Sangat, sangat_id) is None
    assert migrated_session.get(Sevadar, sevadar_id) is None
    assert migrated_session.get(Family, family_id) is None
    assert migrated_session.get(FamilySangat, family_link_id) is None
    assert migrated_session.get(WaitlistEntry, waitlist_id) is None

    operation = migrated_session.get(DeletionOperation, "operation-owned")
    event = migrated_session.exec(
        select(AuditLog).where(
            AuditLog.entity_id == "operation-owned",
            AuditLog.action == "person.delete",
        )
    ).one()
    assert operation is not None
    assert operation.staged_keys == []
    assert event.new_value is not None
    assert "SANGAT" in event.new_value
    assert "Owned" not in event.new_value
    for identifier in (sangat_id, sevadar_id, family_id, family_link_id, waitlist_id):
        assert identifier not in event.new_value


def test_staging_failure_is_durable_and_retryable(migrated_session: Session, monkeypatch) -> None:
    centre = Centre(name="Storage Centre", code="STOR")
    role = migrated_session.exec(
        select(RoleModel).where(RoleModel.name == RoleEnum.NATIONAL_ADMIN.value)
    ).one()
    actor = User(id="storage-actor", username="storage-actor")
    migrated_session.add_all([centre, actor])
    migrated_session.flush()
    migrated_session.add(UserCentreRole(user_id=actor.id, role_id=role.id, centre_id=None))
    sangat = Sangat(
        centre_id=centre.id,
        first_name="Storage",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    migrated_session.add(sangat)
    migrated_session.flush()
    sevadar = Sevadar(sangat_id=sangat.id)
    file = File(
        entity_type="sevadar",
        entity_id=sevadar.id,
        document_type="profile_photo",
        storage_key="source/storage-photo.jpg",
        content_type="image/jpeg",
        size_bytes=3,
    )
    migrated_session.add_all([sevadar, file])
    migrated_session.commit()

    storage = _Storage()
    storage.blobs[file.storage_key] = b"jpg"
    monkeypatch.setattr("app.services.person_deletion.get_storage", lambda: storage)
    with pytest.raises(RuntimeError, match="physical storage operation failed"):
        stage_person_files(migrated_session, DeletionType.SEVADAR, sevadar.id, "operation-storage")

    operation = migrated_session.get(DeletionOperation, "operation-storage")
    assert operation is not None
    assert operation.status is DeletionOperationStatus.STAGED
    assert operation.last_error == "staged file restoration failed"
    assert all(sevadar.id not in key for key in operation.staged_keys)

    storage.fail_stage = False
    storage.fail_restore = False
    retry_person_deletion_purge("operation-storage", actor.id, migrated_session)
    assert migrated_session.get(DeletionOperation, "operation-storage") is None
    assert storage.blobs[file.storage_key] == b"jpg"


def test_preflight_audit_count_includes_owned_file_rows(migrated_session: Session) -> None:
    centre = Centre(name="Audit Centre", code="AUDIT")
    migrated_session.add(centre)
    migrated_session.flush()
    sangat = Sangat(
        centre_id=centre.id,
        first_name="Audit",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    migrated_session.add(sangat)
    migrated_session.flush()
    sevadar = Sevadar(sangat_id=sangat.id)
    file = File(
        entity_type="sevadar",
        entity_id=sevadar.id,
        document_type="profile_photo",
        storage_key="source/audit-photo.jpg",
        content_type="image/jpeg",
        size_bytes=3,
    )
    migrated_session.add_all([sevadar, file])
    migrated_session.flush()
    migrated_session.add(AuditLog(entity_type="file", entity_id=file.id, action="file.update"))
    migrated_session.commit()

    preflight = preflight_person_deletion(
        migrated_session, DeletionType.SEVADAR, sevadar.id, "actor-1"
    )

    audit_group = next(group for group in preflight.groups if group.key == "audit_rows")
    assert audit_group.count == 1
    assert audit_group.details[0]["id"]


def test_preflight_details_show_names_not_foreign_key_ids(migrated_session: Session) -> None:
    centre = Centre(name="Label Centre", code="LABEL")
    language = Language(code="xx-label", name="Label Language")
    migrated_session.add_all([centre, language])
    migrated_session.flush()
    sangat = Sangat(
        centre_id=centre.id,
        first_name="Label",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    migrated_session.add(sangat)
    migrated_session.flush()
    sevadar = Sevadar(sangat_id=sangat.id)
    migrated_session.add(sevadar)
    migrated_session.flush()
    migrated_session.add(SevadarLanguage(sevadar_id=sevadar.id, language_id=language.id))
    migrated_session.commit()

    preflight = preflight_person_deletion(
        migrated_session, DeletionType.SEVADAR, sevadar.id, "actor-1"
    )

    languages = next(group for group in preflight.groups if group.key == "languages")
    assert languages.details[0]["language"] == "Label Language"
    assert "language_id" not in languages.details[0]


def test_scrubbed_card_batch_is_explicitly_invalidated(migrated_session: Session) -> None:
    centre = Centre(name="Batch Centre", code="BATCH")
    migrated_session.add(centre)
    migrated_session.flush()
    deleted_id = "deleted-sevadar"
    retained_id = "retained-sevadar"
    snapshot = {
        "selected_sevadar_ids": [deleted_id, retained_id],
        "excluded_missing_photo": [],
        "placeholder_sevadar_ids": [deleted_id],
    }
    now = datetime.now(timezone.utc)
    migrated_session.execute(
        text(
            "INSERT INTO id_card_batch "
            "(id, centre_id, batch_number, status, output_format, item_count, warning_count, "
            "selection_snapshot_hash, selection_snapshot, created_at, updated_at) "
            "VALUES (:id, :centre_id, :batch_number, :status, :output_format, :item_count, "
            ":warning_count, :hash, :snapshot, :created_at, :updated_at)"
        ),
        {
            "id": "batch-delete-test",
            "centre_id": centre.id,
            "batch_number": "B-1",
            "status": "OUTPUT_GENERATED",
            "output_format": "PAPER_PDF",
            "item_count": 2,
            "warning_count": 0,
            "hash": "stale",
            "snapshot": json.dumps(snapshot),
            "created_at": now,
            "updated_at": now,
        },
    )
    _scrub_card_batch_snapshots(migrated_session, {deleted_id})
    row = migrated_session.execute(
        text(
            "SELECT selection_snapshot, selection_snapshot_hash FROM id_card_batch WHERE id = :id"
        ),
        {"id": "batch-delete-test"},
    ).one()
    migrated_session.rollback()

    scrubbed = json.loads(row[0])
    assert scrubbed["selected_sevadar_ids"] == [retained_id]
    assert scrubbed["placeholder_sevadar_ids"] == []
    assert row[1] is None


def test_post_0118_file_and_waitlist_callers_use_live_people(
    migrated_session: Session,
) -> None:
    """Person-column query callers remain usable after the 0118 cutover."""
    from app.api.routes.waitlist import WaitlistEntryUpdate, update_waitlist_entry
    from app.services.auth import get_effective_access
    from app.services.files import clear_sevadar_photo

    role = migrated_session.exec(
        select(RoleModel).where(RoleModel.name == RoleEnum.NATIONAL_ADMIN.value)
    ).one()
    centre = Centre(name="Cutover Centre", code="CUTOVER")
    actor = User(id="cutover-actor", username="cutover-actor")
    sangat = Sangat(
        centre_id=centre.id,
        first_name="Cutover",
        last_name="Kaur",
        gender=GenderEnum.FEMALE,
    )
    migrated_session.add_all(
        [centre, actor, UserCentreRole(user_id=actor.id, role_id=role.id, centre_id=None), sangat]
    )
    migrated_session.flush()
    sevadar = Sevadar(sangat_id=sangat.id)
    waitlist_type = WaitlistType(code="CUTOVER", name="Cutover", centre_id=centre.id)
    migrated_session.add_all([sevadar, waitlist_type])
    migrated_session.flush()
    waitlist = WaitlistEntry(
        sangat_id=sangat.id,
        waitlist_type_id=waitlist_type.id,
        centre_id=centre.id,
        original_waitlisted_at=date(2026, 1, 1),
    )
    migrated_session.add(waitlist)
    migrated_session.commit()

    clear_sevadar_photo(
        migrated_session,
        sevadar.id,
        actor.id,
        require_expected_old=True,
        expected_old_id=None,
    )
    update_waitlist_entry(
        db=migrated_session,
        current_user=actor,
        access=get_effective_access(migrated_session, actor.id),
        entry_id=waitlist.id,
        body=WaitlistEntryUpdate(contact_preference="NO"),
    )
    migrated_session.commit()

    assert migrated_session.get(Sangat, sangat.id).contact_preference.value == "NO"


def test_0118_restores_and_0119_repairs_sqlite_triggers_through_downgrade(tmp_path) -> None:
    import os

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import event
    from sqlmodel import create_engine

    from app.core.sqlite import configure_sqlite_connection, engine_connect_args
    from app.tests.conftest import _run_migrations

    db_url = f"sqlite:///{tmp_path / 'person-deletion-0119.db'}"
    _run_migrations(db_url, "0118_person_deletion")
    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    trigger_names = {
        "trg_seva_scope_insert",
        "trg_seva_scope_update",
        "trg_event_seva_scope_update",
        "trg_sangat_seva_scope_update",
        "trg_sevadar_seva_scope_update",
        "trg_seva_area_seva_scope_update",
        "trg_sangat_updated_at",
        "trg_sevadar_updated_at",
        "trg_sevadar_updated_at_not_null",
    }
    # 0118 must create every trigger before this test removes them to prove
    # that 0119 repairs a database where they went missing.
    with engine.begin() as connection:
        after_0118 = {
            row[0]
            for row in connection.execute(
                text("SELECT name FROM sqlite_master WHERE type = 'trigger'")
            ).all()
        }
        assert trigger_names <= after_0118
        for name in trigger_names:
            connection.execute(text(f'DROP TRIGGER IF EXISTS "{name}"'))
    engine.dispose()

    _run_migrations(db_url)
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", db_url)
    previous_db_url = os.environ.get("DB_URL")
    os.environ["DB_URL"] = db_url
    try:
        command.downgrade(config, "0118_person_deletion")
    finally:
        if previous_db_url is None:
            os.environ.pop("DB_URL", None)
        else:
            os.environ["DB_URL"] = previous_db_url

    engine = create_engine(db_url, connect_args=engine_connect_args(db_url))
    event.listen(engine, "connect", configure_sqlite_connection)
    try:
        with engine.connect() as connection:
            restored = {
                row[0]
                for row in connection.execute(
                    text("SELECT name FROM sqlite_master WHERE type = 'trigger'")
                ).all()
            }
    finally:
        engine.dispose()
    assert trigger_names <= restored


def test_0119_mysql_refresh_restores_domain_triggers(monkeypatch) -> None:
    import importlib
    from types import SimpleNamespace

    migration = importlib.import_module("app.alembic.versions.0119_person_delete_triggers")
    trigger_module = importlib.import_module("app.alembic.versions.0101_sevadar_photo_pointer")
    audit_module = importlib.import_module("app.services.audit_append_only")
    event_module = importlib.import_module("app.alembic.versions.0072_domain_integrity")
    bind = SimpleNamespace(dialect=SimpleNamespace(name="mysql"))
    calls: list[str] = []
    monkeypatch.setattr(migration.op, "get_bind", lambda: bind)
    monkeypatch.setattr(
        trigger_module,
        "_restore_mysql_triggers",
        lambda connection: calls.append("domain"),
    )
    monkeypatch.setattr(
        audit_module,
        "drop_append_only_triggers",
        lambda connection: calls.append("audit-drop"),
    )
    monkeypatch.setattr(
        audit_module,
        "create_append_only_triggers",
        lambda connection: calls.append("audit-create"),
    )
    monkeypatch.setattr(
        event_module,
        "_drop_event_append_only_triggers",
        lambda: calls.append("event-drop"),
    )
    monkeypatch.setattr(
        event_module,
        "_create_event_append_only_triggers",
        lambda: calls.append("event-create"),
    )

    migration.upgrade()

    assert calls == [
        "domain",
        "audit-drop",
        "audit-create",
        "event-drop",
        "event-create",
    ]


def test_mysql_trigger_refresh_follows_person_deletion_migration() -> None:
    import importlib

    migration = importlib.import_module("app.alembic.versions.0119_person_delete_triggers")

    assert migration.down_revision == "0118_person_deletion"
    assert migration.revision == "0119_person_delete_triggers"


def _sevadar_with_card(session: Session, code: str, status: str) -> tuple[Centre, Sevadar]:
    from app.models.id_card import IdCard, IdCardStatus

    centre = Centre(name=f"{code} Centre", code=code)
    session.add(centre)
    session.flush()
    sangat = Sangat(
        centre_id=centre.id, first_name="Card", last_name="Kaur", gender=GenderEnum.FEMALE
    )
    session.add(sangat)
    session.flush()
    sevadar = Sevadar(sangat_id=sangat.id, card_id=f"3{code}")
    session.add(sevadar)
    session.flush()
    session.add(
        IdCard(
            centre_id=centre.id,
            sevadar_id=sevadar.id,
            status=IdCardStatus(status),
            issued_at=datetime.now(timezone.utc),
            active_key=sevadar.id,
        )
    )
    session.commit()
    return centre, sevadar


def test_card_details_show_the_sevadar_card_id(migrated_session: Session) -> None:
    _, sevadar = _sevadar_with_card(migrated_session, "SHOW", "PRINTED")

    preflight = preflight_person_deletion(
        migrated_session, DeletionType.SEVADAR, sevadar.id, "actor-1"
    )

    cards = next(group for group in preflight.groups if group.key == "id_cards")
    assert cards.details[0]["card_id"] == "3SHOW"
    assert "sevadar_id" not in cards.details[0]
    assert "card_code" not in cards.details[0]


def test_never_printed_card_does_not_block_deletion(migrated_session: Session) -> None:
    _, sevadar = _sevadar_with_card(migrated_session, "DRFT", "DRAFT")

    preflight = preflight_person_deletion(
        migrated_session, DeletionType.SEVADAR, sevadar.id, "actor-1"
    )

    assert "ID_CARDS" not in preflight.required_confirmations
    assert "PHYSICAL_CARD_NOT_RETURNED" not in {b.code for b in preflight.blockers}


def test_printed_card_keeps_deletion_rules(migrated_session: Session) -> None:
    _, sevadar = _sevadar_with_card(migrated_session, "PRNT", "PRINTED")

    preflight = preflight_person_deletion(
        migrated_session, DeletionType.SEVADAR, sevadar.id, "actor-1"
    )

    assert "ID_CARDS" in preflight.required_confirmations
    assert "PHYSICAL_CARD_NOT_RETURNED" in {b.code for b in preflight.blockers}


def _login_elevated(client, session: Session, username: str, password: str) -> str:
    from datetime import timedelta

    from app.core.time import utc_now
    from app.models.user import AuthSession
    from app.services.local_auth import SESSION_COOKIE_NAME, token_digest
    from app.services.mfa_totp import ASSURANCE_TOTP

    response = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    token = client.cookies.get(SESSION_COOKIE_NAME)
    row = session.exec(
        select(AuthSession).where(AuthSession.token_digest == token_digest(token))
    ).one()
    row.assurance_level = ASSURANCE_TOTP
    row.assurance_expires_at = utc_now() + timedelta(hours=1)
    session.add(row)
    session.commit()
    return response.json()["csrf_token"]


def _staged_operation(session: Session, operation_id: str, centre_id: str, actor_id: str) -> None:
    session.add(
        DeletionOperation(
            id=operation_id,
            status=DeletionOperationStatus.STAGED,
            deletion_type=DeletionType.SEVADAR,
            centre_id=centre_id,
            actor_id=actor_id,
        )
    )
    session.commit()


def test_all_centres_centre_admin_can_delete_person(migrated_client, migrated_session: Session):
    from app.services.local_auth import ensure_local_credential

    password = "valid passphrase 123"
    other = Centre(name="All Centres Other", code="ACOTHER")
    closed = Centre(name="All Centres Closed", code="ACCLOSED", is_active=False)
    admin = User(username="all-centres-admin")
    migrated_session.add_all([other, closed, admin])
    migrated_session.flush()
    ensure_local_credential(migrated_session, admin, password)
    role = migrated_session.exec(
        select(RoleModel).where(RoleModel.name == RoleEnum.CENTRE_ADMIN.value)
    ).one()
    migrated_session.add(
        UserCentreRole(user_id=admin.id, role_id=role.id, centre_id=None, all_centres=True)
    )
    sangat = Sangat(
        centre_id=other.id, first_name="All", last_name="Kaur", gender=GenderEnum.FEMALE
    )
    migrated_session.add(sangat)
    migrated_session.flush()
    sevadar = Sevadar(sangat_id=sangat.id)
    migrated_session.add(sevadar)
    migrated_session.commit()
    sevadar_id = sevadar.id
    csrf = _login_elevated(migrated_client, migrated_session, admin.username, password)
    url = f"/api/v1/person-deletion/sevadar/{sevadar_id}"

    preflight = migrated_client.get(url)
    assert preflight.status_code == 200, preflight.text
    body = {"confirmed": True, "confirmations": preflight.json()["required_confirmations"]}
    deleted = migrated_client.post(url, json=body, headers={"x-csrf-token": csrf})
    assert deleted.status_code == 200, deleted.text
    migrated_session.expire_all()
    assert migrated_session.get(Sevadar, sevadar_id) is None

    _staged_operation(migrated_session, "op-all-centres", other.id, admin.id)
    retry_person_deletion_purge("op-all-centres", admin.id, migrated_session)
    assert migrated_session.get(DeletionOperation, "op-all-centres") is None
    _staged_operation(migrated_session, "op-closed-centre", closed.id, admin.id)
    with pytest.raises(PermissionError):
        retry_person_deletion_purge("op-closed-centre", admin.id, migrated_session)
