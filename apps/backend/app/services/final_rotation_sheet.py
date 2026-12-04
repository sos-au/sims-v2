"""Final-rotations export (xlsx) — the "Download final rotations" button.

Colour-coded the same way as the centres' existing manual sheet (a
green/yellow/red "Head and 2nd In-Charge" report):

  1. "Heads & 2ICs"     — current Heads/2nd In-Charges (green), former ones
                          rotating to a different area as a plain sevadar
                          (yellow), and former ones whose seva ended (red).
  2. one sheet per area — that area's final team: staying (white), rotated in
                          from elsewhere (light blue), brand new (green),
                          rotated out to elsewhere (yellow), seva ended (red,
                          at the bottom).
  3. "All Allocations"  — one flat, alphabetical, searchable row per sevadar,
                          same colour coding by action.

openpyxl is imported lazily so the rotation module still imports if the
dependency is somehow missing in an environment.
"""

from __future__ import annotations

from io import BytesIO
from typing import Any

_GREEN = "92D050"
_YELLOW = "FFFF00"
_RED = "FF0000"
_LIGHT_BLUE = "BDD7EE"
_WHITE = "FFFFFF"
_NAVY = "1F3864"
_GRAY = "595959"

_ROLE_LABEL = {
    "HEAD_SEVADAR": "Head",
    "SECOND_INCHARGE": "2nd In-Charge",
    "THIRD_INCHARGE": "3rd In-Charge",
    "RELIEF_SEVADAR": "Relief Sevadar",
    "ASSISTANT_SECRETARY": "Assistant Secretary",
    "TREASURER": "Treasurer",
    "CONVENOR": "Convenor",
    "SECRETARY": "Secretary",
    "NATIONAL_TREASURER": "National Treasurer",
    "CHAIRMAN": "Chairman",
    "REPRESENTATIVE": "Representative",
    "SEVADAR": "Sevadar",
    "SECONDARY": "Secondary",
    "SECONDARY_BEFORE": "Secondary (Before)",
    "SECONDARY_AFTER": "Secondary (After)",
}
_LEAD_ROLES = {"HEAD_SEVADAR", "SECOND_INCHARGE", "THIRD_INCHARGE"}
_ROLE_RANK = {
    "HEAD_SEVADAR": 0,
    "SECOND_INCHARGE": 1,
    "THIRD_INCHARGE": 2,
    "CONVENOR": 3,
    "SECRETARY": 4,
    "ASSISTANT_SECRETARY": 5,
    "NATIONAL_TREASURER": 6,
    "TREASURER": 7,
    "CHAIRMAN": 8,
    "REPRESENTATIVE": 9,
    "RELIEF_SEVADAR": 10,
    "SEVADAR": 11,
    "SECONDARY": 12,
    "SECONDARY_BEFORE": 13,
    "SECONDARY_AFTER": 14,
}


# Matches the rotation board's filter-chip grouping exactly (areas-api.ts
# useAreaNames): most depth-1 areas have one leaf, so the parent name IS the
# assignment (e.g. "Data Team", not its one child "Data Steward"). Only
# Ushering/Crowd Control genuinely holds several distinct teams, so it alone
# expands into its real sub-areas (dropping the empty generic "Ushering" leaf).
_EXPAND_PARENT = "Ushering/Crowd Control"
_EXPAND_EXCLUDE_LEAF = "Ushering"


def area_label(item: dict[str, Any], which: str) -> str | None:
    """Display name for an item's current/proposed area."""
    ref = item.get(f"{which}_area") or {}
    area, sub_area = ref.get("area"), ref.get("sub_area")
    if area == _EXPAND_PARENT and sub_area and sub_area != _EXPAND_EXCLUDE_LEAF:
        return sub_area
    return area


def _final_role(item: dict[str, Any]) -> str | None:
    """The role the person will hold after this cycle, or None if they're
    leaving (DISCONTINUE) or the role isn't set."""
    if item["action"] == "DISCONTINUE":
        return None
    return item.get("proposed_role") or item.get("role")


