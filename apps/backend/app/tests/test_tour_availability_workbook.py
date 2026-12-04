from dataclasses import replace
from datetime import date
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from openpyxl import load_workbook
from openpyxl.styles import Protection
from openpyxl.workbook.defined_name import DefinedName

from app.services.tour_availability_workbook import (
    HEADERS,
    MAX_UPLOAD_BYTES,
    AvailabilityRow,
    AvailabilityWorkbook,
    WorkbookError,
    build_workbook,
    parse_workbook,
)

pytestmark = pytest.mark.unit


@pytest.fixture
def sample():
    fields = (
        "1",
        "Security",
        "Centre A",
        "=Literal",
        "Example",
        "Sevadar",
        "0400123456",
        "",
        "31",
        "",
        "North",
    )
    return AvailabilityWorkbook(
        "event-1",
        "signed-token",
        (date(2027, 3, 26), date(2027, 3, 27)),
        (
            AvailabilityRow("id-a", 3, fields, (True, None), (True, False)),
            AvailabilityRow("id-b", 2, ("2", *fields[1:]), (None, False), (True, True), False),
        ),
    )


def edited(snapshot, callback):
    workbook = load_workbook(BytesIO(build_workbook(snapshot)))
    callback(workbook, workbook.active)
    out = BytesIO()
    workbook.save(out)
    workbook.close()
    return out.getvalue()


def test_layout_and_round_trip(sample):
    payload = build_workbook(sample)
    book = load_workbook(BytesIO(payload))
    assert book.sheetnames == ["Allocations"]
    ws = book.active
    assert ws.protection.sheet and ws.row_dimensions[1].hidden
    assert ws.freeze_panes == "F3"
    assert [c.value for c in ws[2][:11]] == list(HEADERS)
    assert ws["L2"].value == "Available for tour seva"
    assert ws["L3"].value is None and not ws["L3"].protection.locked
    assert ws["L4"].value == "No" and not ws["L4"].protection.locked
    assert ws["M2"].value.date() == sample.dates[0]
    assert ws["N2"].value.date() == sample.dates[1]
    assert all(c.protection.locked for c in ws[2])
    assert all(c.protection.locked for c in ws[3][:11])
    assert ws["G3"].value == "0400123456" and ws["G3"].data_type == "s"
    assert ws["D3"].value == "=Literal" and ws["D3"].data_type == "s"
    assert ws["O2"].value == "Comments" and not ws.column_dimensions["O"].hidden
    assert not ws["O3"].protection.locked and ws["O3"].number_format == "@"
    assert ws["O3"].alignment.wrap_text and ws.column_dimensions["O"].width >= 40
    for col in ("P", "Q", "R"):
        assert ws.column_dimensions[col].hidden
        assert ws[f"{col}3"].protection.locked
    assert [ws[c].value for c in ("P3", "Q3", "R3")] == ["id-a", 3, "10"]
    assert ws["N3"].value is None and ws["N3"].protection.locked
    assert ws["M3"].value == "Yes" and not ws["M3"].protection.locked
    assert ws["N4"].value == "No" and not ws["N4"].protection.locked
    validation, length = ws.data_validations.dataValidation
    assert validation.formula1 == '"Yes,No"'
    assert all(c in validation for c in ("L3", "L4", "M3", "M4", "N4")) and "N3" not in validation
    assert "O3" not in validation and "O3" in length and "O4" in length
    assert (length.type, length.operator, length.formula1) == (
        "textLength",
        "lessThanOrEqual",
        "500",
    )
    book.close()
    assert parse_workbook(payload) == sample


def test_date_only_edits_roundtrip_and_identify_each_record(sample):
    def edit(_, ws):
        ws["M3"] = "No"
        ws["M4"] = "Yes"
        ws["N4"] = None

    result = parse_workbook(edited(sample, edit))
    assert result == replace(
        sample,
        rows=(
            replace(sample.rows[0], availability=(False, None)),
            replace(sample.rows[1], availability=(True, None)),
        ),
    )


