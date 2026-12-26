"""Typed Role enum, the permission catalogue, and the role→permission matrix.

This module is the single source of truth for SIMS authorization. The Alembic
seed migration (``0007_seed_roles_permissions``) and the test harness both build
the ``Role`` / ``Permission`` / ``RolePermission`` rows from the constants here,
and the runtime auth helpers in :mod:`app.services.auth` read those rows back
out of the database.

Scope semantics (enforced in :mod:`app.services.auth`):

* A role flagged ``is_national`` grants its permissions across *every* centre.
* A non-national role assigned to a specific ``centre_id`` grants its
  permissions only within that centre.
* An explicit ``all_centres`` grant applies at eligible active centres, except
  for TOUR_COORDINATOR, which requires an explicit host centre placement.
* A non-national role with neither a centre nor ``all_centres`` grants nothing.

The built-in roles are NATIONAL_ADMIN, NATIONAL_VIEWER, CENTRE_ADMIN,
COORDINATOR, TOUR_COORDINATOR, VIEWER and QR_CHECKIN. No role is a default: a
new user has no role and sees nothing until an admin gives one.
"""

from __future__ import annotations

import uuid
from enum import Enum


class Role(str, Enum):
    """The SIMS roles. ``value`` matches the seeded ``role.name`` column."""

    NATIONAL_ADMIN = "NATIONAL_ADMIN"
    NATIONAL_VIEWER = "NATIONAL_VIEWER"
    CENTRE_ADMIN = "CENTRE_ADMIN"
    COORDINATOR = "COORDINATOR"
    TOUR_COORDINATOR = "TOUR_COORDINATOR"
    VIEWER = "VIEWER"
    QR_CHECKIN = "QR_CHECKIN"


# ---------------------------------------------------------------------------
# Permission catalogue — code -> human-readable description.
# The module (the part before the dot) is stored on the Permission row so the
# admin UI can group permissions.  Kept tight: only what the existing routes
# need, plus the read/write/delete triad per data module for forward use.
# ---------------------------------------------------------------------------