_SHEET_NAME_BAD_CHARS = set(r"\/?*[]:")


def _safe_sheet_name(name: str, used: set[str]) -> str:
    """Excel sheet names: <=31 chars, no \\/?*[]:, unique, non-blank."""
    cleaned = "".join(c for c in name if c not in _SHEET_NAME_BAD_CHARS).strip() or "Area"
    base = cleaned[:31]
    candidate = base
    n = 2
    while candidate in used:
        suffix = f" ({n})"
        candidate = base[: 31 - len(suffix)] + suffix
        n += 1
    used.add(candidate)
    return candidate


def _items_for_area(area: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        it
        for it in items
        if area_label(it, "current") == area or area_label(it, "proposed") == area
    ]


def build_final_rotation_workbook(cycle_name: str, items: list[dict[str, Any]]) -> BytesIO:
    """items: one dict per proposal, each with first_name/last_name/title/
    mobile/email, action, role (current), proposed_role, current_area/
    proposed_area (each {category, area, sub_area})."""
    import openpyxl

    wb = openpyxl.Workbook()
    _build_heads_sheet(wb.active, cycle_name, items)
    wb.active.title = "Heads & 2ICs"

    # Every area name that appears anywhere (current or proposed side) — one
    # sheet each, so a coordinator can be handed just their own tab.
    areas = sorted(
        {a for it in items for a in (area_label(it, "current"), area_label(it, "proposed")) if a}
    )
    used_names = {"Heads & 2ICs"}
    for area in areas:
        area_items = _items_for_area(area, items)
        if not _area_has_rows(area, area_items):
            continue
        sheet_name = _safe_sheet_name(area, used_names)
        _build_area_sheet(wb.create_sheet(sheet_name), cycle_name, area, area_items)

    _build_all_sheet(wb.create_sheet("All Allocations"), cycle_name, items)

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def build_single_area_workbook(cycle_name: str, area: str, items: list[dict[str, Any]]) -> BytesIO:
    """A single-sheet workbook for just one area — e.g. to send straight to
    that area's coordinator instead of the whole combined workbook."""
    import openpyxl

    wb = openpyxl.Workbook()
    _build_area_sheet(wb.active, cycle_name, area, _items_for_area(area, items))
    wb.active.title = _safe_sheet_name(area, set())

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def _styles():
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    thin = Side(style="thin", color="BFBFBF")
    return {
        "border": Border(left=thin, right=thin, top=thin, bottom=thin),
        "center": Alignment(horizontal="center", vertical="center"),
        "left": Alignment(horizontal="left", vertical="center"),
        "title_font": Font(bold=True, size=13, color=_NAVY),
        "section_font": Font(bold=True, size=11),
        "header_font": Font(bold=True, size=10, color="FFFFFF"),
        "header_fill": PatternFill("solid", fgColor=_NAVY),
        "fill": lambda hexcolor: PatternFill("solid", fgColor=hexcolor),
    }


def _write_row(
    ws,
    row: int,
    values: list[Any],
    fill_hex: str,
    st: dict,
    bold_cols: set[int] | None = None,
):
    from openpyxl.styles import Font

    bold_cols = bold_cols or set()
    for c, v in enumerate(values, start=1):
        cell = ws.cell(row=row, column=c, value=v)
        cell.border = st["border"]
        cell.alignment = st["left"] if c in (1, 3, 4, len(values)) else st["center"]
        cell.fill = st["fill"](fill_hex)
        if c in bold_cols:
            cell.font = Font(bold=True)


def _write_header(ws, row: int, headers: list[str], st: dict):
    for c, h in enumerate(headers, start=1):
        cell = ws.cell(row=row, column=c, value=h)
        cell.font = st["header_font"]
        cell.fill = st["header_fill"]
        cell.alignment = st["center"]
        cell.border = st["border"]


def _set_widths(ws, widths: list[int]):
    from openpyxl.utils import get_column_letter

    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w


