"""Spec 10 RPT-07 — Sevadar profile PDF (server-generated).

Layout mirrors the client jsPDF export on the sevadar profile page.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from fpdf import FPDF

from app.services.pdf_fonts import ensure_latin_pdf_text, register_pdf_fonts

EMPTY = "-"


def _pdf_text(value: str | None) -> str:
    if not value:
        return EMPTY
    return value.replace("\u2014", "-")


ROLE_LABEL: dict[str, str] = {
    "SEVADAR": "Sevadar",
    "LEAD": "Head Sevadar",
    "ASSISTANT_COORDINATOR": "Second Incharge",
    "COORDINATOR": "Coordinator",
}

STATE_LABEL: dict[str, str] = {
    "VIC": "Victoria",
    "NSW": "New South Wales",
    "QLD": "Queensland",
    "SA": "South Australia",
    "WA": "Western Australia",
    "TAS": "Tasmania",
    "NT": "Northern Territory",
    "ACT": "Australian Capital Territory",
}

SECTION_BLUE = (31, 56, 100)
LABEL_GRAY = (95, 95, 95)
VALUE_BLACK = (25, 25, 25)
MUTED_GRAY = (150, 150, 150)
TABLE_HEADER = (110, 110, 110)

MARGIN = 15.0
LABEL_X = MARGIN + 1.0
VALUE_X = MARGIN + 68.0
VALUE_W = 210.0 - MARGIN - VALUE_X
FOOTER_Y = 282.0


@dataclass(frozen=True)
class ProfileCertItem:
    name: str


@dataclass(frozen=True)
class ProfileEmergencyContact:
    name: str
    phone: str | None
    is_primary: bool


@dataclass(frozen=True)
class ProfileSevaHistoryItem:
    category: str | None
    area: str | None
    role: str | None
    status: str
    start_date: str | None
    end_date: str | None


@dataclass(frozen=True)
class SevadarProfilePdfInput:
    sevadar_id: str
    first_name: str | None
    last_name: str | None
    mobile: str | None
    email: str | None
    suburb: str | None
    state: str | None
    centre_name: str | None
    birth_year: int | None
    languages: list[str]
    certificates: list[ProfileCertItem]
    emergency_contacts: list[ProfileEmergencyContact]
    current_occupation: str | None
    seva_history: list[ProfileSevaHistoryItem]
    reference_year: int


def _full_name(first: str | None, last: str | None) -> str:
    parts = [p for p in (first, last) if p]
    return " ".join(parts) or "Sevadar"


def _format_phone(value: str | None) -> str:
    if not value:
        return EMPTY
    digits = "".join(ch for ch in value if ch.isdigit())
    if len(digits) == 10:
        return f"{digits[:4]} {digits[4:7]} {digits[7:]}"
    return value


def _format_date_long(iso: str | None) -> str:
    if not iso:
        return ""
    try:
        return date.fromisoformat(iso[:10]).strftime("%d %B %Y")
    except ValueError:
        return iso


def _team(item: ProfileSevaHistoryItem) -> str:
    parts = [p for p in (item.category, item.area) if p]
    return " - ".join(parts) if parts else EMPTY


def _primary_emergency(
    contacts: list[ProfileEmergencyContact],
) -> ProfileEmergencyContact | None:
    if not contacts:
        return None
    for contact in contacts:
        if contact.is_primary:
            return contact
    return contacts[0]


def _ensure_latin_profile_text(data: SevadarProfilePdfInput) -> None:
    values = [
        data.sevadar_id,
        data.first_name,
        data.last_name,
        data.mobile,
        data.email,
        data.suburb,
        data.state,
        data.centre_name,
        data.current_occupation,
        *data.languages,
        *(certificate.name for certificate in data.certificates),
        *(value for contact in data.emergency_contacts for value in (contact.name, contact.phone)),
        *(
            value
            for item in data.seva_history
            for value in (
                item.category,
                item.area,
                item.role,
                item.status,
                item.start_date,
                item.end_date,
            )
        ),
    ]
    ensure_latin_pdf_text(*values)


def profile_pdf_filename(data: SevadarProfilePdfInput) -> str:
    return f"sevadar-{data.sevadar_id}.pdf"


class _ProfilePDF(FPDF):
    def __init__(self) -> None:
        super().__init__(orientation="P", unit="mm", format="A4")
        self.profile_font = register_pdf_fonts(self)
        self.set_auto_page_break(auto=False)
        self.set_margins(MARGIN, MARGIN, MARGIN)
        self.add_page()
        self._y = 20.0

    @property
    def cursor_y(self) -> float:
        return self._y

    @cursor_y.setter
    def cursor_y(self, value: float) -> None:
        self._y = value

    def ensure_space(self, need_mm: float) -> None:
        if self._y + need_mm > FOOTER_Y - 8:
            self.add_page()
            self._y = 18.0

    def draw_kv(self, label: str, value: str) -> None:
        self.set_font(self.profile_font, "B", 10)
        self.set_text_color(*LABEL_GRAY)
        self.set_xy(LABEL_X, self._y)
        self.cell(62, 5, label)
        self.set_font(self.profile_font, "", 10)
        self.set_text_color(*VALUE_BLACK)
        self.set_xy(VALUE_X, self._y)
        line_h = 5.0
        before = self.page_no()
        self.multi_cell(VALUE_W, line_h, _pdf_text(value))
        after = self.page_no()
        if after > before:
            self._y = self.get_y() + 1.5
        else:
            self._y += max(line_h, self.get_y() - self._y) + 1.5

    def draw_section(self, title: str) -> None:
        self.ensure_space(12)
        self.set_fill_color(*SECTION_BLUE)
        self.ellipse(MARGIN + 1.0, self._y - 2.5, 1.8, 1.8, style="F")
        self.set_font(self.profile_font, "B", 13)
        self.set_text_color(*SECTION_BLUE)
        self.set_xy(MARGIN + 5.0, self._y)
        self.cell(0, 6, title)
        self._y += 8.0


def _render_seva_table(
    pdf: _ProfilePDF,
    title: str,
    rows: list[ProfileSevaHistoryItem],
) -> None:
    pdf.ensure_space(18)
    pdf.set_font(pdf.profile_font, "B", 10.5)
    pdf.set_text_color(*SECTION_BLUE)
    pdf.set_xy(MARGIN + 1.0, pdf.cursor_y)
    pdf.cell(0, 5, title)
    pdf.cursor_y += 6.0

    cols = [
        (MARGIN + 1.0, 72.0, "Assigned team"),
        (MARGIN + 74.0, 31.0, "Role"),
        (MARGIN + 106.0, 35.0, "Start date"),
        (MARGIN + 142.0, 38.0, "End date"),
    ]
    pdf.set_font(pdf.profile_font, "B", 9)
    pdf.set_text_color(*TABLE_HEADER)
    for x, _, label in cols:
        pdf.set_xy(x, pdf.cursor_y)
        pdf.cell(0, 4, label)
    pdf.cursor_y += 5.0
    pdf.set_draw_color(205, 205, 205)
    pdf.line(MARGIN + 1.0, pdf.cursor_y, 210.0 - MARGIN, pdf.cursor_y)
    pdf.cursor_y += 4.0

    pdf.set_font(pdf.profile_font, "", 9.5)
    if not rows:
        pdf.set_text_color(*MUTED_GRAY)
        pdf.set_xy(MARGIN + 1.0, pdf.cursor_y)
        pdf.cell(0, 5, "None")
        pdf.cursor_y += 8.0
        return

    sorted_rows = sorted(rows, key=lambda item: item.start_date or "")
    for item in sorted_rows:
        cells = [
            _pdf_text(_team(item)),
            ROLE_LABEL.get(item.role or "", item.role or EMPTY),
            _pdf_text(_format_date_long(item.start_date) or EMPTY),
            _pdf_text(_format_date_long(item.end_date) if item.end_date else "till date"),
        ]
        wrapped: list[list[str]] = []
        max_lines = 1
        for (x, width, _), text in zip(cols, cells, strict=True):
            pdf.set_xy(x, pdf.cursor_y)
            lines = pdf.multi_cell(width, 4.2, text, split_only=True)
            wrapped.append(lines)
            max_lines = max(max_lines, len(lines))
        row_h = max_lines * 4.2 + 1.5
        pdf.ensure_space(row_h)
        for (x, width, _), lines in zip(cols, wrapped, strict=True):
            pdf.set_text_color(30, 30, 30)
            pdf.set_xy(x, pdf.cursor_y)
            pdf.multi_cell(width, 4.2, "\n".join(lines))
        pdf.cursor_y += row_h
    pdf.cursor_y += 3.0


def render_sevadar_profile_pdf(
    data: SevadarProfilePdfInput,
    *,
    generated_at: datetime,
    display_timezone: ZoneInfo,
) -> bytes:
    """Render the sevadar profile sheet as PDF bytes."""
    _ensure_latin_profile_text(data)
    pdf = _ProfilePDF()
    name = _full_name(data.first_name, data.last_name)

    pdf.set_font(pdf.profile_font, "B", 17)
    pdf.set_text_color(20, 20, 20)
    pdf.set_xy(MARGIN, pdf.cursor_y)
    pdf.cell(0, 8, f"{name} - Sevadar Profile")
    pdf.cursor_y += 5.0
    pdf.set_draw_color(*SECTION_BLUE)
    pdf.set_line_width(0.5)
    pdf.line(MARGIN, pdf.cursor_y, 210.0 - MARGIN, pdf.cursor_y)
    pdf.set_line_width(0.2)
    pdf.cursor_y += 8.0

    age = data.reference_year - data.birth_year if data.birth_year is not None else None
    emergency = _primary_emergency(data.emergency_contacts)
    suburb_parts = [
        data.suburb,
        STATE_LABEL.get(data.state or "", data.state) if data.state else None,
    ]
    suburb_display = _pdf_text(" - ".join(p for p in suburb_parts if p) or EMPTY)

    pdf.draw_section("Personal Information")
    pdf.draw_kv("Contact Number:", _format_phone(data.mobile))
    pdf.draw_kv("Email:", _pdf_text(data.email))
    pdf.draw_kv("Suburb:", suburb_display)
    pdf.draw_kv("Centre:", _pdf_text(data.centre_name))
    pdf.draw_kv("Age:", str(age) if age is not None else EMPTY)
    pdf.draw_kv("Languages:", _pdf_text(", ".join(data.languages) or EMPTY))
    if emergency is None:
        emergency_text = EMPTY
    elif emergency.phone:
        emergency_text = f"{emergency.name} - {_format_phone(emergency.phone)}"
    else:
        emergency_text = emergency.name
    pdf.draw_kv("Emergency Contact:", emergency_text)
    pdf.cursor_y += 3.0

    pdf.draw_section("Work Experience")
    pdf.draw_kv("Occupation:", _pdf_text(data.current_occupation))
    pdf.draw_kv("Relevant Work Experience (Yrs):", "None")
    cert_names = _pdf_text(", ".join(cert.name for cert in data.certificates) or EMPTY)
    pdf.draw_kv("Certificates:", cert_names)
    pdf.cursor_y += 3.0

    history = data.seva_history
    _render_seva_table(
        pdf,
        "Current seva",
        [item for item in history if item.status == "ACTIVE"],
    )
    _render_seva_table(
        pdf,
        "Previous seva",
        [item for item in history if item.status != "ACTIVE"],
    )

    local = generated_at.astimezone(display_timezone)
    footer = (
        f"This document is auto generated from SIMS on "
        f"{local.strftime('%d %B %Y')}, {local.strftime('%I:%M %p').lstrip('0')}."
    )
    pdf.set_font(pdf.profile_font, "I", 8.5)
    pdf.set_text_color(*MUTED_GRAY)
    pdf.set_xy(MARGIN, FOOTER_Y)
    pdf.cell(0, 4, footer)

    raw = pdf.output()
    if isinstance(raw, (bytes, bytearray)):
        return bytes(raw)
    return str(raw).encode("latin1")
