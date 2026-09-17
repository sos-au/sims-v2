"""Deterministic v1 headshot normalisation coverage."""

from __future__ import annotations

import io

import pytest
from fastapi import HTTPException
from PIL import Image, ImageDraw

from app.services.files import _validate_and_normalize_image, photo_url
from app.services.headshots import (
    HEADSHOT_MAX_PIXELS,
    headshot_variant_bytes,
    normalise_headshot_bytes,
)


def test_normalise_headshot_bytes_applies_canonical_master_contract() -> None:
    data = normalise_headshot_bytes(_jpeg_bytes((1600, 800), orientation=6))

    with Image.open(io.BytesIO(data)) as image:
        assert image.format == "JPEG"
        assert image.size == (800, 1000)
        assert image.mode == "RGB"


def test_headshot_variant_bytes_renders_existing_variant_sizes() -> None:
    master = normalise_headshot_bytes(_jpeg_bytes((800, 1000)))

    assert headshot_variant_bytes(master, "card_print") == master
    with Image.open(io.BytesIO(headshot_variant_bytes(master, "profile"))) as profile:
        assert profile.size == (400, 500)
    with Image.open(io.BytesIO(headshot_variant_bytes(master, "thumbnail"))) as thumbnail:
        assert thumbnail.size == (160, 200)


def test_normalise_headshot_bytes_rejects_animated_images() -> None:
    first = Image.new("RGB", (800, 1000), "red")
    second = Image.new("RGB", (800, 1000), "blue")
    output = io.BytesIO()
    first.save(output, format="GIF", save_all=True, append_images=[second], duration=100)

    with pytest.raises(ValueError, match="animated"):
        normalise_headshot_bytes(output.getvalue())


def test_normalise_headshot_bytes_rejects_declared_oversized_images(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class OversizedImage:
        format = "JPEG"
        size = (HEADSHOT_MAX_PIXELS + 1, 1)
        n_frames = 1

        def __enter__(self):
            return self

        def __exit__(self, *_args: object) -> None:
            return None

    monkeypatch.setattr("app.services.headshots.Image.open", lambda _stream: OversizedImage())

    with pytest.raises(ValueError, match="large"):
        normalise_headshot_bytes(b"not decoded")


pytestmark = [pytest.mark.unit, pytest.mark.regression]


def test_photo_url_requests_named_variant() -> None:
    assert photo_url("file-1") == "/api/v1/files/file-1"
    assert photo_url("file-1", "profile") == "/api/v1/files/file-1?variant=profile"


def _jpeg_bytes(size: tuple[int, int], orientation: int | None = None) -> bytes:
    image = Image.new("RGB", size, (120, 80, 40))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, size[0] // 2, size[1]), fill=(220, 40, 40))
    draw.rectangle((size[0] // 2, 0, size[0], size[1]), fill=(40, 80, 220))
    output = io.BytesIO()
    save_options: dict = {"format": "JPEG"}
    if orientation is not None:
        exif = image.getexif()
        exif[274] = orientation
        save_options["exif"] = exif.tobytes()
    image.save(output, **save_options)
    return output.getvalue()


def test_headshot_output_has_fixed_v1_dimensions_and_format() -> None:
    plain_data, _, _ = _validate_and_normalize_image(_jpeg_bytes((1600, 800)))
    data, content_type, extension = _validate_and_normalize_image(
        _jpeg_bytes((1600, 800), orientation=6)
    )

    output = Image.open(io.BytesIO(data))

    assert output.size == (800, 1000)
    assert output.format == "JPEG"
    assert output.mode == "RGB"
    assert output.getexif() == {}
    assert data != plain_data
    top_right = output.getpixel((790, 10))
    bottom_right = output.getpixel((790, 990))
    assert isinstance(top_right, tuple) and len(top_right) >= 3
    assert isinstance(bottom_right, tuple) and len(bottom_right) >= 3
    assert top_right[0] > top_right[2]
    assert bottom_right[2] > bottom_right[0]
    assert content_type == "image/jpeg"
    assert extension == "jpg"


def test_headshot_crop_position_is_applied_before_single_encode() -> None:
    data, _, _ = _validate_and_normalize_image(
        _jpeg_bytes((1600, 800)), x=0.6, y=0, width=0.4, height=1
    )

    output = Image.open(io.BytesIO(data))
    left = output.getpixel((10, 500))
    right = output.getpixel((790, 500))
    assert isinstance(left, tuple) and isinstance(right, tuple)
    assert left[2] > left[0]
    assert right[2] > right[0]


def test_headshot_rejects_invalid_crop_geometry() -> None:
    raw = _jpeg_bytes((1600, 1200))

    with pytest.raises(HTTPException, match="4:5 ratio"):
        _validate_and_normalize_image(raw, x=0, y=0, width=0.5, height=1)
    with pytest.raises(HTTPException, match="too small"):
        _validate_and_normalize_image(raw, x=0, y=0, width=0.001, height=0.00125)


def test_headshot_rejects_small_source() -> None:
    with pytest.raises(HTTPException, match="minimum dimensions are 400x500"):
        _validate_and_normalize_image(_jpeg_bytes((399, 500)))

    rotated_data, _, _ = _validate_and_normalize_image(_jpeg_bytes((500, 400), orientation=6))
    assert Image.open(io.BytesIO(rotated_data)).size == (800, 1000)


def test_headshot_rejects_malformed_exif(monkeypatch: pytest.MonkeyPatch) -> None:
    def raise_malformed_exif(_image: Image.Image):
        raise ValueError("malformed EXIF")

    monkeypatch.setattr(Image.Image, "getexif", raise_malformed_exif)

    with pytest.raises(HTTPException, match="Not a valid image file"):
        _validate_and_normalize_image(_jpeg_bytes((800, 1000)))