def _write_legend(ws, row: int, last_col: int, st: dict, entries: list[tuple[str, str]]) -> None:
    """A small "what does each colour mean" key, written below a sheet's data
    — one swatch + label per row, so the export is self-explanatory without
    needing this source file open next to it."""
    from openpyxl.styles import Font

    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=last_col)
    ws.cell(row=row, column=1, value="Colour key").font = Font(bold=True, size=10, color=_GRAY)
    row += 1
    for fill_hex, label in entries:
        swatch = ws.cell(row=row, column=1, value="")
        swatch.fill = st["fill"](fill_hex)
        swatch.border = st["border"]
        ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=last_col)
        label_cell = ws.cell(row=row, column=2, value=label)
        label_cell.font = Font(size=10, color=_GRAY)
        label_cell.alignment = st["left"]
        row += 1


# ---------------- Sheet 1: Heads & 2ICs ----------------


def _build_heads_sheet(ws, cycle_name: str, items: list[dict[str, Any]]) -> None:
    st = _styles()
    headers = ["Area", "#", "First Name", "Last Name", "Role", "Phone", "Email"]
    last_col = len(headers)

    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=last_col)
    ws["A1"] = f"Sunday Head and 2nd In-Charge — {cycle_name}"
    ws["A1"].font = st["title_font"]
    ws["A1"].alignment = st["left"]

    row = 3

    # Green: everyone who WILL hold a Head/2IC role after this cycle, grouped
    # by their final area, Head before 2nd In-Charge.
    green: dict[str, list[dict[str, Any]]] = {}
    for it in items:
        role = _final_role(it)
        if role in _LEAD_ROLES:
            key = area_label(it, "proposed") or area_label(it, "current") or "—"
            green.setdefault(key, []).append(it)

    def _green_row(area, it, i):
        role = _final_role(it)
        return [
            area if i == 0 else "",
            i + 1,
            it.get("first_name"),
            it.get("last_name"),
            _ROLE_LABEL.get(role, role),
            it.get("mobile"),
            it.get("email"),
        ]

    row = _write_header_and_rows(
        ws,
        row,
        headers,
        st,
        "",
        _GREEN,
        sorted(green.items()),
        row_fn=_green_row,
    )

    row += 2
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=last_col)
    ws.cell(row=row, column=1, value="Sevadar rotated to another area").font = st["section_font"]
    row += 1
    yellow_rows = []
    for it in items:
        was_lead = it.get("role") in _LEAD_ROLES
        if was_lead and it["action"] in ("KEEP", "ROTATE") and _final_role(it) not in _LEAD_ROLES:
            new_area = area_label(it, "proposed") or "—"
            yellow_rows.append((area_label(it, "current") or "—", it, new_area))
    yellow_rows.sort(key=lambda t: (t[0], t[1].get("first_name") or ""))
    for i, (old_area, it, new_area) in enumerate(yellow_rows):
        values = [
            old_area,
            i + 1,
            it.get("first_name"),
            it.get("last_name"),
            new_area,
            it.get("mobile"),
            it.get("email"),
        ]
        bold = {3, 4} if it.get("role") == "HEAD_SEVADAR" else set()
        _write_row(ws, row, values, _YELLOW, st, bold_cols=bold)
        row += 1
    if not yellow_rows:
        ws.cell(row=row, column=1, value="—")
        row += 1

    row += 2
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=last_col)
    ws.cell(row=row, column=1, value="Seva Finished").font = st["section_font"]
    row += 1
    red_rows = [
        it for it in items if it["action"] == "DISCONTINUE" and it.get("role") in _LEAD_ROLES
    ]
    red_rows.sort(key=lambda it: it.get("first_name") or "")
    for i, it in enumerate(red_rows):
        values = [
            i + 1,
            it.get("title"),
            it.get("first_name"),
            it.get("last_name"),
            _ROLE_LABEL.get(it.get("role"), it.get("role")),
            it.get("mobile"),
            it.get("email"),
        ]
        _write_row(ws, row, values, _RED, st)
        row += 1
    if not red_rows:
        ws.cell(row=row, column=1, value="—")
        row += 1

    _write_legend(
        ws,
        row + 2,
        last_col,
        st,
        [
            (_GREEN, "Current Head / 2nd In-Charge"),
            (_YELLOW, "Was Head / 2nd In-Charge, rotating to another area as a sevadar"),
            (_RED, "Was Head / 2nd In-Charge, seva finished"),
        ],
    )

    _set_widths(ws, [24, 5, 16, 18, 16, 16, 30])
    ws.freeze_panes = "A2"


