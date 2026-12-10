"""Custom Reports — dashboard tabs, query usage, cascades, schema reference.

Covers the tab model introduced by the Custom Reports redesign: every card
lives on a tab, adding a card without a tab creates one named after the
query, moving/removing the last card of a tab prunes it, deleting a query
removes its cards, and the query list reports where each query is used.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlmodel import Session, select

from app.api.routes import reports_dashboard as reports_dashboard_routes
from app.models.audit_log import AuditLog
from app.models.centre import Centre
from app.models.role_enum import Role, permission_id
from app.models.user import Role as RoleModel
from app.models.user import RolePermission, User, UserCentreRole

API = "/api/v1/reports/dashboard"
pytestmark = [pytest.mark.unit, pytest.mark.authorisation_unit]


@pytest.fixture(autouse=True)
def _scratch_query_database(monkeypatch):
    """Run report SQL against a scratch database, not whatever DB_URL points at."""
    monkeypatch.setattr(
        reports_dashboard_routes, "_make_readonly_engine", lambda: create_engine("sqlite://")
    )


def _make_user(session: Session, username: str, role: Role = Role.NATIONAL_ADMIN) -> User:
    centre = Centre(name=f"Centre {username}", code=username.upper()[:10], state="VIC")
    session.add(centre)
    session.commit()
    user = User(username=username, email=f"{username}@sims.org.au")
    session.add(user)
    session.commit()
    session.refresh(user)
    role_row = session.exec(select(RoleModel).where(RoleModel.name == role.value)).one()
    national = role_row.is_national
    session.add(
        UserCentreRole(
            user_id=user.id, role_id=role_row.id, centre_id=None if national else centre.id
        )
    )
    session.commit()
    return user


def _make_query(client, name: str = "Sevadars by centre") -> dict:
    resp = client.post(
        f"{API}/queries",
        json={"name": name, "sql": "SELECT 1 AS n", "description": None},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _make_dashboard(client, name: str = "Overview") -> dict:
    resp = client.post(f"{API}/dashboards", json={"name": name, "description": None})
    assert resp.status_code == 201, resp.text
    return resp.json()


def _add_card(client, dashboard_id: str, query_id: str, **extra) -> dict:
    resp = client.post(
        f"{API}/dashboards/{dashboard_id}/cards",
        json={"saved_query_id": query_id, "chart_type": "table", **extra},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _get_dashboard(client, dashboard_id: str) -> dict:
    resp = client.get(f"{API}/dashboards/{dashboard_id}")
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_add_card_without_tab_gets_own_tab_named_after_query(authz_client, session) -> None:
    authz_client.set_user(_make_user(session, "tab-default"))
    query = _make_query(authz_client)
    dashboard = _make_dashboard(authz_client)

    card = _add_card(authz_client, dashboard["id"], query["id"])
    assert card["tab_id"]

    detail = _get_dashboard(authz_client, dashboard["id"])
    assert len(detail["tabs"]) == 1
    tab = detail["tabs"][0]
    assert tab["id"] == card["tab_id"]
    assert tab["name"] == "Sevadars by centre"
    assert [c["id"] for c in tab["cards"]] == [card["id"]]
    assert [c["id"] for c in detail["cards"]] == [card["id"]]


def test_add_card_to_existing_tab_and_named_new_tab(authz_client, session) -> None:
    authz_client.set_user(_make_user(session, "tab-join"))
    q1 = _make_query(authz_client, "Query one")
    q2 = _make_query(authz_client, "Query two")
    dashboard = _make_dashboard(authz_client)

    first = _add_card(authz_client, dashboard["id"], q1["id"])
    second = _add_card(authz_client, dashboard["id"], q2["id"], tab_id=first["tab_id"])
    assert second["tab_id"] == first["tab_id"]

    third = _add_card(authz_client, dashboard["id"], q2["id"], tab_id="new", tab_name="Custom tab")
    assert third["tab_id"] != first["tab_id"]

    detail = _get_dashboard(authz_client, dashboard["id"])
    assert [t["name"] for t in detail["tabs"]] == ["Query one", "Custom tab"]
    assert len(detail["tabs"][0]["cards"]) == 2
    assert len(detail["tabs"][1]["cards"]) == 1


def test_add_card_with_unknown_tab_is_404(authz_client, session) -> None:
    authz_client.set_user(_make_user(session, "tab-404"))
    query = _make_query(authz_client)
    dashboard = _make_dashboard(authz_client)
    resp = authz_client.post(
        f"{API}/dashboards/{dashboard['id']}/cards",
        json={"saved_query_id": query["id"], "tab_id": "missing-tab"},
    )
    assert resp.status_code == 404


def test_tab_create_rename_reorder_delete(authz_client, session) -> None:
    authz_client.set_user(_make_user(session, "tab-crud"))
    q1 = _make_query(authz_client, "Alpha query")
    q2 = _make_query(authz_client, "Beta query")
    dashboard = _make_dashboard(authz_client)
    _add_card(authz_client, dashboard["id"], q1["id"])
    _add_card(authz_client, dashboard["id"], q2["id"])

    resp = authz_client.post(f"{API}/dashboards/{dashboard['id']}/tabs", json={"name": "Extra"})
    assert resp.status_code == 201, resp.text
    extra = resp.json()
    assert extra["position"] == 2

    resp = authz_client.patch(
        f"{API}/dashboards/{dashboard['id']}/tabs/{extra['id']}",
        json={"name": "Renamed", "position": 0},
    )
    assert resp.status_code == 200, resp.text
    detail = _get_dashboard(authz_client, dashboard["id"])
    assert [t["name"] for t in detail["tabs"]] == ["Renamed", "Alpha query", "Beta query"]

    # Deleting a tab removes its cards with it.
    beta_tab = detail["tabs"][2]
    resp = authz_client.delete(f"{API}/dashboards/{dashboard['id']}/tabs/{beta_tab['id']}")
    assert resp.status_code == 204
    detail = _get_dashboard(authz_client, dashboard["id"])
    assert [t["name"] for t in detail["tabs"]] == ["Renamed", "Alpha query"]
    assert len(detail["cards"]) == 1


def test_move_card_to_existing_tab_prunes_empty_tab(authz_client, session) -> None:
    authz_client.set_user(_make_user(session, "tab-move"))
    q1 = _make_query(authz_client, "First")
    q2 = _make_query(authz_client, "Second")
    dashboard = _make_dashboard(authz_client)
    card1 = _add_card(authz_client, dashboard["id"], q1["id"])
    card2 = _add_card(authz_client, dashboard["id"], q2["id"])

    resp = authz_client.put(
        f"{API}/dashboards/{dashboard['id']}/cards/{card1['id']}",
        json={"tab_id": card2["tab_id"]},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["tab_id"] == card2["tab_id"]

    detail = _get_dashboard(authz_client, dashboard["id"])
    assert len(detail["tabs"]) == 1
    assert detail["tabs"][0]["name"] == "Second"
    assert len(detail["tabs"][0]["cards"]) == 2


def test_move_card_to_new_tab_and_remove_prunes(authz_client, session) -> None:
    authz_client.set_user(_make_user(session, "tab-move-new"))
    q1 = _make_query(authz_client, "Solo")
    dashboard = _make_dashboard(authz_client)
    card = _add_card(authz_client, dashboard["id"], q1["id"])

    resp = authz_client.put(
        f"{API}/dashboards/{dashboard['id']}/cards/{card['id']}", json={"tab_id": "new"}
    )
    assert resp.status_code == 200, resp.text
    new_tab_id = resp.json()["tab_id"]
    assert new_tab_id != card["tab_id"]

    detail = _get_dashboard(authz_client, dashboard["id"])
    assert [t["id"] for t in detail["tabs"]] == [new_tab_id]

    resp = authz_client.delete(f"{API}/dashboards/{dashboard['id']}/cards/{card['id']}")
    assert resp.status_code == 204
    detail = _get_dashboard(authz_client, dashboard["id"])
    assert detail["tabs"] == []
    assert detail["cards"] == []


def test_card_position_is_insert_index_within_tab(authz_client, session) -> None:
    authz_client.set_user(_make_user(session, "tab-order"))
    dashboard = _make_dashboard(authz_client)
    cards: list[dict] = []
    for name in ("One", "Two", "Three"):
        q = _make_query(authz_client, name)
        cards.append(
            _add_card(
                authz_client, dashboard["id"], q["id"], tab_id=cards[0]["tab_id"] if cards else None
            )
        )

    # Move the third card to the front of its tab.
    resp = authz_client.put(
        f"{API}/dashboards/{dashboard['id']}/cards/{cards[2]['id']}", json={"position": 0}
    )
    assert resp.status_code == 200, resp.text
    detail = _get_dashboard(authz_client, dashboard["id"])
    names = [c["saved_query"]["name"] for c in detail["tabs"][0]["cards"]]
    assert names == ["Three", "One", "Two"]
    assert [c["position"] for c in detail["tabs"][0]["cards"]] == [0, 1, 2]


def test_query_usage_and_delete_cascade(authz_client, session) -> None:
    authz_client.set_user(_make_user(session, "tab-usage"))
    query = _make_query(authz_client)
    dashboard = _make_dashboard(authz_client)
    _add_card(authz_client, dashboard["id"], query["id"], chart_type="bar")

    resp = authz_client.get(f"{API}/queries/{query['id']}")
    assert resp.status_code == 200
    used_on = resp.json()["used_on"]
    assert len(used_on) == 1
    assert used_on[0]["dashboard_id"] == dashboard["id"]
    assert used_on[0]["dashboard_name"] == "Overview"
    assert used_on[0]["chart_type"] == "bar"

    listed = authz_client.get(f"{API}/queries").json()
    assert listed[0]["used_on"][0]["dashboard_id"] == dashboard["id"]

    dashboards = authz_client.get(f"{API}/dashboards").json()
    assert dashboards[0]["card_count"] == 1
    assert dashboards[0]["card_names"] == ["Sevadars by centre"]

    resp = authz_client.delete(f"{API}/queries/{query['id']}")
    assert resp.status_code == 204
    detail = _get_dashboard(authz_client, dashboard["id"])
    assert detail["tabs"] == []
    assert detail["cards"] == []
    assert authz_client.get(f"{API}/queries").json() == []


def test_schema_endpoint_lists_tables_without_alembic(authz_client, session) -> None:
    authz_client.set_user(_make_user(session, "tab-schema"))
    resp = authz_client.get(f"{API}/schema")
    assert resp.status_code == 200, resp.text
    tables = {t["name"]: t["columns"] for t in resp.json()}
    assert "saved_query" in tables
    assert "sql" in tables["saved_query"]
    assert "dashboard_tab" in tables
    assert "alembic_version" not in tables


def test_viewer_can_read_but_not_write_tabs(authz_client, session) -> None:
    writer = _make_user(session, "tab-writer")
    authz_client.set_user(writer)
    dashboard = _make_dashboard(authz_client)

    viewer = _make_user(session, "tab-viewer", role=Role.VIEWER)
    authz_client.set_user(viewer)
    assert authz_client.get(f"{API}/dashboards").status_code == 200
    resp = authz_client.post(f"{API}/dashboards/{dashboard['id']}/tabs", json={"name": "Nope"})
    assert resp.status_code == 403


def _custom_role_user(session: Session, username: str, codes: tuple[str, ...], *, national=True):
    user = User(username=username, email=f"{username}@sims.org.au")
    session.add(user)
    centre = Centre(name=f"Centre {username}", code=username.upper()[:10], state="VIC")
    session.add(centre)
    session.flush()
    role = RoleModel(
        name=f"CUSTOM_{username.upper()}",
        label=username,
        label_key=username,
        is_system=False,
        is_national=national,
        owner_centre_id=None if national else centre.id,
    )
    session.add(role)
    session.flush()
    for code in codes:
        session.add(RolePermission(role_id=role.id, permission_id=permission_id(code)))
    session.add(
        UserCentreRole(user_id=user.id, role_id=role.id, centre_id=None if national else centre.id)
    )
    session.commit()
    return user


def test_dashboard_delete_needs_its_own_permission(authz_client, session) -> None:
    authz_client.set_user(_make_user(session, "del-admin"))
    dashboard = _make_dashboard(authz_client)
    editor = _custom_role_user(
        session, "dash-editor", ("reports.dashboard.read", "reports.dashboard.write")
    )
    authz_client.set_user(editor)
    assert (
        authz_client.put(
            f"{API}/dashboards/{dashboard['id']}", json={"name": "Renamed"}
        ).status_code
        == 200
    )
    assert authz_client.delete(f"{API}/dashboards/{dashboard['id']}").status_code == 403
    remover = _custom_role_user(session, "dash-remover", ("reports.dashboard.delete",))
    authz_client.set_user(remover)
    assert authz_client.delete(f"{API}/dashboards/{dashboard['id']}").status_code == 204


def test_custom_report_permissions_are_separate(authz_client, session) -> None:
    authz_client.set_user(_make_user(session, "rep-admin"))
    query = _make_query(authz_client)
    qid = query["id"]
    reader = _custom_role_user(session, "rep-reader", ("reports.custom_report.read",))
    authz_client.set_user(reader)
    assert authz_client.get(f"{API}/queries").status_code == 200
    assert authz_client.post(f"{API}/queries/{qid}/run").status_code == 200
    assert (
        authz_client.post(f"{API}/queries", json={"name": "x", "sql": "SELECT 1"}).status_code
        == 403
    )
    assert (
        authz_client.post(f"{API}/queries/run", json={"name": "x", "sql": "SELECT 1"}).status_code
        == 403
    )
    assert authz_client.put(f"{API}/queries/{qid}", json={"name": "y"}).status_code == 403
    assert authz_client.delete(f"{API}/queries/{qid}").status_code == 403
    writer = _custom_role_user(session, "rep-writer", ("reports.custom_report.write",))
    authz_client.set_user(writer)
    assert authz_client.put(f"{API}/queries/{qid}", json={"name": "y"}).status_code == 200
    assert authz_client.delete(f"{API}/queries/{qid}").status_code == 403
    remover = _custom_role_user(session, "rep-remover", ("reports.custom_report.delete",))
    authz_client.set_user(remover)
    assert authz_client.delete(f"{API}/queries/{qid}").status_code == 204


def test_dashboard_viewer_runs_only_queries_on_a_dashboard(authz_client, session) -> None:
    authz_client.set_user(_make_user(session, "run-admin"))
    pinned = _make_query(authz_client, "Pinned")
    loose = _make_query(authz_client, "Loose")
    dashboard = _make_dashboard(authz_client)
    _add_card(authz_client, dashboard["id"], pinned["id"])
    viewer = _make_user(session, "run-viewer", role=Role.VIEWER)
    authz_client.set_user(viewer)
    assert authz_client.get(f"{API}/queries").status_code == 403
    assert authz_client.post(f"{API}/queries/{pinned['id']}/run").status_code == 200
    assert authz_client.post(f"{API}/queries/{loose['id']}/run").status_code == 403


def test_centre_admin_cannot_write_or_delete_custom_reports(authz_client, session) -> None:
    authz_client.set_user(_make_user(session, "ca-admin"))
    query = _make_query(authz_client)
    authz_client.set_user(_make_user(session, "ca-centre", role=Role.CENTRE_ADMIN))
    assert authz_client.get(f"{API}/queries").status_code == 200
    assert (
        authz_client.post(f"{API}/queries", json={"name": "x", "sql": "SELECT 1"}).status_code
        == 403
    )
    assert authz_client.delete(f"{API}/queries/{query['id']}").status_code == 403
    assert _make_dashboard(authz_client, "Centre board")["id"]


def test_national_only_custom_report_permissions_are_ignored_on_centre_roles(
    authz_client, session
) -> None:
    authz_client.set_user(_make_user(session, "no-admin"))
    centre_role = _custom_role_user(
        session,
        "no-centre",
        ("reports.custom_report.read", "reports.custom_report.write"),
        national=False,
    )
    authz_client.set_user(centre_role)
    assert authz_client.get(f"{API}/queries").status_code == 200
    assert (
        authz_client.post(f"{API}/queries", json={"name": "x", "sql": "SELECT 1"}).status_code
        == 403
    )


def _audit(session: Session, action: str) -> list[AuditLog]:
    return list(session.exec(select(AuditLog).where(AuditLog.action == action)).all())


def test_export_downloads_csv_and_is_audited(authz_client, session) -> None:
    authz_client.set_user(_make_user(session, "exp-admin"))
    resp = authz_client.post(
        f"{API}/queries",
        json={"name": "Totals: Q1", "sql": "SELECT 1 AS n, '=1+1' AS formula", "description": None},
    )
    qid = resp.json()["id"]
    export = authz_client.get(f"{API}/queries/{qid}/export")
    assert export.status_code == 200
    assert export.headers["content-type"].startswith("text/csv")
    assert 'filename="custom-report-totals-q1-' in export.headers["content-disposition"]
    assert export.text.splitlines() == ["n,formula", "1,'=1+1"]
    assert len(_audit(session, "reports.custom_report.export")) == 1


def test_export_is_never_implied_by_read_or_write(authz_client, session) -> None:
    authz_client.set_user(_make_user(session, "exp-owner"))
    qid = _make_query(authz_client)["id"]
    holder = _custom_role_user(
        session,
        "exp-rw",
        ("reports.custom_report.read", "reports.custom_report.write", "reports.dashboard.read"),
    )
    authz_client.set_user(holder)
    assert authz_client.get(f"{API}/queries/{qid}/export").status_code == 403
    assert len(_audit(session, "reports.custom_report.export.denied")) == 1
    exporter = _custom_role_user(session, "exp-only", ("reports.custom_report.export",))
    authz_client.set_user(exporter)
    assert authz_client.get(f"{API}/queries/{qid}/export").status_code == 200
    assert authz_client.get(f"{API}/queries/missing/export").status_code == 404


def test_failed_export_is_audited(authz_client, session) -> None:
    authz_client.set_user(_make_user(session, "exp-fail"))
    qid = authz_client.post(
        f"{API}/queries",
        json={"name": "Broken", "sql": "SELECT * FROM no_such_table", "description": None},
    ).json()["id"]
    assert authz_client.get(f"{API}/queries/{qid}/export").status_code == 400
    assert len(_audit(session, "reports.custom_report.export.failed")) == 1


def test_dashboard_viewers_do_not_receive_report_sql(authz_client, session) -> None:
    authz_client.set_user(_make_user(session, "sql-admin"))
    query = _make_query(authz_client)
    dashboard = _make_dashboard(authz_client)
    _add_card(authz_client, dashboard["id"], query["id"])
    assert (
        authz_client.get(f"{API}/dashboards/{dashboard['id']}").json()["tabs"][0]["cards"][0][
            "saved_query"
        ]["sql"]
        == "SELECT 1 AS n"
    )

    viewer = _custom_role_user(session, "sql-viewer", ("reports.dashboard.read",))
    authz_client.set_user(viewer)
    body = authz_client.get(f"{API}/dashboards/{dashboard['id']}").json()
    assert body["tabs"][0]["cards"][0]["saved_query"]["sql"] == ""
    assert body["cards"][0]["saved_query"]["sql"] == ""
    assert body["tabs"][0]["cards"][0]["saved_query"]["name"] == query["name"]

    builder = _custom_role_user(
        session, "sql-builder", ("reports.dashboard.read", "reports.dashboard.write")
    )
    authz_client.set_user(builder)
    listed = authz_client.get(f"{API}/queries").json()
    assert listed[0]["name"] == query["name"] and listed[0]["sql"] == ""
