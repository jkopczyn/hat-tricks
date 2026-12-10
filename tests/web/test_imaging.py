"""What happens to an uploaded photo before it is stored."""

import io
import threading
import time

import pytest
from PIL import Image, JpegImagePlugin

from hat_tricks.web import imaging
from hat_tricks.web.imaging import UnreadablePhoto, process_photo

PILLOW_DEFAULT_MAX_PIXELS = int(1024 * 1024 * 1024 // 4 // 3)


def open_result(data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(data))


def test_rejects_an_image_over_the_pixel_limit(monkeypatch, jpeg_bytes):
    monkeypatch.setattr(imaging, "MAX_PIXELS", 1_000_000)
    with pytest.raises(UnreadablePhoto):
        process_photo(jpeg_bytes(size=(1001, 1000)))


def test_accepts_an_image_at_the_pixel_limit(monkeypatch, jpeg_bytes):
    monkeypatch.setattr(imaging, "MAX_PIXELS", 1_000_000)
    assert open_result(process_photo(jpeg_bytes(size=(1000, 1000)))).size == (1000, 1000)


def test_leaves_pillows_own_limit_at_its_default():
    assert imaging.MAX_PIXELS == 50_000_000
    assert Image.MAX_IMAGE_PIXELS == PILLOW_DEFAULT_MAX_PIXELS


def test_rejects_a_decompression_bomb(monkeypatch, jpeg_bytes):
    # Pillow's own limit is the backstop: over twice it, Image.open raises.
    monkeypatch.setattr(imaging, "MAX_PIXELS", 10**12)
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1_000_000)
    with pytest.raises(UnreadablePhoto):
        process_photo(jpeg_bytes(size=(3000, 2000)))


def test_decodes_a_large_jpeg_at_reduced_scale(monkeypatch):
    decoded_sizes: list[tuple[int, int]] = []
    original_draft = JpegImagePlugin.JpegImageFile.draft

    def recording_draft(self, mode, size):
        result = original_draft(self, mode, size)
        decoded_sizes.append(self.size)
        return result

    monkeypatch.setattr(JpegImagePlugin.JpegImageFile, "draft", recording_draft)
    source = io.BytesIO()
    Image.new("RGB", (6400, 4800), (200, 40, 40)).save(source, format="JPEG")

    out = open_result(process_photo(source.getvalue()))

    assert out.size == (1600, 1200)
    # Half scale in each direction, still at least twice the stored size.
    assert decoded_sizes == [(3200, 2400)]


def test_processes_at_most_two_photos_at_once(monkeypatch, jpeg_bytes):
    lock = threading.Lock()
    running = 0
    most_running = 0
    original_flatten = imaging._flatten

    def slow_flatten(image):
        nonlocal running, most_running
        with lock:
            running += 1
            most_running = max(most_running, running)
        time.sleep(0.05)
        with lock:
            running -= 1
        return original_flatten(image)

    monkeypatch.setattr(imaging, "_flatten", slow_flatten)
    source = jpeg_bytes(size=(400, 300))
    threads = [threading.Thread(target=process_photo, args=(source,)) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert most_running == 2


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