def _write_header_and_rows(ws, row, headers, st, section_title, fill_hex, grouped_items, row_fn):
    """Shared green-table writer: a titled section (optional) then per-area
    Head-then-2IC rows, coloured `fill_hex`."""
    for area, its in grouped_items:
        its_sorted = sorted(its, key=lambda it: _ROLE_RANK.get(_final_role(it), 9))
        for i, it in enumerate(its_sorted):
            bold = {3, 4, 5, 6, 7} if _final_role(it) == "HEAD_SEVADAR" else set()
            _write_row(ws, row, row_fn(area, it, i), fill_hex, st, bold_cols=bold)
            row += 1
    return row


# ---------------- One sheet per area ----------------


def _area_buckets(area: str, items: list[dict[str, Any]]):
    stay = [it for it in items if it["action"] == "KEEP" and area_label(it, "current") == area]
    rotated_in = [
        it
        for it in items
        if it["action"] == "ROTATE"
        and area_label(it, "proposed") == area
        and area_label(it, "current") != area
    ]
    new_here = [it for it in items if it["action"] == "NEW" and area_label(it, "proposed") == area]
    rotated_out = [
        it
        for it in items
        if it["action"] == "ROTATE"
        and area_label(it, "current") == area
        and area_label(it, "proposed") != area
    ]
    discontinued = [
        it for it in items if it["action"] == "DISCONTINUE" and area_label(it, "current") == area
    ]
    return stay, rotated_in, new_here, rotated_out, discontinued


def _area_has_rows(area: str, items: list[dict[str, Any]]) -> bool:
    return any(bucket for bucket in _area_buckets(area, items))


