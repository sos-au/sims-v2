"""Plain words for the activity log: labels for codes, and readable values.

The screen and the CSV both read these, so they always say the same thing.
The stored audit rows and the JSON export keep the codes.
"""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.services.audit_registry import ACTION_CATALOG
from app.services.card_messages import HANDOVER_LABELS, STATUS_LABELS
from app.services.code_labels import (
    ENUM_CODE,
    FIELD_VALUE_LABELS,
    KEEP_UPPER,
    is_code_field,
    sentence_from_code,
)
from app.services.display_time import (
    display_date,
    display_datetime,
    export_date,
    export_datetime,
)

CLASS_LABELS: dict[str, str] = {
    "DOMAIN_CHANGE": "Change to records",
    "CONFIG": "Setting change",
    "SECURITY_DECISION": "Security decision",
    "ACCESS_ACTIVITY": "Viewing or export",
    "SYSTEM_IMPORT": "System or import",
}

SOURCE_LABELS: dict[str, str] = {
    "UNKNOWN": "Not recorded",
    "API": "SIMS app",
    "IMPORT": "Import",
    "SYSTEM": "System",
    "MIGRATION": "Data migration",
    "SUPPORT": "Support",
}

NO_REFERENCE = "No reference recorded"
HIDDEN_VALUE = "Hidden for security"
INTERNAL_REFERENCE_TEXT = "Internal reference"

ENTITY_LABELS: dict[str, str] = {
    "allocation_report_export": "Allocation report export",
    "attendance_export": "Attendance export",
    "attendance_import_batch": "Attendance import",
    "attendance_import_record": "Attendance import row",
    "attendance_intake_record": "Attendance intake row",
    "attendance_register_export": "Attendance register export",
    "attendance_review_entry": "Attendance approval request",
    "audit_log_export": "Activity log export",
    "audit_log_query": "Activity log search",
    "auth_session": "Sign-in session",
    "bulk_selection": "Bulk selection",
    "centre": "Centre",
    "certificate_report_export": "Certificate report export",
    "certificate_type": "Certificate type",
    "check_in_rule": "Check-in rule",
    "comms_audience": "Comms audience",
    "comms_list_entry": "Comms list entry",
    "duplicate_review": "Duplicate review",
    "event": "Event",
    "family": "Family",
    "family_list_export": "Family list export",
    "file": "Protected file",
    "hosted_guest_profile": "Hosted guest",
    "id_card": "ID card",
    "id_card_batch": "ID card print batch",
    "induction_report_export": "Induction report export",
    "mfa_factor": "Two-step sign-in",
    "orphan": "Unknown record",
    "person_deletion": "Person deletion",
    "phone_tree_campaign": "Phone tree campaign",
    "qr_credential": "QR code",
    "report_export": "Report export",
    "role": "Role",
    "rotation_cycle": "Rotation cycle",
    "rotation_export": "Rotation export",
    "rotation_proposal": "Rotation proposal",
    "sangat": "Sangat member",
    "sangat_attendance": "Sangat attendance",
    "sangat_attendance_export": "Sangat attendance export",
    "sangat_list_export": "Sangat list export",
    "seva": "Seva",
    "seva_area": "Seva area",
    "seva_assignment_list_export": "Seva list export",
    "seva_demand": "Seva demand",
    "seva_report_export": "Seva report export",
    "custom_report_export": "Custom report export",
    "sevadar": "Sevadar",
    "sevadar_attendance": "Attendance",
    "sevadar_attendance_report_export": "Attendance report export",
    "sevadar_certificate": "Sevadar certificate",
    "sevadar_document": "Sevadar document",
    "sevadar_document_type": "Document type",
    "sevadar_list_export": "Sevadar list export",
    "sevadar_operational_placement": "Sevadar placement",
    "sevadar_profile_bulk_export": "Sevadar profile export",
    "sevadar_profile_export": "Sevadar profile export",
    "suburb": "Suburb",
    "system_setting": "System setting",
    "temporary_attendance_subject": "Temporary attendee",
    "temporary_card_assignment": "Temporary card",
    "temporary_subject_attendance": "Temporary attendance",
    "tour_cycle": "Tour cycle",
    "tour_eoi_source": "Tour EOI source",
    "tour_eoi_submission": "Tour EOI submission",
    "tour_eoi_sync": "Tour EOI sync",
    "tour_eoi_feed_settings": "Tour EOI feed settings",
    "user": "User",
    "waitlist_entry": "Waitlist entry",
    "waitlist_list_export": "Waitlist export",
}

