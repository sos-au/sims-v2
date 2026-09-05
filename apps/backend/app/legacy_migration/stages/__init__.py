from .identities import migrate_identities
from .people import migrate_people
from .reference import migrate_reference

STAGE_ORDER = ("reference", "identities", "people")

__all__ = ["STAGE_ORDER", "migrate_identities", "migrate_people", "migrate_reference"]