def _build_area_sheet(ws, cycle_name: str, area: str, items: list[dict[str, Any]]) -> None:
    st = _styles()
    headers = ["#", "First Name", "Last Name", "Role", "Phone", "Email", "Note"]
    last_col = len(headers)
    stay, rotated_in, new_here, rotated_out, discontinued = _area_buckets(area, items)
    total = len(stay) + len(rotated_in) + len(new_here)

    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=last_col)
    ws["A1"] = f"{area} — {cycle_name}  ({total} on final team)"
    ws["A1"].font = st["title_font"]
    ws["A1"].alignment = st["left"]

    def role_of(it):
        r = _final_role(it) or it.get("role")
        return _ROLE_LABEL.get(r, r)

    def row_vals(it, note, number=None):
        # Only the final team (staying/rotated-in/new) gets a running number —
        # people leaving this area (rotated out or seva finished) are no
        # longer counted as part of it, so their # column stays blank.
        return [
            number,
            it.get("first_name"),
            it.get("last_name"),
            role_of(it),
            it.get("mobile"),
            it.get("email"),
            note,
        ]

    def by_name(it):
        return it.get("first_name") or ""

    def is_lead(it):
        return (_final_role(it) or it.get("role")) in _LEAD_ROLES

    # Heads/2nd In-Charges sort to the top of this area's ONGOING team — even
    # if they're rotating in from elsewhere — while keeping each row's own
    # colour (white/light-blue/green). People who are LEAVING this area
    # (rotated out, yellow; seva finished, red) are not part of that team, so
    # they stay in their own blocks at the bottom, sorted by name only —
    # being a lead doesn't move them up if they're on their way out.
    def rotated_in_note(it):
        return f"from {area_label(it, 'current') or 'waitlist'}"

    def rotated_out_note(it):
        return f"to {area_label(it, 'proposed') or '—'}"

    team = (
        [(it, "", _WHITE, 0) for it in stay]
        + [(it, rotated_in_note(it), _LIGHT_BLUE, 1) for it in rotated_in]
        + [(it, "new", _GREEN, 2) for it in new_here]
    )

    # Leads sort first by role (Head, then 2nd In-Charge) regardless of
    # category, then by category/name; everyone else keeps the plain
    # category-then-name order.
    def team_role_rank(t):
        return _ROLE_RANK.get(_final_role(t[0]) or t[0].get("role"), 9)

    leads = sorted(
        (t for t in team if is_lead(t[0])),
        key=lambda t: (team_role_rank(t), t[3], by_name(t[0])),
    )
    non_leads = sorted((t for t in team if not is_lead(t[0])), key=lambda t: (t[3], by_name(t[0])))
    team = leads + non_leads

    row = 3
    _write_header(ws, row, headers, st)
    row += 1

    for i, (it, note, fill, _cat) in enumerate(team):
        _write_row(ws, row, row_vals(it, note, i + 1), fill, st)
        row += 1
    for it in sorted(rotated_out, key=by_name):
        _write_row(ws, row, row_vals(it, rotated_out_note(it)), _YELLOW, st)
        row += 1
    for it in sorted(discontinued, key=by_name):
        _write_row(ws, row, row_vals(it, "seva finished"), _RED, st)
        row += 1

    _write_legend(
        ws,
        row + 2,
        last_col,
        st,
        [
            (_WHITE, "Staying in this area"),
            (_LIGHT_BLUE, "Rotated in from another area"),
            (_GREEN, "New (from waitlist)"),
            (_YELLOW, "Rotating to another area"),
            (_RED, "Seva finished"),
        ],
    )

    _set_widths(ws, [5, 16, 18, 16, 16, 30, 16])
    ws.freeze_panes = "B4"


# ---------------- Sheet 3: All Allocations ----------------


def _build_all_sheet(ws, cycle_name: str, items: list[dict[str, Any]]) -> None:
    st = _styles()
    headers = [
        "#",
        "Title",
        "First Name",
        "Last Name",
        "Current Area",
        "New Area",
        "Action",
        "Role",
        "Phone",
        "Email",
    ]
    last_col = len(headers)
    color_by_action = {"KEEP": _WHITE, "ROTATE": _YELLOW, "NEW": _GREEN, "DISCONTINUE": _RED}
    action_label = {
        "KEEP": "Staying",
        "ROTATE": "Rotating",
        "NEW": "New",
        "DISCONTINUE": "Seva finished",
    }

    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=last_col)
    ws["A1"] = f"All Final Allocations — {cycle_name}"
    ws["A1"].font = st["title_font"]
    ws["A1"].alignment = st["left"]

    _write_header(ws, 3, headers, st)
    row = 4

    ordered = sorted(items, key=lambda it: (it.get("last_name") or "", it.get("first_name") or ""))
    for i, it in enumerate(ordered):
        role = _final_role(it) or it.get("role")
        _write_row(
            ws,
            row,
            [
                i + 1,
                it.get("title"),
                it.get("first_name"),
                it.get("last_name"),
                area_label(it, "current") or "—",
                area_label(it, "proposed") or "—",
                action_label.get(it["action"], it["action"]),
                _ROLE_LABEL.get(role, role),
                it.get("mobile"),
                it.get("email"),
            ],
            color_by_action.get(it["action"], _WHITE),
            st,
        )
        row += 1

    _write_legend(
        ws,
        row + 2,
        last_col,
        st,
        [
            (_WHITE, "Staying"),
            (_YELLOW, "Rotating to another area"),
            (_GREEN, "New (from waitlist)"),
            (_RED, "Seva finished"),
        ],
    )

    ws.freeze_panes = "A4"
    _set_widths(ws, [5, 7, 16, 18, 20, 20, 13, 16, 16, 30])