# Record types offered in the screen's filter, in display order.
FILTER_ENTITY_TYPES: tuple[str, ...] = (
    "sevadar",
    "sangat",
    "family",
    "id_card",
    "qr_credential",
    "sevadar_attendance",
    "sangat_attendance",
    "waitlist_entry",
    "rotation_proposal",
    "rotation_cycle",
    "tour_cycle",
    "seva_demand",
    "seva",
    "seva_area",
    "centre",
    "certificate_type",
    "sevadar_document_type",
    "user",
    "role",
    "mfa_factor",
    "file",
    "event",
    "comms_audience",
    "audit_log_export",
)

ACTION_LABELS: dict[str, str] = {
    "user.password_reset": "Password reset",
    "user.password_reset.denied": "Password reset refused",
    "auth.password.rehash": "Password storage updated",
    "user.create": "User created",
    "user.create.system": "User created by the system",
    "user.activate": "User reactivated",
    "user.deactivate": "User deactivated",
    "user.status.denied": "User status change refused",
    "user.role_grant": "Role given to user",
    "user.role_grant.denied": "Role grant refused",
    "user.role_grant.system": "Role given by the system",
    "user.role_revoke": "Role taken from user",
    "user.role_revoke.denied": "Role removal refused",
    "user.role_revoke.system": "Role history corrected",
    "role.reconcile.system": "Role ownership corrected",
    "role.create": "Role created",
    "role.clone": "Role copied",
    "role.update": "Role changed",
    "role.archive": "Role archived",
    "user.credential_change": "Sign-in details changed",
    "sevadar.update": "Sevadar details changed",
    "sevadar.placement.create": "Sevadar placement added",
    "sevadar.placement.end": "Sevadar placement ended",
    "hosted.guest.import": "Hosted guest added",
    "hosted.guest.end": "Hosted guest visit ended",
    "temp.subject.create": "Temporary attendee added",
    "temp.card.issue": "Temporary card given",
    "temp.attendance.check_in": "Temporary attendee checked in",
    "temp.card.transition": "Temporary card status changed",
    "attendance.import.receive": "Attendance import received",
    "attendance.import.decision": "Attendance import decision recorded",
    "attendance.import.tag": "Attendance import likely contractor tag changed",
    "attendance.import.publish": "Attendance import row published",
    "attendance.import.purge": "Attendance import data deleted",
    "temp.subject.purge": "Temporary attendee data deleted",
    "temp.subject.redact": "Temporary attendee details hidden",
    "attendance.import.retention_reject": "Old attendance import row rejected",
    "attendance.bulk.preview": "Bulk attendance change previewed",
    "attendance.bulk.apply": "Bulk attendance change applied",
    "qr_credential.issue": "QR code issued",
    "qr_credential.restore": "Earlier QR code restored",
    "qr_credential.revoke": "QR code turned off",
    "qr_credential.expire": "QR code expired",
    "qr_credential.resolve": "QR code scanned",
    "qr_credential.preview": "QR code checked before check-in",
    "qr_credential.check_out": "QR code scanned for check-out",
    "qr_credential.resolve_rejected": "QR code scan refused",
    "file.read": "Protected file opened",
    "file.read.denied": "Protected file open refused",
    "file.read.failed": "Protected file could not be opened",
    "check_in_policy.upsert": "Check-in rules changed",
    "waitlist.status_update": "Waitlist status changed",
    "rotation.proposal_action": "Rotation action changed",
    "rotation.proposal_status": "Rotation proposal status changed",
    "rotation.proposal_delete": "Rotation proposal deleted",
    "rotation.proposal_bulk_status": "Rotation proposals changed together",
    "tour.cycle_transition": "Tour cycle status changed",
    "tour.eoi_key_rotate": "Tour EOI key changed",
    "tour_eoi.sync_manual": "Tour EOIs refreshed",
    "tour_eoi.settings_update": "Tour EOI feed settings updated",
    "tour_eoi.guest_review": "Guest EOI profile link reviewed",
    "tour_prashad.change": "Sevadar Prashad updated",
    "tour_allocation.contacts_import": "Tour applicant contacts imported",
    "tour_allocation.contact_confirm": "Tour applicant linked to SIMS profile",
    "tour_allocation.apply": "Tour assignments applied to event",
    "tour_allocation.create": "Tour placement added",
    "tour_allocation.availability_export": "Tour availability spreadsheet downloaded",
    "tour_allocation.availability_review": "Tour availability review saved",
    "tour_allocation.update": "Tour placement changed",
    "tour_allocation.remove": "Tour placement removed",
    "mfa.enrol": "Two-step sign-in set up",
    "mfa.step_up": "Two-step sign-in confirmed",
    "seva_demand.create": "Seva demand added",
    "seva_demand.update": "Seva demand changed",
    "seva_demand.soft_delete": "Seva demand removed",
    "reports.allocation.export": "Allocation report exported",
    "reports.allocation.export.denied": "Allocation report export refused",
    "reports.allocation.export.failed": "Allocation report export failed",
    "reports.compliance.export": "Compliance report exported",
    "reports.compliance.export.denied": "Compliance report export refused",
    "reports.induction.export": "Induction report exported",
    "reports.induction.export.denied": "Induction report export refused",
    "reports.certificate.export": "Certificate report exported",
    "reports.certificate.export.denied": "Certificate report export refused",
    "reports.attendance.export": "Attendance report exported",
    "reports.attendance.export.denied": "Attendance report export refused",
    "reports.custom_report.export": "Custom report exported",
    "reports.custom_report.export.denied": "Custom report export refused",
    "reports.custom_report.export.failed": "Custom report export failed",
    "reports.seva.export": "Seva report exported",
    "reports.seva.export.denied": "Seva report export refused",
    "reports.seva.export.failed": "Seva report export failed",
    "sevadar.export": "Sevadar list exported",
    "sevadar.export.denied": "Sevadar list export refused",
    "sevadar.export.failed": "Sevadar list export failed",
    "sevadar.profile.export": "Sevadar profile exported",
    "sevadar.profile.export.denied": "Sevadar profile export refused",
    "sevadar.profile.export.failed": "Sevadar profile export failed",
    "sangat.export": "Sangat list exported",
    "sangat.export.denied": "Sangat list export refused",
    "sangat.export.failed": "Sangat list export failed",
    "family.export": "Family list exported",
    "family.export.denied": "Family list export refused",
    "waitlist.export": "Waitlist exported",
    "waitlist.export.denied": "Waitlist export refused",
    "seva.export": "Seva list exported",
    "seva.export.denied": "Seva list export refused",
    "id_card.issue": "Card created",
    "id_card.transition": "Card status changed",
    "id_card.comment": "Card comment added",
    "id_card.qr_reset": "QR code reset",
    "id_card.qr_reset_undo": "QR code reset undone",
    "id_card.reinstate": "Card reinstated",
    "id_card.issue_new": "New card issued",
    "id_card.revoke": "Card revoked",
    "id_card.paper_print.render": "Cards prepared as PDF",
    "id_card.badgy_print.render": "Cards prepared for Badgy",
    "id_card.badgy_print.download": "Badgy file downloaded",
    "id_card.qr_image.read": "Printed QR image opened",
    "id_card.preflight": "Cards checked before printing",
    "id_card.preflight.denied": "Print check refused",
    "id_card.preflight.failed": "Print check failed",
    "id_card.template.create": "Card design created",
    "id_card.template.approve": "Card design approved",
    "attendance.export": "Attendance exported",
    "attendance.register.export": "Attendance register exported",
    "attendance.register.export.denied": "Attendance register export refused",
    "rotation.export": "Rotation exported",
    "sangat_attendance.export": "Sangat attendance exported",
    "audit.log.list": "Activity log searched",
    "audit.log.export": "Activity log exported",
    "audit.log.export.denied": "Activity log export refused",
    "audit.log.list.denied": "Activity log view refused",
    "sangat.create": "Sangat member added",
    "sangat.update": "Sangat member changed",
    "sangat.family_assign": "Sangat member put in a family",
    "sangat.duplicate_candidates.review": "Possible duplicates reviewed",
    "sangat.duplicate_candidates.blocked": "Duplicate sangat member blocked",
    "sevadar.duplicate_candidates.blocked": "Duplicate sevadar blocked",
    "duplicate_review.record": "Duplicate decision recorded",
    "person.delete": "Person permanently deleted",
    "duplicate_match_threshold.update": "Duplicate matching level changed",
    "sevadar.certificate_waive": "Certificate check waived",
    "sevadar.certificate_verify": "Certificate marked as checked",
    "sevadar.certificate_unverify": "Certificate check cleared",
    "sevadar.document_upload": "Document uploaded",
    "sevadar.document_replace": "Document replaced",
    "sevadar.document_waive": "Document requirement waived",
    "sevadar.document_delete": "Document removed",
    "sevadar.photo_set": "Photo set",
    "sevadar.photo_clear": "Photo removed",
    "sevadar.certificate_evidence_upload": "Certificate scan uploaded",
    "sevadar.certificate_evidence_replace": "Certificate scan replaced",
    "sevadar.certificate_evidence_delete": "Certificate scan removed",
    "family.create": "Family added",
    "family.update": "Family changed",
    "family.phone_tree_upload": "Phone tree form uploaded",
    "family.phone_tree_replace": "Phone tree form replaced",
    "family.phone_tree_delete": "Phone tree form removed",
    "family.delete": "Family deleted",
    "phone_tree.campaign.create": "Phone tree campaign created",
    "phone_tree.campaign.delete": "Phone tree campaign deleted",
    "phone_tree.files.generate": "Phone tree files made",
    "phone_tree.results.upload": "Phone tree results uploaded",
    "comms.audience.create": "Comms audience created",
    "comms.audience.update": "Comms audience changed",
    "comms.list_entry.add": "Comms list entry added",
    "comms.list_entry.remove": "Comms list entry removed",
    "comms.preview": "Comms audience previewed",
    "sevadar.create": "Sevadar created",
    "sevadar.register": "Sevadar registered",
    "sevadar.subresource_update": "Sevadar languages, certificates or contacts changed",
    "attendance.record": "Attendance recorded",
    "attendance.checkout": "Attendance checked out",
    "attendance.void": "Attendance cancelled",
    "attendance.correct": "Attendance corrected",
    "attendance.review.submit": "Attendance sent for approval",
    "attendance.review.approve": "Attendance approved",
    "attendance.review.reject": "Attendance rejected",
    "attendance.backdated.record_direct": "Back-dated attendance saved by an approver",
    "attendance.review_settings.update": "Attendance approval limits changed",
    "sangat_attendance.create": "Sangat attendance recorded",
    "sangat_attendance.update": "Sangat attendance changed",
    "sangat_attendance.delete": "Sangat attendance deleted",
    "waitlist.create": "Waitlist entry added",
    "waitlist.update": "Waitlist entry changed",
    "waitlist.contact_attempt": "Waitlist contact logged",
    "waitlist.remove": "Waitlist entry removed",
    "rotation.cycle_create": "Rotation cycle created",
    "rotation.cycle_start": "Rotation cycle started",
    "rotation.cycle_confirm": "Rotation cycle confirmed",
    "rotation.cycle_delete": "Rotation cycle deleted",
    "rotation.proposals_generate": "Rotation proposals made",
    "rotation.proposal_add": "Rotation proposal added",
    "rotation.intake_waitlist": "Waitlist people added to rotation",
    "rotation.finalise_all": "Rotation proposals finalised",
    "rotation.proposal_update": "Rotation proposal changed",
    "rotation.feedback_submit": "Rotation feedback submitted",
    "rotation.feedback_upload": "Rotation feedback uploaded",
    "seva.create": "Seva assignment created",
    "seva.update": "Seva assignment changed",
    "centre.create": "Centre added",
    "centre.update": "Centre changed",
    "centre.deactivate": "Centre deactivated",
    "certificate_type.create": "Certificate type added",
    "certificate_type.update": "Certificate type changed",
    "document_type.create": "Document type added",
    "document_type.update": "Document type changed",
    "suburb.create": "Suburb added",
    "suburb.update": "Suburb changed",
    "suburb.delete": "Suburb deleted",
    "auth.login": "Signed in",
    "auth.logout": "Signed out",
    "user.password_self_change": "Own password changed",
    "seva_area.create": "Seva area added",
    "seva_area.update": "Seva area changed",
    "event.create": "Event added",
    "event.update": "Event changed",
}

