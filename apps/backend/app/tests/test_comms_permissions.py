"""Comms Management permission codes and their role grants."""

from __future__ import annotations

import pytest

from app.models.role_enum import PERMISSIONS, ROLE_PERMISSIONS, Role

pytestmark = pytest.mark.unit

COMMS_PERMISSIONS = frozenset(
    {"comms.read", "comms.write", "comms.export", "comms.reconciliation.export"}
)


def test_comms_permissions_reach_admins_and_coordinators() -> None:
    assert COMMS_PERMISSIONS <= set(PERMISSIONS)
    for role in (Role.NATIONAL_ADMIN, Role.CENTRE_ADMIN, Role.COORDINATOR):
        assert COMMS_PERMISSIONS <= ROLE_PERMISSIONS[role], role
    for role in (Role.VIEWER, Role.NATIONAL_VIEWER):
        assert not COMMS_PERMISSIONS & ROLE_PERMISSIONS[role], role
