"""Ordered domain stages for the standalone legacy migration."""

from .people import migrate_people
from .reference import migrate_reference

STAGE_ORDER = ("reference", "people")

__all__ = ["STAGE_ORDER", "migrate_people", "migrate_reference"]