FIELD_LABELS: dict[str, str] = {
    "status": "Status",
    "start_time": "Check-in time",
    "end_time": "Check-out time",
    "token": "QR code",
    "id_qr_code": "QR code",
    "qr_code": "QR code",
    "previous_qr_code": "Earlier QR code",
    "qr_image": "QR image",
    "password": "Password",
    "password_hash": "Password",
    "is_active": "Active",
    "sangat_id": "Sangat member",
    "family_id": "Family",
    "centre_id": "Centre",
    "parent_centre_id": "Parent centre",
    "owner_centre_id": "Owning centre",
    "home_sevadar_id": "Home sevadar",
    "confirmed_sevadar_id": "Confirmed SIMS profile",
    "seva_area_id": "Seva area",
    "photo_file_id": "Photo",
    "phone_tree_file_id": "Phone tree form",
    "file_id": "File",
    "replaced_by_id": "Replaced by",
    "corrects_attendance_id": "Corrects attendance",
    "attendance_id": "Attendance record",
    "max_days_back": "Day limit for manual attendance",
    "max_days_back_enabled": "Day limit for manual attendance in use",
    "max_entries_per_day": "Daily limit for manual attendance",
    "max_entries_per_day_enabled": "Daily limit for manual attendance in use",
    "temporary_subject_id": "Temporary attendee",
    "attendance_date": "Attendance date",
    "issue_date": "Issue date",
    "expiry_date": "Expiry date",
    "expires_at": "Expires at",
    "deleted_at": "Deleted at",
    "waived_at": "Waived at",
    "purged_at": "Deleted at",
    "superseded_at": "Replaced at",
    "valid_from": "Valid from",
    "handed_over_at": "Handed over at",
    "handed_over_to": "Handed over to",
    "role_assignment": "Role assignment",
    "role_definition": "Role definition",
    "role_permission": "Role permissions",
    "hierarchy_role": "Level in the hierarchy",
    "local_credential": "Sign-in details",
    "totp": "Authenticator app",
    "assurance_level": "Sign-in strength",
    "proposal_status": "Proposal status",
    "required_count": "People needed",
    "participant_count": "People taking part",
    "candidate_count": "Possible matches",
    "proposals_created": "Proposals made",
    "finalised_count": "Proposals finalised",
    "imported_rows": "Rows imported",
    "caller_file_count": "Caller files",
    "manually_verified": "Checked by hand",
    "output_format": "Print format",
    "output_checksum": "File checksum",
    "checksum": "File checksum",
    "items": "Cards in batch",
    "template_key": "Card template",
    "template_version": "Card template version",
    "template_hash": "Card template checksum",
    "placeholder_count": "Placeholder photos used",
    "placeholder_sources": "Placeholder photo",
    "skipped_missing_photo": "Cards skipped, no photo",
    "filter_digest": "Search checksum",
    "filter_scope": "Filters used",
    "key_id": "Key",
    "human_reference": "Reference",
    "display_code": "Display code",
    "emergency_contacts": "Emergency contacts",
    "language_ids": "Languages",
    "last_name": "Last name",
    "created_dttm": "Created at",
    "updated_dttm": "Changed at",
    "access_result": "Access result",
    "topology_version": "Centre layout version",
    "preview_counts": "Preview counts",
    "centres": "Centres",
    "centre_references": "Centres",
    "centre_reference": "Centre",
    "from": "From",
    "to": "To",
    "date_from": "From",
    "date_to": "To",
    "as_of": "As of",
    "snapshot_at": "Data as at",
    "generated_at": "Generated at",
    "row_count": "Rows in file",
    "limit_reached": "Row limit reached",
    "limit": "Row limit",
    "q": "Search",
    "entity_type": "Record type",
    "entity_reference": "Record",
    "correlation_id": "Correlation reference",
    "total_rows": "Total rows",
}

