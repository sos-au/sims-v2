import io

import pytest
from fastapi import HTTPException
from openpyxl import Workbook

from app.services.tour_contact_sheet import MAX_FILE_BYTES, parse_contact_sheet

pytestmark = pytest.mark.unit

HEADERS = ["first_name", "last_name", "phone_number", "location", "id"]


def _excel(rows, *, second_sheet=False):
    book = Workbook()
    sheet = book.active
    for row in rows:
        sheet.append(row)
    if second_sheet:
        book.create_sheet("Extra")
    stream = io.BytesIO()
    book.save(stream)
    return stream.getvalue()


def test_preserves_phones_ids_headers_and_row_numbers():
    data = (
        b"\xef\xbb\xbfLocation,ID,First Name,Last Name,Phone Number\r\n"
        b"\r\nAdelaide,001,Test,Person,+61 400 000 001\r\n"
    )
    rows, lines = parse_contact_sheet("contacts.CSV", data)
    assert lines == [3]
    assert rows[0].id == "001"
    assert rows[0].phone_number == "+61 400 000 001"
    rows, _ = parse_contact_sheet(
        "contacts.XLSX", _excel([HEADERS, ["Test", "Person", "0400000000", "Adelaide", "001"]])
    )
    assert rows[0].phone_number == "0400000000"
    assert rows[0].id == "001"


@pytest.mark.parametrize(
    "value,field",
    [(400000000, 2), ("=1+2", 0), (1.5, 4)],
)
def test_rejects_lossy_or_computed_excel_values(value, field):
    row = ["Test", "Person", "0400000000", "Adelaide", "001"]
    row[field] = value
    with pytest.raises(HTTPException, match="Row 2"):
        parse_contact_sheet("test.xlsx", _excel([HEADERS, row]))


@pytest.mark.parametrize(
    "filename, data",
    [
        ("file.zip", b""),
        ("file.xlsx", b"Not an Excel file"),
        ("file.csv", b"first_name,last_name,phone_number,location,id\n"),
        ("file.csv", b"first_name,last_name,phone_number,id,id\nx,x,x,x,x"),
        ("file.csv", b"first_name,last_name,phone_number,location,id\nx,x,x,x,x,x"),
        ("file.csv", b"\xff"),
        ("file.csv", b"first_name,last_name,phone_number,location,id\n" + b"A,B,,loc,1\n" * 5001),
    ],
)
def test_rejects_invalid_uploads(filename, data):
    with pytest.raises(HTTPException) as error:
        parse_contact_sheet(filename, data)
    assert error.value.status_code == 422


def test_size_and_worksheet_limits():
    with pytest.raises(HTTPException) as error:
        parse_contact_sheet("large.xlsx", b"!" * (MAX_FILE_BYTES + 1))
    assert error.value.status_code == 413
    with pytest.raises(HTTPException, match="one worksheet"):
        parse_contact_sheet("multi.xlsx", _excel([HEADERS], second_sheet=True))
