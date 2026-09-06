from .identities import identity_decision_issues, migrate_identities
from .people import migrate_people
from .reference import migrate_reference
from .sevadars import migrate_sevadars, sevadars_decision_issues

STAGE_ORDER = ("reference", "identities", "people", "sevadars")

__all__ = [
    "STAGE_ORDER",
    "identity_decision_issues",
    "migrate_identities",
    "migrate_people",
    "migrate_reference",
    "migrate_sevadars",
    "sevadars_decision_issues",
]
