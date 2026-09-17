"""Bounded legacy headshot backfill coverage."""

from __future__ import annotations

import io

import pytest
from PIL import Image

from app.models.centre import Centre
from app.models.file import File
from app.models.sangat import GenderEnum, Sangat
from app.models.sevadar import Sevadar
from app.services.headshot_backfill import backfill_headshots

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


def _legacy_photo() -> bytes:
    image = Image.new("RGB", (600, 800), (40, 80, 140))
    output = io.BytesIO()
    image.save(output, format="JPEG", quality=85)
    return output.getvalue()


def test_backfill_dry_run_then_apply_is_idempotent(session, monkeypatch) -> None:
    storage = MemoryStorage()
    monkeypatch.setattr("app.services.headshot_backfill.get_storage", lambda: storage)
    monkeypatch.setattr("app.services.files.get_storage", lambda: storage)
    monkeypatch.setattr("app.services.headshots.get_storage", lambda: storage)

    centre = Centre(name="Backfill Centre", code="BFC", state="VIC")
    session.add(centre)
    session.commit()
    sangat = Sangat(
        centre_id=centre.id, first_name="Legacy", last_name="Photo", gender=GenderEnum.FEMALE
    )
    session.add(sangat)
    session.commit()
    sevadar = Sevadar(sangat_id=sangat.id)
    session.add(sevadar)
    session.commit()
    session.refresh(sevadar)
    raw = _legacy_photo()
    legacy = File(
        entity_type="sevadar",
        entity_id=sevadar.id,
        document_type="profile_photo",
        storage_key="sangat/legacy.jpg",
        content_type="image/jpeg",
        size_bytes=len(raw),
        variant="master",
    )
    session.add(legacy)
    session.commit()
    sevadar.photo_file_id = legacy.id
    session.add(sevadar)
    session.commit()
    storage.save(legacy.storage_key, raw, legacy.content_type)

    dry_run = backfill_headshots(session, limit=1, dry_run=True)
    assert dry_run.scanned == 1
    assert dry_run.next_cursor == legacy.id
    assert dry_run.would_normalise == 1
    assert dry_run.would_generate_derivatives == 3
    assert dry_run.normalised == 0
    assert session.get(Sevadar, sevadar.id).photo_file_id == legacy.id
    assert set(storage.blobs) == {legacy.storage_key}

    applied = backfill_headshots(session, limit=1, dry_run=False)
    session.refresh(sangat)
    assert applied.normalised == 1
    assert applied.generated_derivatives == 3
    assert applied.errors == []
    assert sevadar.photo_file_id != legacy.id
    session.refresh(legacy)
    assert legacy.deleted_at is not None
    assert len(storage.blobs) == 5

    replay = backfill_headshots(session, limit=1, dry_run=False)
    assert replay.scanned == 1
    assert replay.generated_derivatives == 0
    assert replay.errors == []
