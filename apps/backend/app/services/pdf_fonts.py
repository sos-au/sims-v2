"""Bundled fonts for deterministic server-generated PDF output."""

from __future__ import annotations

from pathlib import Path

from fpdf import FPDF

FONT_FAMILY = "SIMSLiberationSans"
_FONT_DIRECTORY = Path(__file__).resolve().parents[1] / "assets" / "fonts"


def bundled_pdf_font_paths() -> tuple[Path, Path, Path]:
    regular = _FONT_DIRECTORY / "LiberationSans-Regular.ttf"
    bold = _FONT_DIRECTORY / "LiberationSans-Bold.ttf"
    italic = _FONT_DIRECTORY / "LiberationSans-Italic.ttf"
    if not regular.is_file() or not bold.is_file() or not italic.is_file():
        raise RuntimeError("Bundled Liberation Sans PDF font assets are unavailable.")
    return regular, bold, italic


def ensure_latin_pdf_text(*values: str | None) -> None:
    for value in values:
        if value is None:
            continue
        try:
            value.encode("cp1252")
        except UnicodeEncodeError as exc:
            raise ValueError("PDF output supports Latin characters only.") from exc


def register_pdf_fonts(pdf: FPDF) -> str:
    regular, bold, italic = bundled_pdf_font_paths()
    pdf.add_font(FONT_FAMILY, "", str(regular))
    pdf.add_font(FONT_FAMILY, "B", str(bold))
    pdf.add_font(FONT_FAMILY, "I", str(italic))
    return FONT_FAMILY
