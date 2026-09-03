"""Legacy importer must write canonical local catalogue identifiers."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlmodel import Session, select

from app.models.centre import Centre
from app.models.seva_area import EventType, SevaArea
from scripts.migrate_attendance import (
    attendance_area_is_excluded,
    build_attendance_area_map,
)
from scripts.migrate_legacy import (
    canonical_event_type_code,
    event_type_code_for_import,
    import_event_types,
    import_seva_area_catalogues,
    simsv1_identifiers_for_import,
)

pytestmark = [pytest.mark.unit, pytest.mark.regression]


def test_legacy_sevadar_import_maps_numeric_id_and_v1_card_id() -> None:
    assert simsv1_identifiers_for_import(9105, "VIC") == (9105, "39105")
    assert simsv1_identifiers_for_import("not-numeric", "VIC") == (None, None)


def test_reserved_event_type_aliases_are_canonical() -> None:
    assert canonical_event_type_code("REGS") == "regular_seva"
    assert canonical_event_type_code("MASTR") == "master_tour"
    assert canonical_event_type_code("legacy_custom_type") is None


def test_import_event_type_code_uses_display_name(session: Session) -> None:
    assert event_type_code_for_import(session, "LEGACY_CUSTOM", "Weekend Service") == (
        "weekend_service"
    )


def test_import_event_type_code_handles_local_collision(session: Session) -> None:
    session.add(EventType(code="weekend_service", name="Existing type"))
    session.flush()

    assert event_type_code_for_import(session, "LEGACY_CUSTOM", "Weekend Service") == (
        "weekend_service_2"
    )


def test_import_event_type_code_keeps_reserved_codes_for_aliases(
    session: Session,
) -> None:
    assert event_type_code_for_import(session, "CUSTOM", "Regular Seva") == ("regular_seva_custom")
    assert event_type_code_for_import(session, "CUSTOM_TOUR", "Master Tour") == (
        "master_tour_custom"
    )


def test_event_type_import_reserves_aliases_before_custom_names(session: Session) -> None:
    rows = [
        {"field_value": "CUSTOM", "short_description": "Regular Seva"},
        {"field_value": "REGS", "short_description": "Satsang"},
        {"field_value": "MASTR", "short_description": "Satsang"},
    ]

    et_map, event_type_codes, _, _ = import_event_types(session, rows, {})

    assert event_type_codes["REGS"] == "regular_seva"
    assert event_type_codes["MASTR"] == "master_tour"
    assert event_type_codes["CUSTOM"] == "regular_seva_2"
    assert len({et_map["CUSTOM"], et_map["REGS"], et_map["MASTR"]}) == 3


def test_area_import_scopes_catalogues_and_merges_event_aliases(session: Session) -> None:
    centres = [
        Centre(name="Centre A", code="CENTA"),
        Centre(name="Centre B", code="CENTB"),
    ]
    session.add_all(centres)
    session.flush()
    rows = [
        {"field_value": "REGS", "short_description": "Satsang"},
    ]
    et_map, _, _, event_type_codes_by_id = import_event_types(session, rows, {})
    details = [
        {
            "id": "detail-1",
            "event_type_id": "REGS",
            "category_id": "CAT",
            "seva_area_id": "AREA",
            "seva_sub_area": "Kitchen",
        },
        {
            "id": "detail-2",
            "event_type_id": "regular_seva",
            "category_id": "CAT",
            "seva_area_id": "AREA",
            "seva_sub_area": "Front desk",
        },
    ]

    leaf_map, _ = import_seva_area_catalogues(
        session,
        details,
        [centre.id for centre in centres],
        {"CAT": "Operations", "AREA": "Kitchen"},
        et_map,
        event_type_codes_by_id,
    )

    assert set(leaf_map) == {
        (centres[0].id, "detail-1"),
        (centres[0].id, "detail-2"),
        (centres[1].id, "detail-1"),
        (centres[1].id, "detail-2"),
    }
    for centre in centres:
        roots = session.exec(
            select(SevaArea).where(
                SevaArea.parent_centre_id == centre.id,
                SevaArea.depth == 0,
            )
        ).all()
        assert len(roots) == 1
        assert roots[0].code == "regular_seva.operations"
        assert all(
            session.get(SevaArea, leaf_map[(centre.id, detail_id)]).parent_centre_id == centre.id
            for detail_id in ("detail-1", "detail-2")
        )


def test_attendance_area_bridge_excludes_administrative_leaf() -> None:
    assert attendance_area_is_excluded(
        SimpleNamespace(
            leaf_name="Attendance Register",
            area_name="Administration",
            category_name="Satsang",
            leaf_code="sad-1",
            area_code="administration",
            category_code="satsang",
        )
    )
    assert attendance_area_is_excluded(
        SimpleNamespace(
            leaf_name="Roll call",
            area_name="Administration",
            category_name="Satsang",
            leaf_code="SAD-2",
            area_code="ATTE",
            category_code="satsang",
        )
    )
    assert not attendance_area_is_excluded(
        SimpleNamespace(
            leaf_name="Kitchen",
            area_name="Operations",
            category_name="Satsang",
            leaf_code="SAD-3",
            area_code="operations",
            category_code="satsang",
        )
    )


def test_attendance_area_bridge_is_catalogue_scoped() -> None:
    rows = [
        SimpleNamespace(
            catalogue_centre_id="CENTA",
            leaf_code="SAD-1",
            leaf_id="leaf-a",
            leaf_name="Kitchen",
            area_name="Operations",
            category_name="Satsang",
            area_code="operations",
            category_code="satsang",
        ),
        SimpleNamespace(
            catalogue_centre_id="CENTB",
            leaf_code="SAD-1",
            leaf_id="leaf-b",
            leaf_name="Kitchen",
            area_name="Operations",
            category_name="Satsang",
            area_code="operations",
            category_code="satsang",
        ),
        SimpleNamespace(
            catalogue_centre_id="CENTA",
            leaf_code="SAD-2",
            leaf_id="excluded",
            leaf_name="Attendance Register",
            area_name="Administration",
            category_name="Satsang",
            area_code="administration",
            category_code="satsang",
        ),
    ]

    assert build_attendance_area_map(rows) == {
        ("CENTA", "SAD-1"): "leaf-a",
        ("CENTB", "SAD-1"): "leaf-b",
    }
