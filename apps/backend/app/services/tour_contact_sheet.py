"""Read the five-column allocation contact sheet, without retaining uploaded files."""

import csv
import io
from collections.abc import Iterable, Iterator, Sequence
from pathlib import PurePath
from zipfile import ZipFile

from fastapi import HTTPException
from openpyxl import load_workbook

from app.models.tour_allocation import TourContactRow

MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_ROWS = 5000
_HEADERS = {"first_name", "last_name", "phone_number", "location", "id"}


def _invalid(message: str) -> HTTPException:
    return HTTPException(422, detail=message)


def _xlsx_rows(data: bytes) -> Iterator[list[str | int]]:
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            parts = archive.infolist()
            if len(parts) > 256 or sum(p.file_size for p in parts) > 16 * 1024 * 1024:
                raise _invalid("Excel workbook is too large when expanded.")
            if any(p.filename.lower().endswith("vbaproject.bin") for p in parts):
                raise _invalid("Use an XLSX workbook without macros.")
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=False, keep_links=False)
        try:
            if len(book.sheetnames) != 1 or len(book.worksheets) != 1:
                raise _invalid("Upload one worksheet for one source location.")
            sheet = book.worksheets[0]
            if (sheet.max_row or 0) > MAX_ROWS + 1 or (sheet.max_column or 0) > len(_HEADERS):
                raise _invalid("Use only the five contact columns and at most 5,000 data rows.")
            # Some exporters omit dimensions. Read until the actual last row and bound it below.
            sheet.reset_dimensions()
            for number, cells in enumerate(sheet.iter_rows(), start=1):
                if number > MAX_ROWS + 1:
                    raise _invalid("Upload at most 5,000 data rows.")
                if len(cells) > len(_HEADERS):
                    raise _invalid(f"Row {number}: use only the five contact columns.")
                values: list[str | int] = []
                for cell in cells:
                    value = cell.value
                    if value is None:
                        values.append("")
                    elif cell.data_type in {"f", "e"}:
                        raise _invalid(f"Row {number}: use plain values, not formulas or errors.")
                    elif isinstance(value, str):
                        values.append(value)
                    elif (
                        type(value) is int
                        and len(str(value)) <= 15
                        and cell.number_format
                        in {
                            "General",
                            "0",
                        }
                    ):
                        values.append(value)
                    else:
                        raise _invalid(f"Row {number}: store contact details and IDs as text.")
                yield values
        finally:
            book.close()
    except HTTPException:
        raise
    except Exception as exc:
        # Malformed OOXML may raise parser-specific errors. Never reflect uploaded values.
        raise _invalid("Could not read the Excel workbook. Save it as a plain XLSX file.") from exc


def parse_contact_sheet(filename: str, data: bytes) -> tuple[list[TourContactRow], list[int]]:
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(413, detail="Upload a file no larger than 2 MiB.")
    suffix = PurePath(filename).suffix.lower()
    source: Iterable[Sequence[str | int]]
    if suffix == ".xlsx":
        source = _xlsx_rows(data)
    elif suffix == ".csv":
        try:
            source = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
        except UnicodeDecodeError as exc:
            raise _invalid("Save the CSV with UTF-8 encoding.") from exc
    else:
        raise _invalid("Upload an XLSX workbook or UTF-8 CSV file.")
    rows: list[TourContactRow] = []
    lines: list[int] = []
    try:
        it: Iterator[Sequence[str | int]] = iter(source)
        headings = ["_".join(str(v).strip().lower().split()) for v in next(it, [])]
        if len(headings) != len(_HEADERS) or set(headings) != _HEADERS:
            raise _invalid("Required headers: first_name, last_name, phone_number, location, id.")
        for number, raw in enumerate(it, start=2):
            if number > MAX_ROWS + 1:
                raise _invalid("Upload at most 5,000 data rows.")
            if not any(str(v).strip() for v in raw):
                continue
            if len(raw) > len(headings):
                raise _invalid(f"Row {number}: too many columns.")
            cells = dict(zip(headings, [*raw, *([""] * (len(headings) - len(raw)))], strict=True))
            if any(not isinstance(v, str) for k, v in cells.items() if k != "id"):
                raise _invalid(f"Row {number}: store phone numbers and names as text.")
            rows.append(TourContactRow.model_validate({k: str(v) for k, v in cells.items()}))
            lines.append(number)
    except csv.Error as exc:
        raise _invalid("Could not read the CSV. Check the commas and quoted fields.") from exc
    if not rows:
        raise _invalid("The file has headers but no contact rows.")
    return rows, lines