PERMISSIONS: dict[str, str] = {
    "centre.read": "View centres",
    "centre.write": "Create and edit centres",
    "centre.delete": "Delete centres",
    "person.delete": "Permanently delete a person",
    "sangat.read": "View sangat people",
    "sangat.write": "Create and edit sangat people",
    "sangat.delete": "Delete sangat people",
    "sangat.export": "Export the sangat person list CSV",
    "family.export": "Export the family/household list CSV",
    "sevadar.read": "View sevadars and their seva",
    "sevadar.write": "Register and edit sevadars and seva",
    "sevadar.delete": "Delete sevadars",
    "sevadar.export": "Export the sevadar list CSV",
    "sevadar.profile.export": "Export a sevadar profile PDF",
    "seva.export": "Export the seva assignment changelist CSV",
    "qr_credential.reset": "Reset a sevadar's QR code and undo a reset",
    "check_in_policy.manage": "Configure centre check-in gates",
    "attendance.read": "View sevadar attendance",
    "attendance.qr": "Check sevadars in and out by scanning their QR code",
    "attendance.manual": "Record sevadar attendance by hand",
    "attendance.edit": "Correct existing attendance records",
    "attendance.approve": "Approve or reject manual attendance that needs review",
    "attendance.delete": "Delete attendance records",
    "attendance.export": "Export sevadar attendance",
    "attendance_import.read": "See the attendance import queue and its rows",
    "attendance_import.upload": "Upload attendance import files",
    "attendance_import.match": "Match, undo and rematch imported attendance rows",
    "attendance_import.delete": "Delete and restore imported attendance rows",
    "attendance_import.bulk": "Use bulk actions on imported attendance rows",
    "temporary_profile.read": "View temporary profiles and their temporary cards",
    "temporary_profile.write": (
        "View, create and manage temporary profiles and their temporary cards"
    ),
    "temporary_profile.manual": "Record temporary profile attendance by hand",
    "todays_count.breakdown": "View today's count breakdown",
    "rotation.read": "View rotation cycles and proposals",
    "rotation.write": "Manage rotation cycles and proposals",
    "rotation.delete": "Delete rotation data",
    "rotation.export": "Export rotation workbooks",
    "phone_tree.read": "View phone-tree campaigns and dashboards",
    "phone_tree.write": "Create and manage phone-tree campaigns",
    "phone_tree.export": "Download phone-tree caller and master workbooks",
    "phone_tree.import": "Upload completed phone-tree caller workbooks",
    "waitlist.read": "View waitlists",
    "waitlist.write": "Manage waitlist entries and contact attempts",
    "waitlist.delete": "Delete waitlist entries",
    "waitlist.export": "Export the waitlist changelist CSV",
    "sangat_attendance.read": "View sangat attendance",
    "sangat_attendance.write": "Record and edit sangat attendance",
    "sangat_attendance.delete": "Delete sangat attendance records",
    "sangat_attendance.export": "Export sangat attendance",
    "user.read": "View users",
    "user.write": "Create and edit users",
    "user.delete": "Deactivate or delete users",
    "role.read": "View roles, permissions and assignments",
    "role.assign": "Assign and revoke roles",
    "role.manage": "Create and edit custom roles",
    "audit.read": "View the audit/activity log",
    "document_type.manage": "Add, edit and deactivate sevadar document types",
    "suburb.manage": "Add, edit and remove suburbs from the canonical list",
    "certificate_type.manage": "Add, edit and deactivate certificate & license types",
    "seva_area.manage": "Add, edit and deactivate seva area categories/areas/sub-areas",
    "event.read": "View events and schedules",
    "event.write": "Create, edit and deactivate events",
    "event_type.manage": "Create, edit and deactivate event types",
    "seva_demand.read": "View planned seva demand (headcount) per event and area",
    "seva_demand.write": "Create, update and soft-delete planned seva demand",
    "reports.allocation.read": "View the seva demand vs allocated variance report",
    "reports.allocation.export": "Export the seva demand vs allocated variance CSV",
    "reports.compliance.read": "View induction and certificate compliance report",
    "reports.compliance.export": "Export induction and certificate compliance CSV",
    "reports.induction.read": "View the induction compliance report",
    "reports.induction.export": "Export the induction compliance report CSV",
    "reports.certificate.read": "View the certificate compliance report",
    "reports.certificate.export": "Export the certificate compliance report CSV",
    "reports.attendance.read": "View the sevadar attendance report",
    "reports.attendance.export": "Export the sevadar attendance report CSV",
    "reports.seva.read": "View the seva assignment report with certificate columns",
    "reports.seva.export": "Export the seva assignment report CSV",
    "reports.dashboard.read": "View custom dashboards",
    "reports.dashboard.write": "Create and edit custom dashboards, their tabs and cards",
    "reports.dashboard.delete": "Delete custom dashboards",
    "reports.custom_report.read": "View custom reports and run them",
    "reports.custom_report.write": (
        "Create and edit custom reports, including writing and running their SQL"
    ),
    "reports.custom_report.delete": "Delete custom reports",
    "reports.custom_report.export": "Export a custom report's results",
    "id_cards.read": "View the physical ID-card register",
    "id_cards.write": "Mark ID cards printed and record handover",
    "id_cards.print.pdf": "Print ID cards as PDF",
    "id_cards.print.badgy": "Print ID cards for Badgy",
    "id_cards.placeholder_photo.approve": (
        "Print ID cards with a placeholder photo when the profile has no photo"
    ),
    "id_cards.revoke": "Revoke an ID card, reinstate a revoked card, or issue a new card",
    "id_cards.template.write": "Create centre-scoped ID-card template versions",
    "id_cards.template.approve": "Approve centre-scoped ID-card template versions",
    "tour.read": "View Master Tour cycles and source status",
    "tour.manage": "Manage Master Tour cycles and freeze requests",
    "tour_eoi.read": "View EOIs mirrored from the tour EOI system",
    "tour_eoi.allocate": "Plan tour EOI allocations for a host centre",
    "tour_eoi.sync": "Refresh tour EOIs from the tour EOI system now",
    "comms.read": "View Comms Management audiences, runs and previews",
    "comms.write": (
        "Edit Comms Management audiences and lists, and generate, apply and discard runs"
    ),
    "comms.export": "Download the Comms Management phone package",
    "comms.reconciliation.export": "Download the Comms Management reconciliation report with names",
}