# Card statuses are the only status codes with a fixed meaning across the app.
_CARD_STATUS_ENTITIES = frozenset({"id_card"})
_HANDOVER_FIELDS = frozenset({"handed_to", "handed_over_to", "handover_to", "handover"})
_STATUS_FIELDS = frozenset({"status", "from_status", "to_status"})
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ISO_DATETIME = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}")
_INTERNAL_REFERENCE = "[INTERNAL_REFERENCE]"
_PLACEHOLDER = re.compile(r"^\[[A-Z_]+\]$")
_MAX_DEPTH = 3
_UUID_RE = re.compile(
    r"(?i)(?<![0-9a-f])[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?![0-9a-f])"
)


def words_from_code(code: str) -> str:
    """Title-cased words from a dotted or snake_case code."""
    return " ".join(part.capitalize() for part in re.split(r"[._\s]+", code) if part)


REDACTION_POLICY_LABELS = {"default-v1": "Standard", "security-v2": "Security"}


def redaction_policy_label(code: str) -> str:
    return REDACTION_POLICY_LABELS.get(code) or code


def class_label(code: str) -> str:
    return CLASS_LABELS.get(code) or words_from_code(code)


def source_label(code: str) -> str:
    return SOURCE_LABELS.get(code) or words_from_code(code)


