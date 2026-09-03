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
