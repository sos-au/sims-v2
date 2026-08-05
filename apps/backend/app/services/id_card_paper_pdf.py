"""Paper Print (PDF) layout — ported from sims `idcard-generation` pdf_generator.

Geometry, photo/QR sizes and fonts match v1 `sevamgmt/idcards/pdf_generator.py`.
Centre name is taken from the centre record (v1 hardcoded \"Sydney\").
QR payload is the opaque credential token (Decision 006), not a member id.
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

import qrcode
from fpdf import FPDF

try:
    from fpdf.enums import RenderStyle
except ImportError:  # pragma: no cover
    RenderStyle = None  # type: ignore[misc, assignment]

# ---------------------------------------------------------------------------
# Fonts (from v1 reference_id_fonts + pdfplumber inspection)
# ---------------------------------------------------------------------------
BASE_FONT_FAMILY = "Helvetica"

ARIAL_REG_PATHS = [
    "/usr/share/fonts/truetype/msttcorefonts/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "C:/Windows/Fonts/arial.ttf",
    os.path.expanduser("~/Library/Fonts/Arial.ttf"),
]

ARIAL_BOLD_PATHS = [
    "/usr/share/fonts/truetype/msttcorefonts/Arial_Bold.ttf",
    "/usr/share/fonts/truetype/msttcorefonts/arialbd.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    os.path.expanduser("~/Library/Fonts/Arial Bold.ttf"),
]

CALIBRI_BOLD_PATHS = [
    "/usr/share/fonts/truetype/msttcorefonts/calibrib.ttf",
    "C:/Windows/Fonts/calibrib.ttf",
    os.path.expanduser("~/Library/Fonts/Calibri Bold.ttf"),
]

# ---------------------------------------------------------------------------
# Layout constants (mm) — keep in lockstep with v1
# ---------------------------------------------------------------------------
PT_MM = 25.4 / 72

PAGE_W, PAGE_H = 210, 297

MARGIN_L = 26.04 * PT_MM
MARGIN_T = 6.06 * PT_MM
CARD_W = (510.94 - 26.04) * PT_MM
CARD_H = (165.32 - 6.06) * PT_MM
CARDS_PER_PAGE = 5

NUDGE_MM = 1.0
CENTRE_NAME_X = (120.0 - 26.04) * PT_MM - NUDGE_MM

HEADER_Y = (24.18 - 6.06) * PT_MM - 3.0
CENTRE_Y = (42.71 - 6.06) * PT_MM - 3.0
CENTRE_CELL_H = (58.67 - 42.71) * PT_MM

NAME_X = (98.9 - 26.04) * PT_MM - NUDGE_MM
NAME_Y = (153.57 - 6.06 - 10) * PT_MM
NAME_CELL_W = (323.93 - 98.9) * PT_MM

CARD_ID_X = (400.5 - 26.04) * PT_MM - NUDGE_MM

IMG_SIZE_MM = 68.2 * PT_MM
PHOTO_X = (36.6 - 26.04) * PT_MM
PHOTO_Y = (69.35 - 6.06) * PT_MM - 3.0
QR_X = (182.9 - 26.04) * PT_MM
QR_Y = (70.9 - 6.06) * PT_MM - 3.0

PHOTO_W_MM = IMG_SIZE_MM + 1.0
PHOTO_H_MM = IMG_SIZE_MM + 1.0

RETBOX_X = (323.93 - 26.04) * PT_MM - 5.0
RETBOX_Y = (98.9 - 6.06) * PT_MM - 6.0
RETBOX_W = (472.3 - 313.97) * PT_MM + 4.0
RETBOX_H = (108.384 - 49.44) * PT_MM + 5.0
RETBOX_R = 2 + (5 * PT_MM)

RETBOX_TOP_PAD = 1.0
RETBOX_LINE_H = (RETBOX_H - 2 * RETBOX_TOP_PAD) / 3

BORDER_GRAY = (166, 166, 166)

DEFAULT_RETURN_ADDR = [
    "If lost/found, please return to:",
    "1530 Elizabeth Drive",
    "Cecil Park NSW 2178",
]

# QR generation parameters from v1 generate_id_master / pdf_generator
QR_VERSION = 1
QR_BOX_SIZE = 10
QR_BORDER = 5


@dataclass(frozen=True)
class PaperCardRenderInput:
    card_code: str
    sevadar_name: str
    centre_name: str
    qr_token: str
    photo_bytes: bytes | None
    photo_suffix: str = ".jpg"


def _ensure_bytes(pdf_data: object) -> bytes:
    if isinstance(pdf_data, bytes):
        return pdf_data
    if isinstance(pdf_data, bytearray):
        return bytes(pdf_data)
    if isinstance(pdf_data, str):
        return pdf_data.encode("latin1")
    raise TypeError(f"Unexpected PDF output type: {type(pdf_data)}")


def _generate_qr_image(token: str, dest_path: Path) -> None:
    """Encode the opaque QR token as JPEG (v1 size/error-correction settings)."""
    qr = qrcode.QRCode(
        version=QR_VERSION,
        error_correction=qrcode.constants.ERROR_CORRECT_H,
        box_size=QR_BOX_SIZE,
        border=QR_BORDER,
    )
    qr.add_data(token)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    buf = BytesIO()
    img.save(buf, format="JPEG")
    dest_path.write_bytes(buf.getvalue())


class IDCardPDF(FPDF):
    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)

        self._font_body = BASE_FONT_FAMILY
        self._font_bold = BASE_FONT_FAMILY
        self._addr_font_bold = BASE_FONT_FAMILY

        for path in ARIAL_REG_PATHS:
            if path and os.path.isfile(path):
                try:
                    self.add_font("ArialRef", "", path)
                    self._font_body = "ArialRef"
                    break
                except Exception:
                    pass

        for path in ARIAL_BOLD_PATHS:
            if path and os.path.isfile(path):
                try:
                    self.add_font("ArialRef", "B", path)
                    self._font_bold = "ArialRef"
                    break
                except Exception:
                    pass

        for path in CALIBRI_BOLD_PATHS:
            if path and os.path.isfile(path):
                try:
                    self.add_font("CalibRef", "B", path)
                    self._addr_font_bold = "CalibRef"
                    break
                except Exception:
                    pass

    def draw_page_grid(self) -> None:
        self.set_draw_color(*BORDER_GRAY)
        self.set_line_width(0.3)
        block_w = CARD_W
        block_h = CARDS_PER_PAGE * CARD_H
        self.rect(MARGIN_L, MARGIN_T, block_w, block_h)
        for i in range(1, CARDS_PER_PAGE):
            y = MARGIN_T + i * CARD_H
            self.line(MARGIN_L, y, MARGIN_L + block_w, y)

    def draw_card(
        self,
        cx: float,
        cy: float,
        *,
        card_code: str,
        name: str,
        centre_name: str,
        qr_path: str,
        photo_path: str,
        return_addr: list[str],
    ) -> None:
        display_centre = (centre_name or "").strip() or "Centre"

        self.set_font(self._font_body, "", 14.04)
        centre_w = self.get_string_width(display_centre)
        centre_center_x = cx + CENTRE_NAME_X + centre_w / 2

        self.set_font(self._font_bold, "B", 18.0)
        self.set_text_color(0, 0, 0)
        sos_w = self.get_string_width("SOS")
        sos_left_nudge_mm = 1.05
        self.set_xy(centre_center_x - sos_w / 2 - sos_left_nudge_mm, cy + HEADER_Y)
        self.cell(sos_w + 2, 7, "SOS")

        self.set_font(self._font_bold, "B", 15.04)
        self.set_xy(cx + CARD_ID_X, cy + HEADER_Y - 1.0)
        self.cell(40, 7, card_code, align="L")

        self.set_font(self._font_body, "", 14.04)
        self.set_xy(cx + CENTRE_NAME_X, cy + CENTRE_Y)
        self.cell(50, CENTRE_CELL_H, display_centre)

        self._place_image(
            photo_path,
            cx + PHOTO_X,
            cy + PHOTO_Y,
            "No Photo",
            draw_box=True,
            w=PHOTO_W_MM,
            h=PHOTO_H_MM,
        )
        self._place_image(
            qr_path,
            cx + QR_X,
            cy + QR_Y,
            "No QR",
            draw_box=False,
            w=IMG_SIZE_MM,
            h=IMG_SIZE_MM,
        )

        self.set_draw_color(0, 0, 0)
        self.set_line_width(0.35)
        rx, ry = cx + RETBOX_X, cy + RETBOX_Y
        if hasattr(self, "_draw_rounded_rect") and RenderStyle is not None:
            self._draw_rounded_rect(rx, ry, RETBOX_W, RETBOX_H, RenderStyle.D, True, RETBOX_R)
        else:
            self.rect(rx, ry, RETBOX_W, RETBOX_H)

        self.set_font(self._addr_font_bold, "B", 10.04)
        self.set_text_color(0, 0, 0)
        text_y = cy + RETBOX_Y + RETBOX_TOP_PAD
        for j, line in enumerate(return_addr):
            self.set_xy(cx + RETBOX_X, text_y + j * RETBOX_LINE_H)
            self.cell(RETBOX_W, RETBOX_LINE_H, line, align="C")

        self.set_font(self._font_bold, "B", 14.04)
        self.set_text_color(0, 0, 0)
        self.set_xy(cx + NAME_X, cy + NAME_Y)
        self.cell(NAME_CELL_W, 6, name, align="L")

    def _place_image(
        self,
        path: str,
        x: float,
        y: float,
        placeholder_label: str,
        *,
        draw_box: bool = True,
        w: float | None = None,
        h: float | None = None,
    ) -> None:
        w = IMG_SIZE_MM if w is None else w
        h = IMG_SIZE_MM if h is None else h

        if draw_box:
            self.set_draw_color(*BORDER_GRAY)
            self.set_line_width(0.2)
            self.rect(x, y, w, h, "D")

        if path and Path(path).is_file():
            try:
                self.image(path, x, y, w, h)
                return
            except Exception:
                pass

        self.set_fill_color(230, 230, 230)
        self.rect(x, y, w, h, "DF")
        if draw_box:
            self.set_draw_color(*BORDER_GRAY)
            self.rect(x, y, w, h, "D")

        self.set_font(self._font_body, "", 7)
        self.set_text_color(140, 140, 140)
        self.set_xy(x, y + h / 2 - 2)
        self.cell(w, 4, placeholder_label, align="C")


def return_address_for_centre(
    *,
    street_address: str | None,
    suburb: str | None,
    state: str | None,
    postcode: str | None,
) -> list[str]:
    street = (street_address or "").strip()
    suburb_s = (suburb or "").strip()
    state_s = (state or "").strip()
    post = (postcode or "").strip()
    if not street and not suburb_s:
        return list(DEFAULT_RETURN_ADDR)
    line3 = " ".join(p for p in (suburb_s, state_s, post) if p).strip()
    lines = ["If lost/found, please return to:", street or suburb_s]
    if line3 and line3 != street:
        lines.append(line3)
    while len(lines) < 3:
        lines.append("")
    return lines[:3]


def generate_paper_print_pdf_bytes(
    cards: list[PaperCardRenderInput],
    *,
    return_address_lines: list[str] | None = None,
) -> bytes:
    """Generate A4 Paper Print PDF (5 cards/page). Does not mutate card status."""
    if not cards:
        raise ValueError("No cards provided")
    addr = return_address_lines or list(DEFAULT_RETURN_ADDR)

    pdf = IDCardPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=False)

    with tempfile.TemporaryDirectory(prefix="sims_idcards_") as tmp_dir:
        tmp = Path(tmp_dir)
        for i, card in enumerate(cards):
            slot = i % CARDS_PER_PAGE
            if slot == 0:
                pdf.add_page()
                pdf.draw_page_grid()

            qr_path = ""
            if card.qr_token:
                qr_file = tmp / f"qr_{i}.jpg"
                _generate_qr_image(card.qr_token, qr_file)
                qr_path = str(qr_file)

            photo_path = ""
            if card.photo_bytes:
                if card.photo_suffix.startswith("."):
                    suffix = card.photo_suffix
                else:
                    suffix = f".{card.photo_suffix}"
                if suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp"}:
                    suffix = ".jpg"
                photo_file = tmp / f"photo_{i}{suffix}"
                photo_file.write_bytes(card.photo_bytes)
                photo_path = str(photo_file)

            cx = MARGIN_L
            cy = MARGIN_T + slot * CARD_H
            pdf.draw_card(
                cx,
                cy,
                card_code=card.card_code,
                name=card.sevadar_name,
                centre_name=card.centre_name,
                qr_path=qr_path,
                photo_path=photo_path,
                return_addr=addr,
            )

        return _ensure_bytes(pdf.output())
