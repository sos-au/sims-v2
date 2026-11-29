from .admin_log import migrate_admin_log
from .archive import archive_decision_issues, migrate_archive, run_archive_stage
from .attendance import (
    attendance_decision_issues,
    migrate_attendance,
    reconcile_attendance,
)
from .cards import migrate_card_history, migrate_cards, run_cards_stage
from .evidence import evidence_decision_issues, migrate_evidence, run_evidence_stage
from .identities import identity_decision_issues, migrate_identities
from .operations import (
    migrate_operations,
    operations_decision_issues,
    order_area_rows,
    run_operations_stage,
)
from .people import migrate_people
from .reference import migrate_reference
from .references import migrate_references
from .sevadars import migrate_sevadars, sevadars_decision_issues

STAGE_ORDER = (
    "reference",
    "identities",
    "people",
    "sevadars",
    "references",
    "cards",
    "evidence",
    "operations",
    "attendance",
    "admin_log",
    "archive",
)


__all__ = [
    "migrate_admin_log",
    "archive_decision_issues",
    "run_archive_stage",
    "migrate_archive",
    "attendance_decision_issues",
    "migrate_attendance",
    "reconcile_attendance",
    "evidence_decision_issues",
    "STAGE_ORDER",
    "identity_decision_issues",
    "migrate_identities",
    "migrate_operations",
    "operations_decision_issues",
    "migrate_people",
    "migrate_reference",
    "migrate_references",
    "migrate_sevadars",
    "migrate_evidence",
    "run_evidence_stage",
    "order_area_rows",
    "run_operations_stage",
    "sevadars_decision_issues",
    "migrate_cards",
    "migrate_card_history",
    "run_cards_stage",
]
