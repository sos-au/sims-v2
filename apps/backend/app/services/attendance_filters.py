"""Seva filters shared by the attendance dashboard and the attendance report.

Each clause expects the attendance row aliased ``att`` and binds a fixed
parameter name, so both screens filter the same way.
"""

from __future__ import annotations

# Match attendance stamped with this area, OR sevadars with an ACTIVE seva at
# this node / under it. Many migrated attendance rows have a null
# seva_area_id even when the sevadar is assigned to the area. Binds :area.
SEVA_AREA_CLAUSE = (
    "(att.seva_area_id = :area OR EXISTS ("
    "SELECT 1 FROM seva s JOIN seva_area leaf ON leaf.id = s.seva_area_id "
    "LEFT JOIN seva_area p1 ON p1.id = leaf.parent_id "
    "LEFT JOIN seva_area p2 ON p2.id = p1.parent_id "
    "WHERE s.sevadar_id = att.sevadar_id AND s.status = 'ACTIVE' "
    "AND (leaf.id = :area OR p1.id = :area OR p2.id = :area)))"
)

# Sevadars with an ACTIVE seva under this event type's area tree.
# Binds :event_type_id.
EVENT_TYPE_CLAUSE = (
    "EXISTS (SELECT 1 FROM seva s JOIN seva_area leaf ON leaf.id = s.seva_area_id "
    "WHERE s.sevadar_id = att.sevadar_id AND s.status = 'ACTIVE' "
    "AND leaf.event_type_id = :event_type_id)"
)


def category_clause(*, with_event_type: bool) -> str:
    """Sevadars with an ACTIVE seva under this category. Binds :cat.

    Walk the area tree (leaf -> area -> category) so it works whether the seva
    sits at depth 2, 1 or 0, and matches every depth-0 node sharing the
    category name. With an event type, the match is narrowed to that event
    type's tree and also binds :event_type_id.
    """
    return (
        "EXISTS (SELECT 1 FROM seva s JOIN seva_area leaf ON leaf.id = s.seva_area_id "
        "LEFT JOIN seva_area p1 ON p1.id = leaf.parent_id "
        "LEFT JOIN seva_area p2 ON p2.id = p1.parent_id "
        "WHERE s.sevadar_id = att.sevadar_id AND s.status = 'ACTIVE' "
        "AND ((leaf.depth = 2 AND p2.name = :cat) OR (leaf.depth = 1 AND p1.name = :cat) "
        "OR (leaf.depth = 0 AND leaf.name = :cat))"
        + (" AND leaf.event_type_id = :event_type_id" if with_event_type else "")
        + ")"
    )