@pytest.mark.parametrize(
    "mutate",
    [
        lambda book, ws: book.create_sheet("Extras"),
        lambda book, ws: setattr(ws, "title", "Roster"),
        lambda book, ws: setattr(ws.protection, "sheet", False),
        lambda book, ws: ws.__setitem__("A2", "Position"),
        lambda book, ws: ws.__setitem__("N2", ws["M2"].value),
        lambda book, ws: ws.__setitem__("A5", "unexpected extra row"),
        lambda book, ws: ws.__setitem__("S4", "unexpected extra column"),
        lambda book, ws: ws.__setitem__("P4", ws["P3"].value),
        lambda book, ws: ws.__setitem__("Q3", 0),
        lambda book, ws: ws.__setitem__("R4", "-1"),
        lambda book, ws: ws.__setitem__("D1", 5),
        lambda book, ws: ws.__setitem__("L3", "=1+1"),
        lambda book, ws: ws.__setitem__("L3", 1),
        lambda book, ws: ws.__setitem__("L3", "private input value"),
        lambda book, ws: setattr(ws["L3"], "protection", Protection(locked=True)),
        lambda book, ws: setattr(ws["M3"], "protection", Protection(locked=True)),
        lambda book, ws: setattr(ws["O3"], "protection", Protection(locked=True)),
        lambda book, ws: ws.__setitem__("O3", "=1+1"),
        lambda book, ws: ws.__setitem__("O3", 123),
        lambda book, ws: ws.__setitem__("O2", "Notes"),
        lambda book, ws: ws.__setitem__("L2", "Unknown field"),
        lambda book, ws: ws.__setitem__("F1", " "),
        lambda book, ws: ws.__setitem__("F1", 123),
        lambda book, ws: ws.__setitem__("F1", "a" * 129),
        lambda book, ws: setattr(ws["A3"], "protection", Protection(locked=False)),
        lambda book, ws: book.defined_names.add(DefinedName("Active", attr_text="1+1")),
    ],
)
def test_reject_invalid_workbooks_without_echoing_cell_values(sample, mutate):
    with pytest.raises(WorkbookError) as error:
        parse_workbook(edited(sample, mutate))
    assert "private input value" not in str(error.value)


def test_scoped_sheet_and_overall_confirmation_are_independent_of_daily_answers(sample):
    scoped = replace(sample, area_id="demand-id")

    def edit(_, ws):
        assert ws["F1"].value == scoped.area_id and ws["F1"].protection.locked
        ws["L3"] = "Yes"

    result = parse_workbook(edited(scoped, edit))
    assert result == replace(
        scoped, rows=(replace(scoped.rows[0], tour_available=True), scoped.rows[1])
    )
    assert parse_workbook(build_workbook(replace(scoped, rows=()))).area_id == scoped.area_id


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_requires_new_download_for_retired_sheet_version(sample, version):
    def older(_, ws):
        ws["A1"] = f"SIMS allocation availability {version}"

    with pytest.raises(WorkbookError, match="older workbook.*Download"):
        parse_workbook(edited(sample, older))


def test_literal_comments_preserve_text_and_can_be_edited_or_cleared(sample):
    rows = (replace(sample.rows[0], comments="=literal text\nwith a second line"), sample.rows[1])
    scoped = replace(sample, rows=rows, area_id="synthetic-demand")
    assert parse_workbook(build_workbook(scoped)) == scoped

    def edit(_, ws):
        assert ws["O3"].data_type == "s"
        ws["O3"] = None
        ws["O4"] = "a" * 500

    assert parse_workbook(edited(scoped, edit)) == replace(
        scoped, rows=(replace(rows[0], comments=""), replace(rows[1], comments="a" * 500))
    )
    with pytest.raises(WorkbookError, match="500"):
        parse_workbook(edited(scoped, lambda _, ws: ws.__setitem__("O3", "a" * 501)))
    with pytest.raises(WorkbookError, match="500"):
        build_workbook(replace(scoped, rows=(replace(rows[0], comments="a" * 501),)))


def test_office_list_validation_round_trip(sample):
    def calc_save(_, ws):
        ws.data_validations.dataValidation[0].formula2 = "0"

    def expression(_, ws):
        ws.data_validations.dataValidation[0].formula2 = "1+1"

    assert parse_workbook(edited(sample, calc_save)) == sample
    with pytest.raises(WorkbookError):
        parse_workbook(edited(sample, expression))


def test_reject_unknown_zip_parts_and_invalid_or_oversized_input(sample):
    out = BytesIO(build_workbook(sample))
    with ZipFile(out, "a", ZIP_DEFLATED) as archive:
        archive.writestr("xl/vbaProject.bin", b"")
    for payload in (out.getvalue(), b"not an XLSX", b"0" * (MAX_UPLOAD_BYTES + 1)):
        with pytest.raises(WorkbookError):
            parse_workbook(payload)


def test_sheets_without_date_requests_or_allocations_roundtrip(sample):
    for snapshot in (
        replace(sample, rows=()),
        replace(sample, dates=(), rows=(replace(sample.rows[0], editable=(), availability=()),)),
        replace(sample, dates=(), rows=()),
    ):
        assert parse_workbook(build_workbook(snapshot)) == snapshot


def test_writer_rejects_invalid_shapes_and_unrepresentable_values(sample):
    row = sample.rows[0]
    for snapshot in (
        replace(sample, dates=tuple(reversed(sample.dates))),
        replace(sample, rows=(row, row)),
        replace(sample, rows=(replace(row, tour_available=1),)),
        replace(sample, area_id=" "),
        replace(sample, rows=(replace(row, fields=row.fields[:-1]),)),
        replace(sample, rows=(replace(row, fields=("\x01", *row.fields[1:])),)),
        replace(sample, rows=(replace(row, availability=(True,)),)),
    ):
        with pytest.raises(WorkbookError):
            build_workbook(snapshot)
