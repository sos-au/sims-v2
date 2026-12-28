"""One rule for turning stored codes into plain words.

The activity log and every export read this module, so a code reads the same on
screen and in a file. Stored values keep the codes.
"""

from __future__ import annotations

import re

ENUM_CODE = re.compile(r"^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*$")

CODE_FIELD_NAMES = frozenset(
    {"status", "state", "kind", "type", "role", "source", "classification"}
    | {"outcome", "result", "mode", "format", "level", "category"}
)
# Names and formats that are written in capitals on purpose.
KEEP_UPPER = frozenset(
    {"PDF", "CSV", "JSON", "WWCC", "EOI", "QR", "MFA", "TOTP", "API", "ID", "UTC"}
    | {"VIC", "NSW", "QLD", "SA", "WA", "TAS", "NT", "ACT"}
)
CODE_FIELD_ENDINGS = ("_status", "_type", "_kind", "_code", "_mode", "_format")

# Codes whose plain words are not just the code in sentence case.
FIELD_VALUE_LABELS: dict[str, dict[str, str]] = {
    "source": {"QR": "QR code", "IMPORT": "Import", "LEGACY": "Earlier system"},
    "capture_method": {
        "CARD_SCAN": "ID Card/QR Code",
        "MANUAL_ENTRY": "Manual attendance",
        "IMPORT": "CSV import",
        "LEGACY_INITIAL": "Legacy - initial migration",
    },
    "status": {
        "OPTOUT": "Opted out",
        "COMPLETE_NO_DATE": "Complete, no date",
        "NONE": "No expiry date",
    },
    "format": {"PAPER_PDF": "Paper (PDF)", "BADGY_XLSX": "Badgy (Excel)"},
    "template_key": {"PERMANENT": "Permanent card", "TEMPORARY": "Temporary card"},
    "placeholder_sources": {
        "PLACEHOLDER_MALE": "Male placeholder",
        "PLACEHOLDER_FEMALE": "Female placeholder",
        "PLACEHOLDER_NEUTRAL": "Neutral placeholder",
    },
    "transport_mode": {
        "OWN_CAR": "Own car",
        "PUBLIC": "Public transport",
        "CARPOOL": "Carpool",
        "BUS": "Bus",
        "OTHER": "Other",
    },
}


def is_code_field(field: str | None) -> bool:
    name = field or ""
    return name in CODE_FIELD_NAMES or name.endswith(CODE_FIELD_ENDINGS)


def sentence_from_code(code: str) -> str:
    """`ON_HOLD` as `On hold`."""
    return re.sub(r"[._\s]+", " ", code).strip().capitalize()


def plain_code(field: str | None, value: object) -> str:
    """Plain words for a stored code. Text that is not a code stays as stored."""
    if value is None:
        return ""
    text = str(getattr(value, "value", value))
    known = FIELD_VALUE_LABELS.get(field or "", {}).get(text)
    if known is not None:
        return known
    if ENUM_CODE.match(text) and text not in KEEP_UPPER:
        return sentence_from_code(text)
    return text


CLASSIFICATION_LABELS = {
    "TRANSIENT": "Temporary",
    "OPERATIONAL": "Operational",
    "INTERNAL_AUDIT_EVIDENCE": "Internal audit evidence",
}


def classification_text(code: str) -> str:
    return CLASSIFICATION_LABELS.get(code) or plain_code("classification", code)
