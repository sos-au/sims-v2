"""Paper Print (PDF) renderer.

Only physical card geometry is retained from the legacy layout. Card content is
provided by the approved centre-scoped template and batch snapshot.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

import qrcode
from fpdf import FPDF
from PIL import Image, ImageOps

from app.services.pdf_fonts import ensure_latin_pdf_text, register_pdf_fonts

try:
    from fpdf.enums import RenderStyle
except ImportError:  # pragma: no cover
    RenderStyle = None  # type: ignore[misc, assignment]

# ---------------------------------------------------------------------------
# Renderer constants
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Approved physical card geometry (mm)
# ---------------------------------------------------------------------------
PT_MM = 25.4 / 72

PAGE_W, PAGE_H = 210, 297

MARGIN_T = 6.06 * PT_MM
CARD_W = (510.94 - 26.04) * PT_MM
CARD_H = (165.32 - 6.06) * PT_MM
MARGIN_L = (PAGE_W - CARD_W) / 2
CARDS_PER_PAGE = 5

NUDGE_MM = 1.0
CENTRE_NAME_X = (120.0 - 26.04) * PT_MM - NUDGE_MM

HEADER_Y = (24.18 - 6.06) * PT_MM - 3.0
CENTRE_Y = (42.71 - 6.06) * PT_MM - 3.0
CENTRE_CELL_H = (58.67 - 42.71) * PT_MM

NAME_X = (98.9 - 26.04) * PT_MM - NUDGE_MM
NAME_CELL_W = (323.93 - 98.9) * PT_MM
NAME_CELL_H = 5.0
PHOTO_NAME_GAP_MM = 3.0

CARD_ID_X = (400.5 - 26.04) * PT_MM - NUDGE_MM

IMG_SIZE_MM = 68.2 * PT_MM
PHOTO_X = (36.6 - 26.04) * PT_MM
PHOTO_Y = (69.35 - 6.06) * PT_MM - 3.0
QR_X = (182.9 - 26.04) * PT_MM
QR_Y = (70.9 - 6.06) * PT_MM - 3.0

PHOTO_W_MM = IMG_SIZE_MM
PHOTO_H_MM = IMG_SIZE_MM
NAME_Y = min(
    PHOTO_Y + PHOTO_H_MM + PHOTO_NAME_GAP_MM,
    CARD_H - NAME_CELL_H - 0.5,
)

RETBOX_X = (323.93 - 26.04) * PT_MM - 5.0
RETBOX_Y = (98.9 - 6.06) * PT_MM - 6.0
RETBOX_W = (472.3 - 313.97) * PT_MM + 4.0
RETBOX_H = (108.384 - 49.44) * PT_MM + 5.0
RETBOX_R = 2 + (5 * PT_MM)

RETBOX_TOP_PAD = 1.0
RETBOX_LINE_H = (RETBOX_H - 2 * RETBOX_TOP_PAD) / 3

BORDER_GRAY = (166, 166, 166)

# Stable QR rendering parameters for card output. M gives 15% recovery while
# keeping URL payloads materially less dense than H (30%).
QR_VERSION = None
QR_BOX_SIZE = 10
QR_BORDER = 4
QR_ERROR_CORRECTION = qrcode.constants.ERROR_CORRECT_M
PHOTO_OUTPUT_SIZE = 800


@dataclass(frozen=True)
class PaperCardRenderInput:
    card_code: str
    sevadar_name: str
    centre_name: str
    qr_payload: str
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


def _generate_qr_image(payload: str, dest_path: Path) -> None:
    """Encode canonical check-in URL as lossless PNG for card output."""
    qr = qrcode.QRCode(
        version=QR_VERSION,
        error_correction=QR_ERROR_CORRECTION,
        box_size=QR_BOX_SIZE,
        border=QR_BORDER,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    buf = BytesIO()
    img.save(buf, format="PNG", optimize=True)
    dest_path.write_bytes(buf.getvalue())


def _square_photo_bytes(data: bytes) -> bytes:
    try:
        with Image.open(BytesIO(data)) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
            fitted = ImageOps.contain(
                image,
                (PHOTO_OUTPUT_SIZE, PHOTO_OUTPUT_SIZE),
                method=Image.Resampling.LANCZOS,
            )
            background = image.getpixel((0, 0))
            canvas = Image.new("RGB", (PHOTO_OUTPUT_SIZE, PHOTO_OUTPUT_SIZE), background)
            canvas.paste(
                fitted,
                (
                    (PHOTO_OUTPUT_SIZE - fitted.width) // 2,
                    (PHOTO_OUTPUT_SIZE - fitted.height) // 2,
                ),
            )
            output = BytesIO()
            canvas.save(output, format="JPEG", quality=92, optimize=True)
            return output.getvalue()
    except Exception as exc:
        raise ValueError("Required card image could not be rendered.") from exc


class IDCardPDF(FPDF):
    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)

        self._font_body = register_pdf_fonts(self)
        self._font_bold = self._font_body
        self._addr_font_bold = self._font_body

    def draw_page_grid(self) -> None:
        self.set_draw_color(*BORDER_GRAY)
        self.set_line_width(0.3)
        block_w = CARD_W
        block_h = CARDS_PER_PAGE * CARD_H
        self.rect(MARGIN_L, MARGIN_T, block_w, block_h)
        for i in range(1, CARDS_PER_PAGE):
            y = MARGIN_T + i * CARD_H
            self.line(MARGIN_L, y, MARGIN_L + block_w, y)

    def _set_fitted_font(
        self,
        family: str,
        style: str,
        text: str,
        *,
        max_width: float,
        size: float,
        minimum: float,
    ) -> None:
        fitted = size
        while fitted > minimum:
            self.set_font(family, style, fitted)
            if self.get_string_width(text) <= max_width:
                return
            fitted -= 0.5
        self.set_font(family, style, minimum)
        if self.get_string_width(text) > max_width:
            raise ValueError("Card template text does not fit the approved geometry.")

    def draw_card(
        self,
        cx: float,
        cy: float,
        *,
        card_code: str,
        name: str,
        centre_name: str,
        sos_label: str,
        qr_path: str,
        photo_path: str,
        return_addr: list[str],
    ) -> None:
        display_centre = centre_name.strip()
        display_sos = sos_label.strip()
        if not display_centre:
            raise ValueError("Centre name is required by the card template.")
        if not display_sos:
            raise ValueError("SOS label is required by the card template.")

        self._set_fitted_font(
            self._font_body,
            "",
            display_centre,
            max_width=48,
            size=14.04,
            minimum=8,
        )
        centre_w = self.get_string_width(display_centre)
        centre_center_x = cx + CENTRE_NAME_X + centre_w / 2

        self._set_fitted_font(
            self._font_bold,
            "B",
            display_sos,
            max_width=RETBOX_X - CENTRE_NAME_X - 4,
            size=18.0,
            minimum=10,
        )
        self.set_text_color(0, 0, 0)
        sos_w = self.get_string_width(display_sos)
        sos_left_nudge_mm = 1.05
        self.set_xy(centre_center_x - sos_w / 2 - sos_left_nudge_mm, cy + HEADER_Y)
        self.cell(sos_w + 2, 7, display_sos)

        self._set_fitted_font(
            self._font_bold,
            "B",
            card_code,
            max_width=CARD_W - CARD_ID_X - 2,
            size=15.04,
            minimum=8,
        )
        self.set_xy(cx + CARD_ID_X, cy + HEADER_Y - 1.0)
        self.cell(40, 7, card_code, align="L")

        self._set_fitted_font(
            self._font_body,
            "",
            display_centre,
            max_width=48,
            size=14.04,
            minimum=8,
        )
        self.set_xy(cx + CENTRE_NAME_X, cy + CENTRE_Y)
        self.cell(50, CENTRE_CELL_H, display_centre)

        self._place_image(
            photo_path,
            cx + PHOTO_X,
            cy + PHOTO_Y,
            "No Photo",
            draw_box=True,
            required=True,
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

        self.set_text_color(0, 0, 0)
        text_y = cy + RETBOX_Y + RETBOX_TOP_PAD
        for j, line in enumerate(return_addr):
            self._set_fitted_font(
                self._addr_font_bold,
                "B",
                line,
                max_width=RETBOX_W - 2,
                size=10.04,
                minimum=6,
            )
            self.set_xy(cx + RETBOX_X, text_y + j * RETBOX_LINE_H)
            self.cell(RETBOX_W, RETBOX_LINE_H, line, align="C")

        self._set_fitted_font(
            self._font_bold,
            "B",
            name,
            max_width=NAME_CELL_W,
            size=14.04,
            minimum=8,
        )
        self.set_text_color(0, 0, 0)
        self.set_xy(cx + NAME_X, cy + NAME_Y)
        self.cell(NAME_CELL_W, NAME_CELL_H, name, align="L")

    def _place_image(
        self,
        path: str,
        x: float,
        y: float,
        placeholder_label: str,
        *,
        draw_box: bool = True,
        required: bool = False,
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
            except Exception as exc:
                if required:
                    raise ValueError("Required card image could not be rendered.") from exc
        elif required:
            raise ValueError("Required card image is missing.")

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
    label: str,
    street_address: str | None,
    suburb: str | None,
    state: str | None,
    postcode: str | None,
) -> list[str]:
    label_s = label.strip()
    street = (street_address or "").strip()
    suburb_s = (suburb or "").strip()
    state_s = (state or "").strip()
    post = (postcode or "").strip()
    if not label_s:
        raise ValueError("Return-address label is not configured.")
    if not street and not suburb_s:
        raise ValueError("Centre return address is not configured.")
    lines = [label_s, street or suburb_s]
    line3 = " ".join(p for p in ((suburb_s, state_s, post) if street else (state_s, post)) if p)
    if line3:
        lines.append(line3)
    while len(lines) < 3:
        lines.append("")
    return lines[:3]


def generate_paper_print_pdf_bytes(
    cards: list[PaperCardRenderInput],
    *,
    return_address_lines: list[str],
    sos_label: str,
) -> bytes:
    """Generate A4 Paper Print PDF (5 cards/page). Does not mutate card status."""
    if not cards:
        raise ValueError("No cards provided")
    addr = [line.strip() for line in return_address_lines[:3]]
    if len(addr) != 3 or not any(addr):
        raise ValueError("Three return-address lines are required by the card template.")
    if not sos_label.strip():
        raise ValueError("SOS label is required by the card template.")
    ensure_latin_pdf_text(
        sos_label,
        *addr,
        *(
            value
            for card in cards
            for value in (card.card_code, card.sevadar_name, card.centre_name)
        ),
    )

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
            if card.qr_payload:
                qr_file = tmp / f"qr_{i}.png"
                _generate_qr_image(card.qr_payload, qr_file)
                qr_path = str(qr_file)

            photo_path = ""
            if card.photo_bytes:
                photo_file = tmp / f"photo_{i}.jpg"
                photo_file.write_bytes(_square_photo_bytes(card.photo_bytes))
                photo_path = str(photo_file)

            cx = MARGIN_L
            cy = MARGIN_T + slot * CARD_H
            pdf.draw_card(
                cx,
                cy,
                card_code=card.card_code,
                name=card.sevadar_name,
                centre_name=card.centre_name,
                sos_label=sos_label,
                qr_path=qr_path,
                photo_path=photo_path,
                return_addr=addr,
            )

        return _ensure_bytes(pdf.output())
