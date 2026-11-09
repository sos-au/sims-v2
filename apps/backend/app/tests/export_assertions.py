"""Assertions for checking that public downloads do not expose UUIDs."""

import re
from io import BytesIO
from zipfile import BadZipFile, ZipFile, is_zipfile

UUID_RE = re.compile(
    rb"(?i)(?<![0-9a-f])[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?![0-9a-f])"
)
UUID_TEXT_RE = re.compile(
    r"(?i)(?<![0-9a-f])[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?![0-9a-f])"
)
TEXT_SUFFIXES = (
    ".csv",
    ".html",
    ".json",
    ".txt",
    ".xml",
    ".yaml",
    ".yml",
)


def _assert_bytes_has_no_uuid(payload: bytes) -> None:
    assert UUID_RE.search(payload) is None

    for encoding in ("utf-8", "utf-16", "utf-16-le", "utf-16-be"):
        try:
            text = payload.decode(encoding)
        except UnicodeDecodeError:
            continue
        assert UUID_TEXT_RE.search(text) is None


def _assert_archive_has_no_uuid(payload: bytes) -> None:
    try:
        archive = ZipFile(BytesIO(payload))
    except BadZipFile:
        return
    with archive:
        for member in archive.infolist():
            _assert_bytes_has_no_uuid(member.filename.encode())
            member_payload = archive.read(member)
            _assert_bytes_has_no_uuid(member_payload)
            if is_zipfile(BytesIO(member_payload)):
                _assert_archive_has_no_uuid(member_payload)
            elif member.filename.lower().endswith(TEXT_SUFFIXES):
                _assert_bytes_has_no_uuid(member_payload)


def _assert_payload_has_no_uuid(payload: bytes, content_type: str) -> None:
    _assert_bytes_has_no_uuid(payload)
    if "zip" in content_type.lower() or is_zipfile(BytesIO(payload)):
        _assert_archive_has_no_uuid(payload)


def assert_no_uuid_in_download(response) -> None:
    header_bytes = "\n".join(f"{key}:{value}" for key, value in response.headers.items()).encode()
    _assert_bytes_has_no_uuid(header_bytes)
    _assert_payload_has_no_uuid(response.content, response.headers.get("content-type", ""))


ISO_STAMP_RE = re.compile(r"T\d\d:\d\d|\+00:00|\d\d:\d\d:\d\dZ|\d{4}-\d{2}-\d{2}")


def assert_no_iso_stamp_in_header_rows(rows: list[list[str]]) -> None:
    """Every `# ...` line at the top of a CSV export must use the written date format."""
    header = [row for row in rows if row and row[0].startswith("#")]
    assert header, "export has no header lines"
    for row in header:
        for cell in row:
            assert ISO_STAMP_RE.search(cell) is None, f"ISO stamp in header line: {row}"


_CODE_CELL_RE = re.compile(r"^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+$")


def assert_plain_words(
    rows: list[list[str]], *, classification: str | None = "Temporary", heading_first_cell: str
) -> None:
    """Header lines, column headings and cells hold plain words, no codes or snake_case keys."""
    for row in rows:
        if row and row[0].startswith("# "):
            key = row[0][2:]
            assert "_" not in key, f"machine key in header line: {row}"
            assert key[:1].isupper(), f"header key is not written as words: {row}"
    if classification is not None:
        assert ["# Classification", classification] in rows
    heading = next(row for row in rows if row and row[0] == heading_first_cell)
    assert all("_" not in cell for cell in heading), f"underscore in heading: {heading}"
    for row in rows:
        for cell in row:
            assert _CODE_CELL_RE.match(cell) is None, f"code in cell: {row}"
