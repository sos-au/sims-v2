"""Deterministic headshot derivative coverage."""

from __future__ import annotations

import io

import pytest
from PIL import Image
from sqlmodel import select

from app.models.file import File
from app.services.files import soft_delete_file
from app.services.headshots import ensure_headshot_derivatives

pytestmark = [pytest.mark.unit, pytest.mark.regression]


class MemoryStorage:
    def __init__(self) -> None:
        self.blobs: dict[str, bytes] = {}

    def save(self, key: str, data: bytes, _content_type: str) -> None:
        self.blobs[key] = data

    def open(self, key: str) -> io.BytesIO:
        return io.BytesIO(self.blobs[key])

    def open_bounded(self, key: str, max_bytes: int) -> io.BytesIO:
        return io.BytesIO(self.blobs[key][: max_bytes + 1])

    def delete(self, key: str) -> None:
        self.blobs.pop(key, None)

    def exists(self, key: str) -> bool:
        return key in self.blobs


class FailingStorage(MemoryStorage):
    def save(self, key: str, data: bytes, content_type: str) -> None:
        raise OSError("injected storage failure")


def _master_bytes() -> bytes:
    image = Image.new("RGB", (800, 1000), (30, 60, 120))
    output = io.BytesIO()
    image.save(output, format="JPEG", quality=85, optimize=True)
    return output.getvalue()


def test_derivatives_have_contract_sizes_and_stable_replay(session, monkeypatch) -> None:
    storage = MemoryStorage()
    monkeypatch.setattr("app.services.headshots.get_storage", lambda: storage)
    master_data = _master_bytes()
    master = File(
        entity_type="sevadar",
        entity_id="sevadar-1",
        document_type="profile_photo",
        storage_key="sevadar-1/profile_photo/master.jpg",
        content_type="image/jpeg",
        size_bytes=len(master_data),
        variant="master",
        image_width=800,
        image_height=1000,
    )
    session.add(master)
    session.commit()
    storage.save(master.storage_key, master_data, master.content_type)

    rows = ensure_headshot_derivatives(session, master)
    assert {row.variant for row in rows} == {"card_print", "profile", "thumbnail"}
    first_ids = {row.variant: row.id for row in rows}

    for row in rows:
        with Image.open(io.BytesIO(storage.blobs[row.storage_key])) as image:
            assert image.size == (row.image_width, row.image_height)
            assert image.format == "JPEG"
        assert row.source_file_id == master.id

    first_bytes = {row.variant: storage.blobs[row.storage_key] for row in rows}
    first_checksums = {row.variant: row.checksum for row in rows}
    card = next(row for row in rows if row.variant == "card_print")
    assert storage.blobs[card.storage_key] == master_data

    replayed = ensure_headshot_derivatives(session, master)
    assert {row.variant: row.id for row in replayed} == first_ids

    second_master = File(
        entity_type="sevadar",
        entity_id="sevadar-2",
        document_type="profile_photo",
        storage_key="sevadar-2/profile_photo/master.jpg",
        content_type="image/jpeg",
        size_bytes=len(master_data),
        variant="master",
        image_width=800,
        image_height=1000,
    )
    session.add(second_master)
    session.commit()
    storage.save(second_master.storage_key, master_data, second_master.content_type)
    independent = ensure_headshot_derivatives(session, second_master)
    assert {row.variant: row.checksum for row in independent} == first_checksums
    assert {row.variant: storage.blobs[row.storage_key] for row in independent} == first_bytes

    profile = next(row for row in rows if row.variant == "profile")
    thumbnail = next(row for row in rows if row.variant == "thumbnail")
    storage.blobs[profile.storage_key] = b"corrupt"
    storage.delete(thumbnail.storage_key)
    repaired = ensure_headshot_derivatives(session, master)
    assert storage.blobs[profile.storage_key] == first_bytes["profile"]
    repaired_thumbnail = next(row for row in repaired if row.variant == "thumbnail")
    assert storage.blobs[repaired_thumbnail.storage_key] == first_bytes["thumbnail"]

    soft_delete_file(session, master.id, "tester")
    session.refresh(master)
    assert master.deleted_at is not None
    assert all(row.deleted_at is not None for row in replayed)


def test_derivative_storage_failure_leaves_no_rows_or_blobs(session, monkeypatch) -> None:
    storage = FailingStorage()
    monkeypatch.setattr("app.services.headshots.get_storage", lambda: storage)
    master_data = _master_bytes()
    master = File(
        entity_type="sevadar",
        entity_id="sevadar-failure",
        document_type="profile_photo",
        storage_key="sevadar-failure/profile_photo/master.jpg",
        content_type="image/jpeg",
        size_bytes=len(master_data),
        variant="master",
        image_width=800,
        image_height=1000,
    )
    session.add(master)
    session.commit()
    storage.blobs[master.storage_key] = master_data

    with pytest.raises(OSError, match="injected storage failure"):
        ensure_headshot_derivatives(session, master)

    assert session.exec(select(File).where(File.source_file_id == master.id)).all() == []
    assert storage.blobs == {master.storage_key: master_data}
