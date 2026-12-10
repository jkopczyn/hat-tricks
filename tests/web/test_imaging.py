"""What happens to an uploaded photo before it is stored."""

import io

import pytest
from PIL import Image

from hat_tricks.web.imaging import UnreadablePhoto, process_photo


def open_result(data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(data))


def test_rejects_an_image_in_the_bomb_warning_range(monkeypatch, jpeg_bytes):
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1_000_000)
    # 1.2M pixels: over the limit, under twice it, so Pillow warns rather than raising.
    with pytest.raises(UnreadablePhoto):
        process_photo(jpeg_bytes(size=(1200, 1000)))


def test_rejects_a_decompression_bomb(monkeypatch, jpeg_bytes):
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1_000_000)
    with pytest.raises(UnreadablePhoto):
        process_photo(jpeg_bytes(size=(3000, 2000)))


def test_applies_exif_orientation(jpeg_bytes):
    out = open_result(process_photo(jpeg_bytes(size=(3000, 2000), orientation=6)))
    assert out.size == (1067, 1600)


def test_resizes_the_long_edge_to_1600(jpeg_bytes):
    out = open_result(process_photo(jpeg_bytes(size=(3000, 2000))))
    assert out.size == (1600, 1067)


def test_leaves_small_photos_at_their_size(jpeg_bytes):
    out = open_result(process_photo(jpeg_bytes(size=(800, 600))))
    assert out.size == (800, 600)


def test_strips_exif_and_gps(jpeg_bytes):
    source = jpeg_bytes(size=(1200, 800), orientation=6, gps=True)
    assert open_result(source).getexif()
    out = open_result(process_photo(source))
    assert len(out.getexif()) == 0
    assert not out.getexif().get_ifd(0x8825)
    assert "exif" not in out.info


def test_converts_png_with_alpha_to_rgb_jpeg(jpeg_bytes):
    out = open_result(process_photo(jpeg_bytes(size=(600, 400), mode="RGBA", fmt="PNG")))
    assert out.format == "JPEG"
    assert out.mode == "RGB"


def test_writes_quality_80_jpeg(jpeg_bytes):
    source = jpeg_bytes(size=(1200, 800), quality=95)
    out = process_photo(source)
    assert open_result(out).format == "JPEG"
    assert len(out) < len(source)


def test_rejects_bytes_that_are_not_an_image():
    with pytest.raises(UnreadablePhoto):
        process_photo(b"this is not a photo")