def entity_label(code: str) -> str:
    if code in ENTITY_LABELS:
        return ENTITY_LABELS[code]
    text = code.replace("_", " ").strip()
    return text[:1].upper() + text[1:]


def field_label(code: str | None) -> str:
    if not code:
        return ""
    if code in FIELD_LABELS:
        return FIELD_LABELS[code]
    text = code.replace("_", " ").strip()
    return text[:1].upper() + text[1:]


def action_label(code: str) -> str:
    if code in ACTION_LABELS:
        return ACTION_LABELS[code]
    spec = ACTION_CATALOG.get(code)
    if spec is not None and spec.description:
        return spec.description[:1].upper() + spec.description[1:]
    return words_from_code(code)


REASON_LABELS: dict[str, str] = {
    "accepted": "Accepted",
    "rejected": "Refused",
    "allowed": "Allowed",
    "archive_bound": "Archive still in use",
    "archive_failed": "Archive could not be made",
    "audit_evidence_export": "Activity log export",
    "bootstrap": "First set-up",
    "card_retired": "Card taken out of use",
    "check_in_failed": "Check-in failed",
    "check_in_rejected": "Check-in refused",
    "check_out_failed": "Check-out failed",
    "check_out_rejected": "Check-out refused",
    "default_role": "Default role given",
    "expired": "Expired",
    "final_admin_blocked": "Last administrator cannot be removed",
    "final_admin_expiring_blocked": "Last administrator cannot be set to expire",
    "final_centre_password_admin_blocked": "Last centre password administrator cannot be removed",
    "final_national_admin_blocked": "Last national administrator cannot be removed",
    "future_target_outside_scope": "Person is outside your scope",
    "generation_failed": "File could not be made",
    "invalid_centre": "Centre not valid",
    "manual_revoke": "Revoked by hand",
    "missing_permission": "Permission missing",
    "missing_role_assign_permission": "Permission to give this role is missing",
    "not_found": "Not found",
    "outside_centre_scope": "Outside your centres",
    "permission_ceiling": "Role is above your permissions",
    "privileged_assurance": "Second sign-in step needed for a high-level role",
    "reinstated": "Card put back in use",
    "restored_previous": "Earlier QR code restored",
    "review_required": "Review needed",
    "role_owner_scope": "Role belongs to another centre",
    "sangat_off_waitlist": "Taken off the waitlist",
    "sangat_on_waitlist": "Put on the waitlist",
    "sangat_on_waitlist_revive": "Put back on the waitlist",
    "self_assign_blocked": "You cannot give a role to yourself",
    "self_deactivation_blocked": "You cannot deactivate yourself",
    "self_revoke_blocked": "You cannot remove your own role",
    "sevadar_not_found": "Sevadar not found",
    "source_changed": "List changed before the export",
    "storage_error": "File storage error",
    "target_inactive": "User is not active",
    "target_outside_scope": "Person is outside your scope",
    "totp_assurance": "Second sign-in step needed",
}


