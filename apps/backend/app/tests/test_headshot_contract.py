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
    return _image_bytes(size, "JPEG", orientation)


def _image_bytes(size: tuple[int, int], image_format: str, orientation: int | None = None) -> bytes:
    image = Image.new("RGB", size, (120, 80, 40))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, size[0] // 2, size[1]), fill=(220, 40, 40))
    draw.rectangle((size[0] // 2, 0, size[0], size[1]), fill=(40, 80, 220))
    output = io.BytesIO()
    save_options: dict = {"format": image_format}
    if orientation is not None:
        exif = image.getexif()
        exif[274] = orientation
        save_options["exif"] = exif.tobytes()
    image.save(output, **save_options)
    return output.getvalue()


def _move_exif_after_image_data(png: bytes) -> bytes:
    """Pillow writes eXIf before IDAT; after IDAT, only a full decode finds it."""
    chunks: list[bytes] = []
    offset = 8
    while offset < len(png):
        end = offset + 12 + int.from_bytes(png[offset : offset + 4], "big")
        chunks.append(png[offset:end])
        offset = end
    exif = [chunk for chunk in chunks if chunk[4:8] == b"eXIf"]
    rest = [chunk for chunk in chunks if chunk[4:8] != b"eXIf"]
    assert len(exif) == 1 and rest[-1][4:8] == b"IEND"
    return png[:8] + b"".join(rest[:-1] + exif + rest[-1:])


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


@pytest.mark.parametrize("image_format", ["JPEG", "PNG", "WEBP"])
def test_headshot_accepts_every_allowed_format(image_format: str) -> None:
    data, content_type, _ = _validate_and_normalize_image(_image_bytes((800, 1000), image_format))

    assert Image.open(io.BytesIO(data)).size == (800, 1000)
    assert content_type == "image/jpeg"


def test_headshot_reads_png_orientation_after_image_data() -> None:
    rotated = _move_exif_after_image_data(_image_bytes((500, 400), "PNG", orientation=6))

    data, _, _ = _validate_and_normalize_image(rotated)

    assert Image.open(io.BytesIO(data)).size == (800, 1000)


def test_headshot_decodes_a_png_once(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = _image_bytes((800, 1000), "PNG")
    decoders: list[str] = []
    real_getdecoder = Image._getdecoder

    def counting_getdecoder(mode, decoder_name, *args, **kwargs):
        decoders.append(decoder_name)
        return real_getdecoder(mode, decoder_name, *args, **kwargs)

    monkeypatch.setattr(Image, "_getdecoder", counting_getdecoder)

    _validate_and_normalize_image(raw)

    assert len(decoders) == 1


def test_headshot_refuses_animation_before_size() -> None:
    frames = [Image.new("RGB", (100, 100), colour) for colour in ("red", "blue")]
    output = io.BytesIO()
    frames[0].save(output, format="PNG", save_all=True, append_images=frames[1:])

    with pytest.raises(HTTPException, match="Animated images are not supported"):
        _validate_and_normalize_image(output.getvalue())


def test_headshot_reports_a_decode_failure_as_invalid() -> None:
    truncated = _jpeg_bytes((800, 1000))[:-3000]

    with pytest.raises(HTTPException, match="Not a valid image file"):
        _validate_and_normalize_image(truncated)


def test_headshot_rejects_malformed_exif(monkeypatch: pytest.MonkeyPatch) -> None:
    def raise_malformed_exif(_image: Image.Image):
        raise ValueError("malformed EXIF")

    monkeypatch.setattr(Image.Image, "getexif", raise_malformed_exif)

    with pytest.raises(HTTPException, match="Not a valid image file"):
        _validate_and_normalize_image(_jpeg_bytes((800, 1000)))
