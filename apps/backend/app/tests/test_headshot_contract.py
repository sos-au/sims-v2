"""Deterministic v1 headshot normalisation coverage."""

from __future__ import annotations

import io

import pytest
from PIL import Image

from app.services.files import _validate_and_normalize_image

pytestmark = [pytest.mark.unit, pytest.mark.regression]


def _jpeg_bytes(size: tuple[int, int]) -> bytes:
    image = Image.new("RGB", size, (120, 80, 40))
    output = io.BytesIO()
    image.save(output, format="JPEG")
    return output.getvalue()


def test_headshot_output_has_fixed_v1_dimensions_and_format() -> None:
    data, content_type, extension = _validate_and_normalize_image(_jpeg_bytes((1600, 800)))

    output = Image.open(io.BytesIO(data))

    assert output.size == (800, 1000)
    assert output.format == "JPEG"
    assert output.mode == "RGB"
    assert output.getexif() == {}
    assert content_type == "image/jpeg"
    assert extension == "jpg"