def reason_text(reason: str | None) -> str:
    """A stored reason as plain words.

    Only exact system codes are reworded. Typed reasons stay as typed.
    """
    if not reason or not reason.strip():
        return ""
    text = reason.strip()
    return REASON_LABELS.get(text, text)


def _structured(value: str) -> dict[Any, Any] | list[Any] | None:
    """Parse a stored dict or list value (JSON or Python text); None for anything else."""
    stripped = value.strip()
    if not stripped.startswith(("{", "[")):
        return None
    try:
        parsed = json.loads(stripped)
    except ValueError:
        try:
            parsed = ast.literal_eval(stripped)
        except ValueError, SyntaxError, MemoryError, RecursionError:
            return None
    return parsed if isinstance(parsed, dict | list) else None


def _temporal_kind(field: str | None) -> str | None:
    name = field or ""
    if name in _DATE_FIELDS or name.endswith("_date"):
        return "date"
    if name in _DATETIME_FIELDS or name.endswith(("_at", "_time", "_dttm")):
        return "datetime"
    return None


_DATE_FIELDS = frozenset(
    {
        "attendance_date",
        "document_date",
        "end_date",
        "expiry_date",
        "seva_continuous_start_date",
        "start_date",
        "confirmed_at",
        "induction_completed_at",
        "opens_at",
        "original_waitlisted_at",
        "target_close_at",
    }
)
_DATETIME_FIELDS = frozenset({"last_attended", "created_at", "updated_at"})


