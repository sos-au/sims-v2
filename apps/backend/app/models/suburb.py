"""Suburb reference data — powers the state-scoped suburb dropdown on sangat forms.

A migrated deployment builds this from the legacy ``configmgmt_address`` list in
``app/legacy_migration/stages/reference.py``. Development and demo environments
seed ``fixtures/reference/suburbs.json`` instead.
"""

from typing import Optional

from sqlmodel import Field

from app.models.base import AuditBase
from app.models.centre import AustralianState


class Suburb(AuditBase, table=True):
    __tablename__ = "suburb"

    name: str = Field(max_length=100, nullable=False, index=True)
    state: AustralianState = Field(nullable=False, index=True)
    postcode: Optional[str] = Field(default=None, max_length=4, nullable=True)
