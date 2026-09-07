from .evidence import evidence_decision_issues, migrate_evidence, run_evidence_stage

from .identities import identity_decision_issues, migrate_identities
from .operations import migrate_operations, operations_decision_issues, order_area_rows, run_operations_stage
from .people import migrate_people
from .reference import migrate_reference
from .sevadars import migrate_sevadars, sevadars_decision_issues

STAGE_ORDER = ("reference", "identities", "people", "sevadars", "evidence", "operations")


__all__ = [
    "evidence_decision_issues",
    "STAGE_ORDER",
    "identity_decision_issues",
    "migrate_identities",
    "migrate_operations",
    "operations_decision_issues",
    "migrate_people",
    "migrate_reference",
    "migrate_sevadars",
    "migrate_evidence",
    "run_evidence_stage",
    "order_area_rows",
    "run_operations_stage",
    "sevadars_decision_issues",
]