def _date_text(value: date, *, export: bool) -> str:
    return export_date(value) if export else display_date(value)


def _datetime_text(value: datetime, zone: ZoneInfo, *, export: bool) -> str:
    return export_datetime(value, zone) if export else display_datetime(value, zone)


def _temporal_text(field: str | None, value: str, zone: ZoneInfo, *, export: bool) -> str | None:
    """Written date or time for a stored stamp, or None when the value is not one."""
    text = value.strip()
    kind = _temporal_kind(field)
    try:
        if _ISO_DATETIME.match(text):
            parsed = datetime.fromisoformat(text)
            if kind == "date":
                aware = parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
                return _date_text(aware.astimezone(zone).date(), export=export)
            return _datetime_text(parsed, zone, export=export)
        if _ISO_DATE.match(text):
            return _date_text(date.fromisoformat(text), export=export)
    except ValueError:
        return None
    return None


@dataclass(frozen=True)
class _Context:
    entity_type: str | None
    zone: ZoneInfo
    export: bool
    ids: Mapping[str, str]


def _known_code_text(ctx: _Context, field: str | None, text: str) -> str | None:
    """Plain words for a value that is a known code for its field, else None."""
    if field in _HANDOVER_FIELDS and text in HANDOVER_LABELS:
        return HANDOVER_LABELS[text]
    if ctx.entity_type in _CARD_STATUS_ENTITIES and field in _STATUS_FIELDS:
        return STATUS_LABELS.get(text)
    if field == "source":
        return SOURCE_LABELS.get(text) or FIELD_VALUE_LABELS["source"].get(text)
    if field == "event_class":
        return CLASS_LABELS.get(text)
    return FIELD_VALUE_LABELS.get(field or "", {}).get(text)


