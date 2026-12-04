"""Format and read SIMS' protected per-date allocation worksheet, without storing files.

Sheet locks prevent accidental edits, not tampering. Only the caller can authorize
the event and compare the sheet against the current roster before previewing or applying changes.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime, time
from io import BytesIO
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill, Protection
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

HEADERS = (
    "S.No.",
    "Seva area",
    "Centre",
    "First name",
    "Last name",
    "Role",
    "Mobile",
    "Email",
    "Age",
    "Gender",
    "Suburb",
)
HEADER_ROW = 2
TOUR_AVAILABILITY_HEADER = "Available for tour seva"
TOUR_AVAILABILITY_COLUMN = len(HEADERS) + 1
FIRST_DATE_COLUMN = TOUR_AVAILABILITY_COLUMN + 1
COMMENTS_HEADER = "Comments"
MAX_COMMENT_LENGTH = 500
MAX_UPLOAD_BYTES = 2_000_000
MAX_ROWS = 5_000
MAX_DATES = 366
_MAX_CELLS = 180_000
_MAX_XML_BYTES = 24 * 1024 * 1024
_FORMAT = "SIMS allocation availability v3"
_META_HEADERS = ("Allocation ID", "Allocation version", "Editable dates")
_XML_PARTS = {
    "[Content_Types].xml",
    "_rels/.rels",
    "docProps/app.xml",
    "docProps/core.xml",
    "docProps/custom.xml",
    "xl/workbook.xml",
    "xl/_rels/workbook.xml.rels",
    "xl/styles.xml",
    "xl/theme/theme1.xml",
    "xl/sharedStrings.xml",
    "xl/worksheets/sheet1.xml",
}
_COORD = re.compile(r"([A-Z]{1,3})([1-9][0-9]{0,5})\Z")
_BAD_TEXT = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_INVALID = "This is not an intact SIMS allocation workbook. Download a new copy."


class WorkbookError(ValueError):
    """Messages are safe to return; never include workbook values."""


@dataclass(frozen=True)
class AvailabilityRow:
    allocation_id: str
    version: int
    fields: tuple[str, ...]
    availability: tuple[bool | None, ...]
    editable: tuple[bool, ...]
    tour_available: bool | None = None
    comments: str = ""


@dataclass(frozen=True)
class AvailabilityWorkbook:
    event_id: str
    snapshot_token: str
    dates: tuple[date, ...]
    rows: tuple[AvailabilityRow, ...]
    area_id: str | None = None


def _require(condition: bool, message: str = _INVALID) -> None:
    if not condition:
        raise WorkbookError(message)


def _dimensions(rows: int, days: int) -> None:
    _require(
        type(rows) is int
        and 0 <= rows <= MAX_ROWS
        and type(days) is int
        and 0 <= days <= MAX_DATES
        and (rows + HEADER_ROW) * (FIRST_DATE_COLUMN + days + len(_META_HEADERS)) <= _MAX_CELLS,
        "The allocation workbook exceeds the supported roster size.",
    )


def _metadata(value: object, limit: int) -> bool:
    return (
        isinstance(value, str)
        and bool(value.strip())
        and len(value) <= limit
        and not _BAD_TEXT.search(value)
    )


def _validate(snapshot: AvailabilityWorkbook) -> None:
    _dimensions(len(snapshot.rows), len(snapshot.dates))
    _require(_metadata(snapshot.event_id, 128) and _metadata(snapshot.snapshot_token, 1024))
    _require(snapshot.area_id is None or _metadata(snapshot.area_id, 128))
    _require(all(type(day) is date and day.year >= 1901 for day in snapshot.dates))
    _require(tuple(sorted(set(snapshot.dates))) == snapshot.dates)
    seen = set()
    for row in snapshot.rows:
        _require(
            _metadata(row.allocation_id, 128)
            and row.allocation_id not in seen
            and type(row.version) is int
            and 1 <= row.version <= 2**31 - 1
        )
        seen.add(row.allocation_id)
        _require(row.tour_available is None or type(row.tour_available) is bool)
        _require(isinstance(row.comments, str) and not _BAD_TEXT.search(row.comments))
        _require(
            len(row.comments) <= MAX_COMMENT_LENGTH, "Comments must be 500 characters or fewer."
        )
        _require(
            len(row.fields) == len(HEADERS)
            and all(
                isinstance(v, str) and len(v) <= 4096 and not _BAD_TEXT.search(v)
                for v in row.fields
            )
        )
        _require(
            len(row.editable) == len(row.availability) == len(snapshot.dates)
            and all(type(v) is bool for v in row.editable)
            and all(v is None or type(v) is bool for v in row.availability)
        )


def _write_text(cell, value: str):
    # Names and labels may begin with "=" or resemble Excel errors or numbers.
    # Explicit string cells preserve them, including leading zeroes in mobiles.
    cell.value = value
    cell.data_type = "s"
    cell.number_format = "@"


def build_workbook(snapshot: AvailabilityWorkbook) -> bytes:
    _validate(snapshot)
    book = Workbook()
    sheet = book.active
    sheet.title = "Allocations"
    sheet.sheet_view.showGridLines = False
    sheet.sheet_properties.tabColor = "155661"
    sheet.freeze_panes = "F3"
    sheet.protection.sheet = True
    sheet.protection.selectLockedCells = False
    sheet.protection.selectUnlockedCells = False
    sheet.row_dimensions[1].hidden = True
    for i, value in enumerate((_FORMAT, snapshot.event_id, snapshot.snapshot_token), 1):
        _write_text(sheet.cell(1, i), value)
    sheet.cell(1, 4, len(snapshot.rows))
    sheet.cell(1, 5, len(snapshot.dates))
    if snapshot.area_id is not None:
        _write_text(sheet.cell(1, 6), snapshot.area_id)
    head = PatternFill("solid", fgColor="155661")
    editable_fill = PatternFill("solid", fgColor="FFF2C6")
    locked_fill = PatternFill("solid", fgColor="E9EFF1")
    align = Alignment(horizontal="center", vertical="center")
    head_font = Font(name="Arial", bold=True, color="FFFFFF", size=10)
    unlocked = Protection(locked=False)
    comment_column = FIRST_DATE_COLUMN + len(snapshot.dates)
    meta = comment_column + 1
    for col, val in enumerate(
        (*HEADERS, TOUR_AVAILABILITY_HEADER, *snapshot.dates, COMMENTS_HEADER, *_META_HEADERS), 1
    ):
        cell = sheet.cell(HEADER_ROW, col, val)
        cell.font, cell.fill, cell.alignment = head_font, head, align
        if type(val) is date:
            cell.number_format = "ddd d mmm yyyy"
        dim = sheet.column_dimensions[get_column_letter(col)]
        dim.width = (
            (8, 38, 19, 20, 24, 20, 20, 36, 8, 12, 24, 27)[col - 1]
            if col < FIRST_DATE_COLUMN
            else 22
        )
        if col == comment_column:
            dim.width = 48
        if col >= meta:
            dim.hidden = True
    sheet.row_dimensions[HEADER_ROW].height = 28
    choice = DataValidation(type="list", formula1='"Yes,No"', allow_blank=True)
    choice.showErrorMessage = choice.showInputMessage = True
    choice.errorTitle, choice.error = "Availability", "Select Yes or No."
    choice.promptTitle, choice.prompt = "Availability", "Choose Yes or No."
    sheet.add_data_validation(choice)
    for r, row in enumerate(snapshot.rows, HEADER_ROW + 1):
        for col, value in enumerate(row.fields, 1):
            _write_text(sheet.cell(r, col), value)
        for d, (value, editable) in enumerate(
            zip((row.tour_available, *row.availability), (True, *row.editable), strict=True),
            TOUR_AVAILABILITY_COLUMN,
        ):
            cell = sheet.cell(r, d)
            if value is not None:
                _write_text(cell, "Yes" if value else "No")
            cell.alignment = align
            cell.fill = editable_fill if editable else locked_fill
            if editable:
                cell.protection = unlocked
        _write_text(sheet.cell(r, meta), row.allocation_id)
        comment_cell = sheet.cell(r, comment_column)
        _write_text(comment_cell, row.comments)
        comment_cell.fill = editable_fill
        comment_cell.protection = unlocked
        comment_cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        sheet.cell(r, meta + 1, row.version)
        _write_text(sheet.cell(r, meta + 2), "".join("1" if flag else "0" for flag in row.editable))
    # Contiguous vertical ranges, not thousands of individual Excel validations.
    ranges = []
    if snapshot.rows:
        comment_letter = get_column_letter(comment_column)
        length = DataValidation(
            type="textLength",
            operator="lessThanOrEqual",
            formula1=str(MAX_COMMENT_LENGTH),
            allow_blank=True,
        )
        length.showErrorMessage = True
        length.errorTitle, length.error = COMMENTS_HEADER, "Use no more than 500 characters."
        length.add(
            f"{comment_letter}{HEADER_ROW + 1}:{comment_letter}{HEADER_ROW + len(snapshot.rows)}"
        )
        sheet.add_data_validation(length)
        col_letter = get_column_letter(TOUR_AVAILABILITY_COLUMN)
        ranges.append(f"{col_letter}{HEADER_ROW + 1}:{col_letter}{HEADER_ROW + len(snapshot.rows)}")
    for index in range(len(snapshot.dates)):
        start = None
        letter = get_column_letter(FIRST_DATE_COLUMN + index)
        for r in range(len(snapshot.rows) + 1):
            available = r < len(snapshot.rows) and snapshot.rows[r].editable[index]
            if available and start is None:
                start = r + HEADER_ROW + 1
            elif not available and start is not None:
                ranges.append(f"{letter}{start}:{letter}{r + HEADER_ROW}")
                start = None
    if ranges:
        choice.sqref = " ".join(ranges)
    output = BytesIO()
    book.save(output)
    book.close()
    payload = output.getvalue()
    _require(len(payload) <= MAX_UPLOAD_BYTES, "The allocation workbook is too large to upload.")
    with ZipFile(BytesIO(payload)) as archive:
        _require(
            sum(p.file_size for p in archive.infolist()) <= _MAX_XML_BYTES,
            "The expanded workbook is too large.",
        )
    return payload


def _inspect_package(payload: bytes) -> tuple[int, int]:
    """Bound input before openpyxl and reject active workbook parts and external references."""
    _require(0 < len(payload) <= MAX_UPLOAD_BYTES, "Upload an XLSX workbook no larger than 2 MB.")
    max_r = max_c = 0
    with ZipFile(BytesIO(payload)) as archive:
        parts = archive.infolist()
        _require(len(parts) <= len(_XML_PARTS) and len({p.filename for p in parts}) == len(parts))
        _require(
            sum(p.file_size for p in parts) <= _MAX_XML_BYTES, "The expanded workbook is too large."
        )
        for p in parts:
            _require(
                p.filename in _XML_PARTS
                and p.compress_type in (ZIP_STORED, ZIP_DEFLATED)
                and not (p.flag_bits & 1)
            )
            xml = archive.read(p)
            # Accept ordinary UTF-8 OOXML, not DTDs, encoded active payloads or external links.
            _require(b"\0" not in xml and not re.search(rb"<!\s*(?:DOCTYPE|ENTITY)\b", xml, re.I))
            if p.filename == "[Content_Types].xml":
                _require(b"macroenabled" not in xml.lower() and b"vbaproject" not in xml.lower())
            elif p.filename.endswith(".rels"):
                root = ElementTree.fromstring(xml)
                _require(not any(rel.get("TargetMode", "").lower() == "external" for rel in root))
            elif p.filename == "xl/workbook.xml":
                root = ElementTree.fromstring(xml)
                _require(
                    not any(
                        el.tag.rsplit("}", 1)[-1] in {"definedName", "externalReference"}
                        for el in root.iter()
                    )
                )
            elif p.filename == "xl/worksheets/sheet1.xml":
                protected = False
                count = 0
                row_num = prev_col = 0
                validation_value = None
                for event, element in ElementTree.iterparse(BytesIO(xml), events=("start", "end")):
                    tag = element.tag.rsplit("}", 1)[-1]
                    if event == "start":
                        if tag == "dataValidation":
                            if element.get("type") == "list":
                                validation_value = '"Yes,No"'
                            else:
                                _require(
                                    element.get("type") == "textLength"
                                    and element.get("operator") == "lessThanOrEqual"
                                )
                                validation_value = str(MAX_COMMENT_LENGTH)
                        if tag == "row":
                            next_row = int(element.get("r", "0"))
                            _require(row_num < next_row <= MAX_ROWS + HEADER_ROW)
                            row_num, prev_col = next_row, 0
                        continue
                    if tag == "c":
                        ref = _COORD.fullmatch(element.get("r", ""))
                        _require(ref is not None)
                        letters, number = ref.groups()
                        col = 0
                        for letter in letters:
                            col = col * 26 + ord(letter) - 64
                        _require(int(number) == row_num and col > prev_col)
                        prev_col = col
                        max_r, max_c = max(max_r, int(number)), max(max_c, col)
                        count += 1
                        _require(
                            count <= _MAX_CELLS
                            and max_r <= MAX_ROWS + HEADER_ROW
                            and max_c <= FIRST_DATE_COLUMN + MAX_DATES + len(_META_HEADERS)
                        )
                    elif tag == "row":
                        _require(0 < int(element.get("r", "0")) <= MAX_ROWS + HEADER_ROW)
                        max_r = max(max_r, int(element.get("r")))
                    elif tag == "sheetProtection":
                        protected = element.get("sheet") in ("1", "true")
                    elif tag in {
                        "f",
                        "formula",
                        "conditionalFormatting",
                        "hyperlink",
                        "mergeCell",
                        "oleObject",
                        "drawing",
                    }:
                        raise WorkbookError("Use the original sheet with plain values only.")
                    elif tag == "formula1":
                        _require(validation_value is not None and element.text == validation_value)
                    elif tag == "formula2":
                        # Calc writes this inert default on a list after Save As.
                        _require(validation_value is not None and element.text == "0")
                    elif tag == "dataValidation":
                        validation_value = None
                    element.clear()
                _require(protected)
    return max_r, max_c


def _text(cell):
    _require(
        cell.data_type not in ("f", "e") and (cell.value is None or isinstance(cell.value, str))
    )
    return cell.value or ""


def _header_date(cell) -> date:
    value = cell.value
    if type(value) is datetime and value.time() == time.min:
        value = value.date()
    _require(type(value) is date)
    return value


def parse_workbook(payload: bytes) -> AvailabilityWorkbook:
    try:
        height, width = _inspect_package(payload)
        book = load_workbook(BytesIO(payload), data_only=False, read_only=True, keep_links=False)
        try:
            _require(book.sheetnames == ["Allocations"] and len(book.worksheets) == 1)
            sheet = book.worksheets[0]
            # Use observed coordinates, not optional (and untrusted) sheet dimensions.
            it = sheet.iter_rows(min_row=1, max_row=height, max_col=width)
            top = next(it)
            _require(len(top) >= FIRST_DATE_COLUMN)
            marker = _text(top[0])
            _require(
                marker
                not in ("SIMS allocation availability v1", "SIMS allocation availability v2"),
                "This is an older workbook. Download a new allocation workbook to continue.",
            )
            _require(marker == _FORMAT)
            _require(all(c.protection.locked is not False for c in top if c.value is not None))
            event, token = _text(top[1]), _text(top[2])
            area_id = _text(top[5]) or None
            row_count, day_count = top[3].value, top[4].value
            _dimensions(row_count, day_count)
            _require(all(cell.value is None for cell in top[6:]))
            _require(
                height == HEADER_ROW + row_count
                and width == FIRST_DATE_COLUMN + day_count + len(_META_HEADERS)
            )
            header = next(it)
            _require(all(c.protection.locked is not False for c in header))
            comment_col = TOUR_AVAILABILITY_COLUMN + day_count
            meta = comment_col + 1
            _require(
                tuple(_text(c) for c in header[: len(HEADERS)]) == HEADERS
                and _text(header[len(HEADERS)]) == TOUR_AVAILABILITY_HEADER
                and _text(header[comment_col]) == COMMENTS_HEADER
                and tuple(_text(c) for c in header[meta:]) == _META_HEADERS
            )
            dates = tuple(_header_date(c) for c in header[TOUR_AVAILABILITY_COLUMN:comment_col])
            records = []
            for cells in it:
                _require(
                    all(
                        c.protection is None or c.protection.locked is not False
                        for c in (*cells[: len(HEADERS)], *cells[meta:])
                    )
                )
                key, version, mask = (
                    _text(cells[meta]),
                    cells[meta + 1].value,
                    _text(cells[meta + 2]),
                )
                _require(len(mask) == day_count and set(mask) <= {"0", "1"})
                flags = tuple(c == "1" for c in mask)
                values = []
                for cell, editable in zip(
                    cells[len(HEADERS) : comment_col], (True, *flags), strict=True
                ):
                    v = _text(cell).strip().casefold()
                    _require(v in ("", "yes", "no"), "Use Yes or No in the availability columns.")
                    _require(
                        cell.protection is not None
                        and (cell.protection.locked is False) == editable
                    )
                    values.append(None if not v else v == "yes")
                fields = tuple(_text(c) for c in cells[: len(HEADERS)])
                cell = cells[comment_col]
                _require(cell.protection is not None and cell.protection.locked is False)
                comments = _text(cell)
                records.append(
                    AvailabilityRow(
                        key, version, fields, tuple(values[1:]), flags, values[0], comments
                    )
                )
            snapshot = AvailabilityWorkbook(event, token, dates, tuple(records), area_id)
            _validate(snapshot)
            return snapshot
        finally:
            book.close()
    except WorkbookError:
        raise
    except Exception:
        # Parser-specific messages can echo cell contents. Never pass them into API logs.
        raise WorkbookError(_INVALID) from None
