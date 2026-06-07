"""Rotation lead-feedback spreadsheet (xlsx) — generation + parsing.

Format (matches the centres' existing sheets):
  row 1: title, row 2: ratings legend, row 4: header, rows 5+: one per sevadar.
Columns: S.No, Title, First Name, Last Name, Sevadar ID, six 1-5 ratings,
Available on Wednesday?, continue?, leave planned?, Comments.

openpyxl is imported lazily inside the functions so the rotation module still
imports if the dependency is somehow missing in an environment.
"""

from __future__ import annotations

from io import BytesIO
from typing import Any

HEADERS = [
    "S.No.",
    "Title",
    "First Name",
    "Last Name",
    "Sevadar ID",
    "Attendance",
    "Punctuality",
    "Follow Instructions",
    "Responsible",
    "Team Player",
    "Takes Initiative",
    "Available on Wednesday?",
    "Would you like to continue seva if given opportunity?",
    "Any leave planned over next 6 months?",
    "Comments",
]

# normalized header -> (kind, RotationLeadFeedback field)
_FIELD_COLS: dict[str, tuple[str, str]] = {
    "attendance": ("rating", "rating_attendance"),
    "punctuality": ("rating", "rating_punctuality"),
    "follow instructions": ("rating", "rating_follows_instructions"),
    "responsible": ("rating", "rating_responsible"),
    "team player": ("rating", "rating_team_player"),
    "takes initiative": ("rating", "rating_takes_initiative"),
    "available on wednesday?": ("bool", "can_attend_wednesday"),
    "would you like to continue seva if given opportunity?": ("bool", "wants_to_continue"),
    "any leave planned over next 6 months?": ("bool", "leave_planned"),
    "comments": ("text", "comments"),
}
_ID_COLS = {"first name": "first", "last name": "last", "sevadar id": "sid"}


def _norm(v: Any) -> str:
    return " ".join(str(v if v is not None else "").strip().lower().split())


def _to_rating(v: Any) -> int | None:
    try:
        n = int(float(v))
    except (TypeError, ValueError):
        return None
    return n if 1 <= n <= 5 else None


def _to_bool(v: Any) -> bool | None:
    s = _norm(v)
    if s in ("yes", "y", "true", "1"):
        return True
    if s in ("no", "n", "false", "0"):
        return False
    return None


def build_feedback_workbook(rows: list[dict], area_name: str) -> BytesIO:
    """rows: [{title, first_name, last_name, sevadar_id}] — rating cols left blank."""
    import openpyxl
    from openpyxl.styles import Font
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Feedback"
    ws["A1"] = f"Sevadars Feedback — {area_name}"
    ws["A1"].font = Font(bold=True, size=13)
    ws["A2"] = "Ratings: 1 = Lowest   5 = Highest   |   Yes / No for all other columns"
    for c, h in enumerate(HEADERS, start=1):
        ws.cell(row=4, column=c, value=h).font = Font(bold=True)
    for i, r in enumerate(rows):
        rr = 5 + i
        ws.cell(row=rr, column=1, value=i + 1)
        ws.cell(row=rr, column=2, value=r.get("title"))
        ws.cell(row=rr, column=3, value=r.get("first_name"))
        ws.cell(row=rr, column=4, value=r.get("last_name"))
        ws.cell(row=rr, column=5, value=r.get("sevadar_id"))
    last = 4 + len(rows)
    if rows:
        dv_rating = DataValidation(type="whole", operator="between", formula1="1", formula2="5", allow_blank=True)
        dv_yn = DataValidation(type="list", formula1='"Yes,No"', allow_blank=True)
        ws.add_data_validation(dv_rating)
        ws.add_data_validation(dv_yn)
        dv_rating.add(f"F5:K{last}")  # the six 1-5 ratings
        dv_yn.add(f"L5:N{last}")  # Wednesday / continue / leave planned
    widths = {"A": 6, "B": 7, "C": 16, "D": 16, "E": 12, "F": 11, "G": 11, "H": 16,
              "I": 12, "J": 12, "K": 13, "L": 20, "M": 36, "N": 30, "O": 28}
    for col, w in widths.items():
        ws.column_dimensions[col].width = w
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def parse_feedback_workbook(content: bytes) -> list[dict]:
    """Return [{first, last, sid, fields:{model_field: value}}] for each data row;
    ``fields`` holds only the non-empty feedback values."""
    import openpyxl

    wb = openpyxl.load_workbook(BytesIO(content), data_only=True)
    ws = wb.active
    grid = list(ws.iter_rows(values_only=True))

    header_idx = None
    for i, row in enumerate(grid):
        norm = {_norm(c) for c in row if c is not None}
        if "first name" in norm and "sevadar id" in norm:
            header_idx = i
            break
    if header_idx is None:
        return []

    header = grid[header_idx]
    field_at: dict[int, tuple[str, str]] = {}
    id_at: dict[int, str] = {}
    for ci, h in enumerate(header):
        n = _norm(h)
        if n in _FIELD_COLS:
            field_at[ci] = _FIELD_COLS[n]
        elif n in _ID_COLS:
            id_at[ci] = _ID_COLS[n]

    out: list[dict] = []
    for row in grid[header_idx + 1:]:
        if row is None:
            continue
        ident = {"first": None, "last": None, "sid": None}
        for ci, role in id_at.items():
            v = row[ci] if ci < len(row) else None
            ident[role] = str(v).strip() if v is not None else None
        if not any(ident.values()):
            continue
        fields: dict[str, Any] = {}
        for ci, (kind, fld) in field_at.items():
            v = row[ci] if ci < len(row) else None
            if v is None or (isinstance(v, str) and not v.strip()):
                continue
            pv = _to_rating(v) if kind == "rating" else _to_bool(v) if kind == "bool" else (str(v).strip() or None)
            if pv is not None:
                fields[fld] = pv
        out.append({**ident, "fields": fields})
    return out