ALL_PERMISSIONS: frozenset[str] = frozenset(PERMISSIONS)
# Read codes that VIEWER and NATIONAL_VIEWER must not inherit from the blanket
# ``.read`` rule. Comms previews, import rows and temporary profiles expose
# phone numbers. Custom reports run saved SQL over the whole database, not one
# centre's rows.
_RESTRICTED_READ_PERMISSIONS: frozenset[str] = frozenset(
    {
        "comms.read",
        "attendance_import.read",
        "reports.custom_report.read",
        "temporary_profile.read",
    }
)
READ_PERMISSIONS: frozenset[str] = frozenset(
    p for p in PERMISSIONS if p.endswith(".read") and p not in _RESTRICTED_READ_PERMISSIONS
)
# Event Type management is national configuration; Seva Area management is
# scoped to the parent centre catalogue. Custom report SQL is not limited to a
# centre, so writing or deleting it is national only.
NATIONAL_ONLY_PERMISSIONS: frozenset[str] = frozenset(
    {"event_type.manage", "reports.custom_report.write", "reports.custom_report.delete"}
)
# Granted together on any national role, these make it a national tour planner.
NATIONAL_TOUR_PLANNER_PERMISSIONS: frozenset[str] = frozenset(
    {"tour_eoi.read", "tour_eoi.allocate", "tour.manage"}
)
# Modules that CENTRE_ADMIN gets full read+write over (everything except deletes).
_CENTRE_ADMIN_MODULES = {
    "centre",
    "sangat",
    "sevadar",
    "attendance",
    "rotation",
    "phone_tree",
    "waitlist",
    "user",
    "sangat_attendance",
    "seva_demand",
    "event",
    "reports",
    "tour",
    "qr_credential",
    "check_in_policy",
    "id_cards",
    "comms",
    "temporary_profile",
}


def permission_module(code: str) -> str:
    """The module a permission code belongs to (text before the first dot)."""
    return code.split(".", 1)[0]


_CENTRE_ADMIN_PERMS: frozenset[str] = frozenset(
    p
    for p in PERMISSIONS
    if p.endswith((".read", ".write"))
    and permission_module(p) in _CENTRE_ADMIN_MODULES
    and p not in NATIONAL_ONLY_PERMISSIONS
) | {
    "reports.dashboard.delete",
    "role.read",
    "role.assign",
    "audit.read",
    "document_type.manage",
    "suburb.manage",
    "certificate_type.manage",
    "check_in_policy.manage",
    "todays_count.breakdown",
    "reports.allocation.export",
    "reports.compliance.export",
    "reports.induction.export",
    "reports.certificate.export",
    "reports.attendance.export",
    "reports.seva.export",
    "sevadar.export",
    "sevadar.profile.export",
    "person.delete",
    "seva.export",
    "sangat.export",
    "family.export",
    "waitlist.export",
    "attendance.export",
    "attendance.delete",
    "attendance.qr",
    "attendance.manual",
    "attendance.edit",
    "attendance.approve",
    "rotation.export",
    "phone_tree.export",
    "phone_tree.import",
    "sangat_attendance.export",
    "sangat_attendance.delete",
    "id_cards.revoke",
    "id_cards.print.pdf",
    "id_cards.print.badgy",
    "qr_credential.reset",
    "id_cards.placeholder_photo.approve",
    "id_cards.template.write",
    "id_cards.template.approve",
    "tour.manage",
    "tour_eoi.read",
    "tour_eoi.sync",
    "seva_area.manage",
    "role.manage",
    "comms.export",
    "comms.reconciliation.export",
}

