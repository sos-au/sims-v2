"""Phone-tree participant selection and encrypted workbook round trip."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import string
from base64 import urlsafe_b64encode
from io import BytesIO
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile

import msoffcrypto
from cryptography.fernet import Fernet
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Protection, Side
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.datavalidation import DataValidation
from sqlalchemy import text
from sqlmodel import Session

from app.core.config import settings
from app.core.paths import LOCAL_DIR
from app.models.phone_tree import (
    PhoneTreeAssignment,
    PhoneTreeCaller,
    PhoneTreeCampaign,
    PhoneTreeTeam,
)
from app.services.people_search import build_search_clauses

WORKBOOK_FORMAT = "SIMS_PHONE_TREE_V1"
PHONE_CALL_STATUSES = (
    "Yes - Message Delivered Successfully",
    "Yes - Message Delivered on Voicemail",
    "Switched Off",
    "Out of Service - Call couldn't be Connected",
    "Wrong Number",
    "Number Disconnected/Number Doesn't Exist",
    "Incoming call restrictions",
    "Moved Overseas",
    "Moved Interstate",
    "Opt-Out (No longer interested in receiving calls)",
    "Opt-Out (Passed away)",
    "Didn't answer",
    "No active Voicemail",
)

_NAVY = "1F3864"
_BLUE = "4472C4"
_PALE_BLUE = "D9EAF7"
_THIN = Side(style="thin", color="BFBFBF")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)
_LOCAL_KEY_PATH = LOCAL_DIR / ".phone-tree-encryption-key"


def _encryption_material() -> bytes:
    configured = settings.PHONE_TREE_ENCRYPTION_KEY.strip()
    if configured:
        return configured.encode("utf-8")

    try:
        material = _LOCAL_KEY_PATH.read_bytes()
    except FileNotFoundError:
        _LOCAL_KEY_PATH.parent.mkdir(parents=True, exist_ok=True)
        material = secrets.token_bytes(32)
        try:
            descriptor = os.open(
                _LOCAL_KEY_PATH,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                0o600,
            )
        except FileExistsError:
            material = _LOCAL_KEY_PATH.read_bytes()
        else:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(material)
                stream.flush()
                os.fsync(stream.fileno())
    if len(material) < 32:
        raise RuntimeError("Phone-tree encryption key material is invalid")
    return material


def _cipher() -> Fernet:
    key = urlsafe_b64encode(hashlib.sha256(_encryption_material()).digest())
    return Fernet(key)


def encrypt_password(password: str) -> str:
    return _cipher().encrypt(password.encode("utf-8")).decode("ascii")


def decrypt_password(ciphertext: str) -> str:
    return _cipher().decrypt(ciphertext.encode("ascii")).decode("utf-8")


def generate_workbook_password(length: int = 14) -> str:
    alphabet = string.ascii_letters + string.digits
    while True:
        value = "".join(secrets.choice(alphabet) for _ in range(length))
        if (
            any(c.islower() for c in value)
            and any(c.isupper() for c in value)
            and any(c.isdigit() for c in value)
        ):
            return value


def safe_filename(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", value.strip()).strip("_")
    return cleaned[:60] or "caller"


def select_participants(
    db: Session,
    *,
    centre_id: str,
    filters: dict[str, Any],
    selected_ids: list[str] | None = None,
    limit: int = 10000,
) -> list[dict[str, Any]]:
    """Return the exact Sangat snapshot represented by the create-page filters."""
    where = ["s.centre_id = :centre_id"]
    params: dict[str, Any] = {"centre_id": centre_id, "limit": limit}
    one_per_family = bool(filters.get("one_per_family"))

    if selected_ids:
        selected_keys = [f"selected_id_{index}" for index in range(len(selected_ids))]
        where.append("s.id IN (" + ",".join(f":{key}" for key in selected_keys) + ")")
        params.update(dict(zip(selected_keys, selected_ids, strict=True)))
        # Explicit selection is authoritative even if the operator changed the
        # search/filter while building a selection across multiple pages.
        filters = {}

    search = str(filters.get("search") or "").strip()
    search_clauses, search_params = build_search_clauses(
        search,
        alias="s",
        phone_cols=["mobile", "alt_phone"],
        prefix="phone_tree_search",
    )
    where.extend(search_clauses)
    params.update(search_params)
    if filters.get("gender"):
        where.append("s.gender = :gender")
        params["gender"] = filters["gender"]
    if filters.get("status"):
        where.append("s.status = :status")
        params["status"] = filters["status"]
    if filters.get("suburb"):
        where.append("LOWER(COALESCE(f.suburb, '')) LIKE :suburb")
        params["suburb"] = f"%{str(filters['suburb']).casefold()}%"
    if filters.get("on_waitlist") is not None:
        exists_sql = (
            "EXISTS (SELECT 1 FROM waitlist_entry we WHERE we.sangat_id = s.id "
            "AND we.removed_at IS NULL)"
        )
        where.append(exists_sql if filters["on_waitlist"] else f"NOT {exists_sql}")
    if filters.get("contactable") is not None:
        contactable_sql = (
            "(NULLIF(TRIM(COALESCE(s.mobile, '')), '') IS NOT NULL OR "
            "NULLIF(TRIM(COALESCE(s.alt_phone, '')), '') IS NOT NULL)"
        )
        where.append(contactable_sql if filters["contactable"] else f"NOT {contactable_sql}")

    sevadar_filter = str(filters.get("filter") or "all").lower()
    if sevadar_filter == "sevadars":
        where.append("sv.id IS NOT NULL")
    elif sevadar_filter == "non_sevadars":
        where.append("sv.id IS NULL")

    # One family is expected per Sangat record. MIN keeps legacy duplicate links
    # deterministic without multiplying people in the frozen campaign snapshot.
    query = text(
        f"""
        SELECT s.id, s.first_name, s.last_name,
               COALESCE(NULLIF(TRIM(s.mobile), ''), NULLIF(TRIM(s.alt_phone), '')) AS phone,
               MIN(f.suburb) AS suburb,
               MIN(fs.family_id) AS family_id
        FROM sangat s
        LEFT JOIN sevadar sv ON sv.sangat_id = s.id
        LEFT JOIN family_sangat fs ON fs.sangat_id = s.id
        LEFT JOIN family f ON f.id = fs.family_id
        WHERE {" AND ".join(where)}
        GROUP BY s.id, s.first_name, s.last_name, s.mobile, s.alt_phone
        ORDER BY LOWER(COALESCE(s.first_name, '')), LOWER(COALESCE(s.last_name, '')), s.id
        LIMIT :limit
        """
    )
    participants: list[dict[str, Any]] = []
    seen_families: set[str] = set()
    for row in db.execute(query, params).all():
        family_id = row[5]
        if one_per_family and family_id is not None:
            if family_id in seen_families:
                continue
            seen_families.add(family_id)
        participants.append(
            {
                "sangat_id": row[0],
                "first_name": row[1],
                "last_name": row[2],
                "mobile": row[3],
                "suburb": row[4],
            }
        )
    return participants


def distribute_participants(
    participants: list[dict[str, Any]],
    callers: list[tuple[PhoneTreeCaller, PhoneTreeTeam]],
    *,
    campaign_id: str,
    actor_id: str,
) -> list[PhoneTreeAssignment]:
    if not callers:
        raise ValueError("At least one caller is required")
    per_caller, remainder = divmod(len(participants), len(callers))
    assignments: list[PhoneTreeAssignment] = []
    cursor = 0
    for index, (caller, team) in enumerate(callers):
        count = per_caller + (1 if index < remainder else 0)
        for order, person in enumerate(participants[cursor : cursor + count], start=1):
            assignments.append(
                PhoneTreeAssignment(
                    campaign_id=campaign_id,
                    team_id=team.id,
                    caller_id=caller.id,
                    sangat_id=person["sangat_id"],
                    list_order=order,
                    first_name=person["first_name"],
                    last_name=person["last_name"],
                    mobile=person["mobile"],
                    suburb=person["suburb"],
                    created_by=actor_id,
                    updated_by=actor_id,
                )
            )
        cursor += count
    return assignments


def _style_header(ws, row: int, columns: int) -> None:
    for col in range(1, columns + 1):
        cell = ws.cell(row=row, column=col)
        cell.fill = PatternFill("solid", fgColor=_NAVY)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = _BORDER


def _yes_no_cell(value: bool | None) -> str | None:
    """Preserve the three workbook states: Yes, No, and unanswered."""
    if value is None:
        return None
    return "Yes" if value else "No"


def _caller_workbook(
    campaign: PhoneTreeCampaign,
    team: PhoneTreeTeam,
    caller: PhoneTreeCaller,
    assignments: list[PhoneTreeAssignment],
) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Calling List"
    headers = [
        "Assignment ID",
        "List Order",
        "First Name",
        "Last Name",
        "Mobile Number",
        "Suburb",
        "Team",
        "Team Leader Name",
        "Caller Name",
        "Phone Call Status",
        "Management Response Required (Yes/No)",
        "Call Back Required in different Language (Yes/No)",
        "Additional Comments",
    ]
    ws.append(headers)
    _style_header(ws, 1, len(headers))
    ws.row_dimensions[1].height = 42
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = f"B1:M{max(1, len(assignments) + 1)}"
    ws.column_dimensions["A"].hidden = True
    widths = [4, 12, 18, 20, 17, 18, 16, 22, 22, 42, 28, 34, 42]
    for index, width in enumerate(widths, start=1):
        ws.column_dimensions[chr(64 + index)].width = width

    for assignment in assignments:
        ws.append(
            [
                assignment.id,
                assignment.list_order,
                assignment.first_name,
                assignment.last_name,
                assignment.mobile,
                assignment.suburb,
                team.name,
                team.team_leader_name,
                caller.name,
                assignment.phone_call_status,
                _yes_no_cell(assignment.management_response_required),
                _yes_no_cell(assignment.language_callback_required),
                assignment.additional_comments,
            ]
        )
        row = ws.max_row
        for col in range(1, len(headers) + 1):
            cell = ws.cell(row=row, column=col)
            cell.border = _BORDER
            cell.alignment = Alignment(vertical="top", wrap_text=col >= 10)
            cell.protection = Protection(locked=col <= 9)

    if assignments:
        statuses = wb.create_sheet("Valid Lists")
        statuses.sheet_state = "veryHidden"
        for i, value in enumerate(PHONE_CALL_STATUSES, start=1):
            statuses.cell(row=i, column=1, value=value)
        wb.defined_names.add(
            DefinedName(
                "PhoneCallStatuses",
                attr_text=f"'Valid Lists'!$A$1:$A${len(PHONE_CALL_STATUSES)}",
            )
        )
        status_dv = DataValidation(
            type="list",
            formula1="=PhoneCallStatuses",
            allow_blank=True,
        )
        yes_no_dv = DataValidation(type="list", formula1='"Yes,No"', allow_blank=True)
        ws.add_data_validation(status_dv)
        ws.add_data_validation(yes_no_dv)
        status_dv.add(f"J2:J{len(assignments) + 1}")
        yes_no_dv.add(f"K2:L{len(assignments) + 1}")
    ws.protection.sheet = True
    ws.protection.password = "RSSB2027"

    summary = wb.create_sheet("Summary")
    summary.append(["Phone Call Status", "Count"])
    _style_header(summary, 1, 2)
    for status in PHONE_CALL_STATUSES:
        summary.append([status, f"=COUNTIF('Calling List'!J:J,\"{status}\")"])
    summary.append(["Total calls completed", "=COUNTA('Calling List'!J:J)-1"])
    summary.append(["Total records assigned", len(assignments)])
    summary.append(["Team", team.name])
    summary.append(["Team leader", team.team_leader_name])
    summary.append(["Caller", caller.name])
    summary.column_dimensions["A"].width = 52
    summary.column_dimensions["B"].width = 20

    metadata = wb.create_sheet("SIMS Metadata")
    metadata.sheet_state = "veryHidden"
    metadata.append(["format", WORKBOOK_FORMAT])
    metadata.append(["campaign_id", campaign.id])
    metadata.append(["caller_id", caller.id])
    metadata.append(["exported_filename", caller.file_name])

    output = BytesIO()
    wb.save(output)
    return output.getvalue()


def _encrypt_xlsx(content: bytes, password: str) -> bytes:
    source = BytesIO(content)
    target = BytesIO()
    msoffcrypto.OfficeFile(source).encrypt(password, target)
    return target.getvalue()


def _master_allocation_workbook(
    campaign: PhoneTreeCampaign,
    rows: list[tuple[PhoneTreeAssignment, PhoneTreeCaller, PhoneTreeTeam]],
) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Master Calling Allocation"
    ws.append(
        [
            "List Order",
            "First Name",
            "Last Name",
            "Mobile Number",
            "Suburb",
            "Team",
            "Team Leader Name",
            "Caller Name",
            "Caller File",
        ]
    )
    _style_header(ws, 1, 9)
    for assignment, caller, team in rows:
        ws.append(
            [
                assignment.list_order,
                assignment.first_name,
                assignment.last_name,
                assignment.mobile,
                assignment.suburb,
                team.name,
                team.team_leader_name,
                caller.name,
                caller.file_name,
            ]
        )
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:I{max(1, ws.max_row)}"
    for col, width in zip("ABCDEFGHI", [12, 18, 20, 17, 18, 16, 22, 22, 38], strict=True):
        ws.column_dimensions[col].width = width
    output = BytesIO()
    wb.save(output)
    return output.getvalue()


def _password_master_workbook(
    callers: list[tuple[PhoneTreeCaller, PhoneTreeTeam]],
) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Password Master"
    ws.append(["File Name", "Password", "Team", "Team Leader Name", "Caller Name"])
    _style_header(ws, 1, 5)
    for caller, team in callers:
        ws.append(
            [
                caller.file_name,
                decrypt_password(caller.password_ciphertext),
                team.name,
                team.team_leader_name,
                caller.name,
            ]
        )
    ws.freeze_panes = "A2"
    for col, width in zip("ABCDE", [42, 22, 18, 24, 24], strict=True):
        ws.column_dimensions[col].width = width
    output = BytesIO()
    wb.save(output)
    return output.getvalue()


def build_campaign_zip(
    campaign: PhoneTreeCampaign,
    callers: list[tuple[PhoneTreeCaller, PhoneTreeTeam]],
    assignments: list[PhoneTreeAssignment],
) -> bytes:
    by_caller: dict[str, list[PhoneTreeAssignment]] = {}
    for assignment in assignments:
        by_caller.setdefault(assignment.caller_id, []).append(assignment)
    caller_by_id = {caller.id: (caller, team) for caller, team in callers}
    master_rows = [
        (assignment, caller_by_id[assignment.caller_id][0], caller_by_id[assignment.caller_id][1])
        for assignment in assignments
    ]

    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for caller, team in callers:
            workbook = _caller_workbook(
                campaign,
                team,
                caller,
                sorted(by_caller.get(caller.id, []), key=lambda item: item.list_order),
            )
            archive.writestr(
                f"Caller Files/{caller.file_name}",
                _encrypt_xlsx(workbook, decrypt_password(caller.password_ciphertext)),
            )
        archive.writestr(
            "Master Calling Allocation.xlsx",
            _master_allocation_workbook(campaign, master_rows),
        )
        archive.writestr("Password Master.xlsx", _password_master_workbook(callers))
    return output.getvalue()


def _open_returned_workbook(content: bytes, passwords: list[str]):
    try:
        return load_workbook(BytesIO(content), data_only=True)
    except Exception as plain_error:
        for password in passwords:
            try:
                office_file = msoffcrypto.OfficeFile(BytesIO(content))
                office_file.load_key(password=password)
                decrypted = BytesIO()
                office_file.decrypt(decrypted)
                decrypted.seek(0)
                return load_workbook(decrypted, data_only=True)
            except Exception:
                continue
        raise ValueError(
            "The workbook could not be opened with its campaign password"
        ) from plain_error


def parse_returned_workbook(content: bytes, passwords: list[str]) -> dict[str, Any]:
    wb = _open_returned_workbook(content, passwords)
    if "SIMS Metadata" not in wb.sheetnames or "Calling List" not in wb.sheetnames:
        raise ValueError("This is not a SIMS phone-tree caller workbook")
    metadata_ws = wb["SIMS Metadata"]
    metadata = {
        str(row[0].value): row[1].value
        for row in metadata_ws.iter_rows(min_row=1, max_col=2)
        if row[0].value
    }
    if metadata.get("format") != WORKBOOK_FORMAT:
        raise ValueError("Unsupported phone-tree workbook format")

    ws = wb["Calling List"]
    rows: list[dict[str, Any]] = []
    for values in ws.iter_rows(min_row=2, values_only=True):
        assignment_id = str(values[0] or "").strip()
        if not assignment_id:
            continue
        phone_status = str(values[9] or "").strip() or None
        if phone_status is not None and phone_status not in PHONE_CALL_STATUSES:
            raise ValueError(f"Unknown phone call status: {phone_status}")
        rows.append(
            {
                "assignment_id": assignment_id,
                "phone_call_status": phone_status,
                "management_response_required": _yes_no(values[10]),
                "language_callback_required": _yes_no(values[11]),
                "additional_comments": str(values[12] or "").strip() or None,
            }
        )
    return {"metadata": metadata, "rows": rows}


def _yes_no(value: Any) -> bool | None:
    normalized = str(value or "").strip().casefold()
    if normalized in {"yes", "y", "true", "1"}:
        return True
    if normalized in {"no", "n", "false", "0"}:
        return False
    return None


def source_filters_json(filters: dict[str, Any]) -> str:
    return json.dumps(filters, sort_keys=True, separators=(",", ":"))