def _scalar_text(ctx: _Context, field: str | None, value: str) -> str:
    text = value.strip()
    if text == "[REDACTED]":
        return HIDDEN_VALUE
    if _UUID_RE.fullmatch(text):
        return ctx.ids.get(text, INTERNAL_REFERENCE_TEXT)
    temporal = _temporal_text(field, text, ctx.zone, export=ctx.export)
    if temporal is not None:
        return temporal
    known = _known_code_text(ctx, field, text)
    if known is not None:
        return known
    if text in {"True", "False", "true", "false"}:
        return "Yes" if text.lower() == "true" else "No"
    if ENUM_CODE.match(text) and text not in KEEP_UPPER and is_code_field(field):
        return sentence_from_code(text)
    if "_" in text and ENUM_CODE.match(text):
        return words_from_code(text)
    return _UUID_RE.sub(
        INTERNAL_REFERENCE_TEXT, value.replace(_INTERNAL_REFERENCE, INTERNAL_REFERENCE_TEXT)
    )


def _item_text(ctx: _Context, field: str | None, item: Any, depth: int) -> str:
    if item is None:
        return ""
    if isinstance(item, bool):
        return "Yes" if item else "No"
    if isinstance(item, datetime):
        return _datetime_text(item, ctx.zone, export=ctx.export)
    if isinstance(item, date):
        return _date_text(item, export=ctx.export)
    if isinstance(item, Mapping):
        if depth >= _MAX_DEPTH:
            return ""
        parts = [
            f"{field_label(str(key))}: {text}"
            for key, inner in item.items()
            if (text := _item_text(ctx, str(key), inner, depth + 1))
        ]
        return "; ".join(parts)
    if isinstance(item, list | tuple):
        if depth >= _MAX_DEPTH:
            return ""
        return ", ".join(_item_text(ctx, field, i, depth + 1) for i in item)
    return _scalar_text(ctx, field, str(item))


def display_value(
    entity_type: str | None,
    field: str | None,
    value: str | None,
    zone: ZoneInfo,
    *,
    export: bool = False,
    ids: Mapping[str, str] | None = None,
) -> str:
    """Plain text for a stored audit value, for the screen (`export=False`) or a file.

    `ids` names the internal IDs of the page; any other ID shows as "Internal reference".
    """
    if value is None or not value.strip():
        return ""
    ctx = _Context(entity_type, zone, export, ids or {})
    stripped = value.strip()
    if _PLACEHOLDER.match(stripped):
        return _scalar_text(ctx, field, stripped)
    parsed = _structured(value)
    if parsed is not None:
        return _item_text(ctx, field, parsed, 0)
    if stripped.startswith(("{", "[")):
        # Cut off at the storage limit: drop the Python punctuation, keep the words.
        return re.sub(r"\s+", " ", re.sub(r"[{}\[\]'\"]", "", stripped)).strip()
    return _scalar_text(ctx, field, value)


def filter_options() -> dict[str, list[dict[str, str]]]:
    """Labelled choices for the activity log filters; the values stay codes."""

    def options(codes: Any, label: Any) -> list[dict[str, str]]:
        return [{"value": code, "label": label(code)} for code in codes]

    actions = options(ACTION_CATALOG, action_label)
    return {
        "entity_types": options(FILTER_ENTITY_TYPES, entity_label),
        "event_classes": options(CLASS_LABELS, class_label),
        "actions": sorted(actions, key=lambda option: option["label"]),
        "sources": options(SOURCE_LABELS, source_label),
    }