_COORDINATOR_PERMS: frozenset[str] = frozenset(
    {
        "centre.read",
        "sangat.read",
        "sevadar.read",
        "sevadar.write",
        "sevadar.profile.export",
        "qr_credential.reset",
        "attendance.read",
        "attendance.qr",
        "attendance.manual",
        "rotation.read",
        "rotation.write",
        "phone_tree.read",
        "phone_tree.write",
        "phone_tree.export",
        "phone_tree.import",
        "waitlist.read",
        "waitlist.write",
        "sangat_attendance.read",
        "sangat_attendance.write",
        "event.read",
        "seva_demand.read",
        "seva_demand.write",
        "reports.allocation.read",
        "reports.compliance.read",
        "reports.induction.read",
        "reports.certificate.read",
        "reports.attendance.read",
        "reports.seva.read",
        "id_cards.read",
        "id_cards.write",
        "id_cards.print.pdf",
        "id_cards.print.badgy",
        "tour_eoi.read",
        "comms.read",
        "comms.write",
        "comms.export",
        "comms.reconciliation.export",
    }
)


# ---------------------------------------------------------------------------
# Role → permission matrix
# ---------------------------------------------------------------------------

ROLE_PERMISSIONS: dict[Role, frozenset[str]] = {
    Role.NATIONAL_ADMIN: ALL_PERMISSIONS,
    Role.NATIONAL_VIEWER: READ_PERMISSIONS,
    Role.CENTRE_ADMIN: _CENTRE_ADMIN_PERMS,
    Role.COORDINATOR: _COORDINATOR_PERMS,
    Role.TOUR_COORDINATOR: frozenset({"tour_eoi.read", "tour_eoi.allocate"}),
    Role.VIEWER: READ_PERMISSIONS,
    Role.QR_CHECKIN: frozenset({"attendance.qr"}),
}


# ---------------------------------------------------------------------------
# Role metadata — drives the seeded ``role`` rows.
# ---------------------------------------------------------------------------

ROLE_META: dict[Role, dict] = {
    Role.NATIONAL_ADMIN: {
        "label": "National administrator",
        "description": "Full access across all centres.",
        "is_national": True,
        "is_default": False,
    },
    Role.NATIONAL_VIEWER: {
        "label": "National viewer",
        "description": "Read-only access across all centres.",
        "is_national": True,
        "is_default": False,
    },
    Role.CENTRE_ADMIN: {
        "label": "Centre administrator",
        "description": "Full read/write for assigned centre(s), plus role assignment.",
        "is_national": False,
        "is_default": False,
    },
    Role.COORDINATOR: {
        "label": "Coordinator",
        "description": "Manage sevadars, rotation and waitlist for assigned centre(s).",
        "is_national": False,
        "is_default": False,
    },
    Role.TOUR_COORDINATOR: {
        "label": "Tour coordinator",
        "description": "View tour EOIs and plan allocations for assigned host centres.",
        "is_national": False,
        "is_default": False,
    },
    Role.VIEWER: {
        "label": "Viewer",
        "description": "Read-only access within assigned centre(s).",
        "is_national": False,
        "is_default": False,
    },
    Role.QR_CHECKIN: {
        "label": "QR check-in",
        "description": "Check sevadars in and out by scanning their QR code. No other access.",
        "is_national": False,
        "is_default": False,
    },
}

# ---------------------------------------------------------------------------
# Stable IDs — derived from the role name / permission code so the seed
# migration, downgrade and test harness all reference the same primary keys
# without hard-coding opaque UUID literals.
# ---------------------------------------------------------------------------


def role_id(role: Role) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"sims:role:{role.value}"))


def permission_id(code: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"sims:permission:{code}"))
