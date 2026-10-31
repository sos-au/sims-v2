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


def test_comms_permission_descriptions_name_runs_and_previews() -> None:
    assert PERMISSIONS["comms.read"] == "View Comms Management audiences, runs and previews"
    assert PERMISSIONS["comms.write"] == (
        "Edit Comms Management audiences and lists, and generate, apply and discard runs"
    )
    assert PERMISSIONS["comms.export"] == "Download the Comms Management phone package"
    assert PERMISSIONS["comms.reconciliation.export"] == (
        "Download the Comms Management reconciliation report with names"
    )
