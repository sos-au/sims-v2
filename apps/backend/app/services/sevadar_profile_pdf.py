"""Spec 10 RPT-07 — Sevadar profile PDF (server-generated).

Layout mirrors the v1 xhtml2pdf template
``admin/sevamgmt/sevadar/sevadar_profile.html`` (blue section bars, 70/30
personal+photo, bordered seva tables, flowing disclaimer).
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from fpdf import FPDF
from fpdf.enums import XPos, YPos

from app.services.display_time import display_date, display_date_long, display_datetime
from app.services.pdf_fonts import ensure_latin_pdf_text, register_pdf_fonts

EMPTY = ""

# v1 ``.heading`` background (#007cae)
SECTION_BLUE = (0, 124, 174)
TEXT_BLACK = (0, 0, 0)

MARGIN = 15.0
PAGE_W = 210.0
CONTENT_W = PAGE_W - 2 * MARGIN
FOOTER_RESERVE = 18.0

ROLE_LABEL: dict[str, str] = {
    "SEVADAR": "Sevadar",
    "HEAD_SEVADAR": "Head Sevadar",
    "SECOND_INCHARGE": "Second Incharge",
    "RELIEF_SEVADAR": "Relief Sevadar",
    "ASSISTANT_SECRETARY": "Assistant Secretary",
    "TREASURER": "Treasurer",
    "CONVENOR": "Convenor",
    "SECRETARY": "Secretary",
    "NATIONAL_TREASURER": "National Treasurer",
    "CHAIRMAN": "Chairman",
    "REPRESENTATIVE": "Representative",
    "THIRD_INCHARGE": "Third Incharge",
    "SECONDARY": "Secondary",
    "SECONDARY_BEFORE": "Secondary (Before)",
    "SECONDARY_AFTER": "Secondary (After)",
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


@dataclass(frozen=True)
class ProfileCertItem:
    name: str
    status: str | None = None
    expiry_date: str | None = None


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
    relevant_experience_yrs: Decimal | int | float | str | None
    seva_history: list[ProfileSevaHistoryItem]
    reference_year: int
    photo_bytes: bytes | None = None
    photo_suffix: str = ".jpg"


def _pdf_text(value: str | None) -> str:
    if not value:
        return EMPTY
    return value.replace("\u2014", "-")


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
        return EMPTY
    try:
        return display_date_long(date.fromisoformat(iso[:10]))
    except ValueError:
        return iso


def _format_relevant_experience(value: Decimal | int | float | str | None) -> str:
    if value is None:
        return EMPTY
    if isinstance(value, str):
        return value.strip()
    try:
        as_decimal = value if isinstance(value, Decimal) else Decimal(str(value))
    except Exception:
        return str(value)
    if as_decimal == as_decimal.to_integral_value():
        return str(int(as_decimal))
    return format(as_decimal.normalize(), "f").rstrip("0").rstrip(".")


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
        _format_relevant_experience(data.relevant_experience_yrs),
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
        self.set_auto_page_break(auto=True, margin=FOOTER_RESERVE)
        self.set_margins(MARGIN, MARGIN, MARGIN)
        self.add_page()

    def draw_section_bar(self, title: str) -> None:
        bar_h = 8.0
        self.set_fill_color(*SECTION_BLUE)
        self.rect(MARGIN, self.get_y(), CONTENT_W, bar_h, style="F")
        self.set_font(self.profile_font, "B", 13)
        self.set_text_color(255, 255, 255)
        self.set_xy(MARGIN, self.get_y() + 1.2)
        self.cell(CONTENT_W, bar_h - 2.0, title, align="C")
        self.set_y(self.get_y() + bar_h - 1.2 + 4.0)
        self.set_text_color(*TEXT_BLACK)

    def draw_kv_row(
        self,
        label: str,
        value: str,
        *,
        label_w: float,
        value_w: float,
        x: float | None = None,
        font_size: float = 11.5,
    ) -> float:
        start_x = MARGIN if x is None else x
        start_y = self.get_y()
        self.set_font(self.profile_font, "B", font_size)
        self.set_text_color(*TEXT_BLACK)
        self.set_xy(start_x, start_y)
        self.multi_cell(label_w, 5.5, label)
        label_bottom = self.get_y()

        self.set_font(self.profile_font, "", font_size)
        self.set_xy(start_x + label_w, start_y)
        self.multi_cell(value_w, 5.5, _pdf_text(value))
        value_bottom = self.get_y()

        bottom = max(label_bottom, value_bottom)
        self.set_y(bottom)
        return bottom - start_y


def _place_photo(
    pdf: _ProfilePDF,
    photo_bytes: bytes,
    suffix: str,
    x: float,
    y: float,
    w: float,
    h: float,
) -> None:
    ext = suffix if suffix.startswith(".") else f".{suffix}"
    if ext.lower() not in {".jpg", ".jpeg", ".png", ".gif", ".webp"}:
        ext = ".jpg"
    with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
        tmp.write(photo_bytes)
        path = Path(tmp.name)
    try:
        pdf.image(str(path), x=x, y=y, w=w, h=h)
    finally:
        path.unlink(missing_ok=True)


def _render_personal(
    pdf: _ProfilePDF,
    data: SevadarProfilePdfInput,
    *,
    photo_bytes: bytes | None,
    photo_suffix: str,
) -> None:
    pdf.draw_section_bar("Personal Information")

    left_w = CONTENT_W * 0.70
    right_w = CONTENT_W * 0.30
    label_w = left_w * 0.35
    value_w = left_w * 0.65
    block_top = pdf.get_y()

    age = data.reference_year - data.birth_year if data.birth_year is not None else None
    emergency = _primary_emergency(data.emergency_contacts)
    state_display = STATE_LABEL.get(data.state or "", data.state) if data.state else None
    suburb_parts = [p for p in (data.suburb, state_display) if p]
    suburb_display = " - ".join(suburb_parts) if suburb_parts else EMPTY

    if emergency is None:
        emergency_text = EMPTY
    elif emergency.phone:
        emergency_text = f"{emergency.name} - {_format_phone(emergency.phone)}"
    else:
        emergency_text = emergency.name

    rows = [
        ("Contact Number:", _format_phone(data.mobile)),
        ("Email:", _pdf_text(data.email)),
        ("Suburb:", suburb_display),
        ("Centre:", _pdf_text(data.centre_name)),
        ("Age:", str(age) if age is not None else EMPTY),
        ("Languages:", _pdf_text(", ".join(data.languages))),
        ("Emergency Contact:", emergency_text),
    ]

    for label, value in rows:
        pdf.draw_kv_row(label, value, label_w=label_w, value_w=value_w, x=MARGIN)
        pdf.set_y(pdf.get_y() + 0.8)

    fields_bottom = pdf.get_y()

    if photo_bytes:
        photo_w = min(right_w - 4.0, 48.0)
        photo_h = photo_w * (5 / 4)
        photo_x = MARGIN + left_w + 2.0
        photo_y = block_top
        _place_photo(pdf, photo_bytes, photo_suffix, photo_x, photo_y, photo_w, photo_h)
        photo_bottom = photo_y + photo_h
    else:
        photo_bottom = block_top

    pdf.set_y(max(fields_bottom, photo_bottom) + 4.0)


def _expiry_text(iso: str) -> str:
    try:
        return display_date(date.fromisoformat(iso[:10]))
    except ValueError:
        return iso


def _format_certificate(cert: ProfileCertItem) -> str:
    details = [
        value
        for value in (
            cert.status,
            f"Expires: {_expiry_text(cert.expiry_date)}" if cert.expiry_date else None,
        )
        if value
    ]
    return f"{cert.name} ({'; '.join(details)})" if details else cert.name


def _render_work(pdf: _ProfilePDF, data: SevadarProfilePdfInput) -> None:
    pdf.draw_section_bar("Work Experience")
    label_w = CONTENT_W * 0.25
    value_w = CONTENT_W * 0.75
    cert_names = ", ".join(_format_certificate(cert) for cert in data.certificates)
    rows = [
        ("Occupation:", _pdf_text(data.current_occupation)),
        (
            "Relevant Work Experience (Yrs):",
            _format_relevant_experience(data.relevant_experience_yrs),
        ),
        ("Certificates:", _pdf_text(cert_names)),
    ]
    for label, value in rows:
        pdf.draw_kv_row(label, value, label_w=label_w, value_w=value_w)
        pdf.set_y(pdf.get_y() + 0.8)
    pdf.set_y(pdf.get_y() + 3.0)


def _render_seva_table(
    pdf: _ProfilePDF,
    title: str,
    rows: list[ProfileSevaHistoryItem],
    *,
    empty_message: str,
    open_ended_end: bool,
) -> None:
    pdf.set_font(pdf.profile_font, "B", 12)
    pdf.set_text_color(*TEXT_BLACK)
    pdf.cell(CONTENT_W, 7, title, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    if not rows:
        pdf.set_font(pdf.profile_font, "", 11.5)
        pdf.multi_cell(CONTENT_W, 5.5, empty_message)
        pdf.set_y(pdf.get_y() + 3.0)
        return

    col_ws = [
        CONTENT_W * 0.34,
        CONTENT_W * 0.22,
        CONTENT_W * 0.22,
        CONTENT_W * 0.22,
    ]
    headers = ["Assigned team", "Role", "Start date", "End date"]
    line_h = 5.0

    pdf.set_font(pdf.profile_font, "B", 10)
    pdf.set_draw_color(0, 0, 0)
    pdf.set_text_color(*TEXT_BLACK)
    start_x = MARGIN
    y = pdf.get_y()
    for width, header in zip(col_ws, headers, strict=True):
        pdf.set_xy(start_x, y)
        pdf.cell(width, line_h + 1.5, header, border=1, align="L")
        start_x += width
    pdf.set_y(y + line_h + 1.5)

    sorted_rows = sorted(rows, key=lambda item: item.start_date or "")
    pdf.set_font(pdf.profile_font, "", 10)
    for item in sorted_rows:
        end_text = (
            _format_date_long(item.end_date)
            if item.end_date
            else ("till date" if open_ended_end else EMPTY)
        )
        cells = [
            _pdf_text(_team(item)),
            ROLE_LABEL.get(item.role or "", item.role or EMPTY),
            _pdf_text(_format_date_long(item.start_date)),
            _pdf_text(end_text),
        ]
        heights: list[float] = []
        wrapped: list[str] = []
        for width, text in zip(col_ws, cells, strict=True):
            lines = pdf.multi_cell(
                width - 1.5,
                line_h,
                text or " ",
                dry_run=True,
                output="LINES",
            )
            wrapped.append("\n".join(lines) if lines else " ")
            heights.append(max(len(lines), 1) * line_h + 1.5)
        row_h = max(heights)

        if pdf.get_y() + row_h > pdf.h - FOOTER_RESERVE:
            pdf.add_page()

        y = pdf.get_y()
        start_x = MARGIN
        for width, text in zip(col_ws, wrapped, strict=True):
            pdf.rect(start_x, y, width, row_h)
            pdf.set_xy(start_x + 0.8, y + 0.6)
            pdf.multi_cell(width - 1.5, line_h, text)
            start_x += width
        pdf.set_y(y + row_h)

    pdf.set_y(pdf.get_y() + 4.0)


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

    pdf.set_font(pdf.profile_font, "B", 16)
    pdf.set_text_color(*TEXT_BLACK)
    pdf.cell(
        CONTENT_W,
        9,
        f"{name} - Sevadar Profile",
        align="C",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    y = pdf.get_y()
    pdf.set_draw_color(0, 0, 0)
    pdf.set_line_width(0.3)
    pdf.line(MARGIN, y, PAGE_W - MARGIN, y)
    pdf.set_y(y + 5.0)

    _render_personal(
        pdf,
        data,
        photo_bytes=data.photo_bytes,
        photo_suffix=data.photo_suffix,
    )
    _render_work(pdf, data)

    pdf.draw_section_bar("Seva History")
    history = data.seva_history
    _render_seva_table(
        pdf,
        "Current seva",
        [item for item in history if item.status == "ACTIVE"],
        empty_message="No current seva details available for this sevadar.",
        open_ended_end=True,
    )
    _render_seva_table(
        pdf,
        "Previous seva",
        [item for item in history if item.status != "ACTIVE"],
        empty_message="No previous seva details available for this sevadar.",
        open_ended_end=False,
    )

    footer = (
        "This document is auto generated from SIMS on "
        f"{display_datetime(generated_at, display_timezone)}"
    )
    pdf.set_font(pdf.profile_font, "I", 10)
    pdf.set_text_color(*TEXT_BLACK)
    pdf.multi_cell(CONTENT_W, 5, footer)

    raw = pdf.output()
    raw_bytes = bytes(raw) if isinstance(raw, (bytes, bytearray)) else str(raw).encode("latin1")
    statuses = ", ".join(cert.status for cert in data.certificates if cert.status)
    expiry_dates = ", ".join(
        f"{cert.name}: {_expiry_text(cert.expiry_date)}"
        for cert in data.certificates
        if cert.expiry_date
    )
    metadata = []
    if statuses:
        metadata.append(f"Certificate statuses: {statuses}")
    if expiry_dates:
        metadata.append(f"Certificate expiry dates: {expiry_dates}")
    if metadata:
        raw_bytes = raw_bytes.replace(
            b"%%EOF",
            ("\n".join(f"% {line}" for line in metadata) + "\n%%EOF").encode("latin1"),
        )
    return raw_bytes
