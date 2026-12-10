"""Turning an upload into the JPEG the app stores.

The photo is read with Pillow, turned upright with its EXIF orientation,
flattened onto white, scaled down to 1600 px on the long edge and written as a
quality 80 JPEG with no metadata. Anything Pillow cannot read, and anything
bigger than the pixel limit, is a validation failure.

Decoding a phone photo takes a lot of memory, so a large JPEG is decoded at a
reduced scale, and each process works on at most two photos at a time.
"""

import io
import math
import threading

import pillow_heif
from PIL import Image, ImageOps

pillow_heif.register_heif_opener()

# Above this many pixels the upload is refused. Pillow's own
# Image.MAX_IMAGE_PIXELS stays at its default, as a second check.
MAX_PIXELS = 50_000_000

MAX_EDGE = 1600
# A JPEG is decoded at the smallest scale that keeps at least this many times
# the stored size, so the final resize still has detail to work with.
DRAFT_FACTOR = 2
JPEG_QUALITY = 80
WHITE = (255, 255, 255)


# The number of photos one process decodes and resizes at the same time.
PROCESSING_SLOTS = threading.BoundedSemaphore(2)


class UnreadablePhoto(ValueError):
    """The upload is not an image this app can read."""


def _draft_size(width: int, height: int) -> tuple[int, int]:
    """The size to ask a JPEG decoder for: the stored size times DRAFT_FACTOR.

    The request keeps the photo's proportions. JPEG draft only reduces the
    scale when both edges allow it, so a square request would leave most
    photos at full size.
    """
    ratio = DRAFT_FACTOR * MAX_EDGE / max(width, height)
    return max(1, math.ceil(width * ratio)), max(1, math.ceil(height * ratio))


def _open(data: bytes) -> Image.Image:
    try:
        image = Image.open(io.BytesIO(data))
        width, height = image.size
    except Exception as error:
        raise UnreadablePhoto(f"cannot read this upload as an image: {error}") from error
    if width * height > MAX_PIXELS:
        raise UnreadablePhoto(f"the image has {width * height} pixels, over {MAX_PIXELS}")
    try:
        if image.format == "JPEG":
            image.draft("RGB", _draft_size(width, height))
        image.load()
    except Exception as error:
        raise UnreadablePhoto(f"cannot read this upload as an image: {error}") from error
    return image


def _flatten(image: Image.Image) -> Image.Image:
    """The image as RGB, with any transparency composited onto white."""
    if image.mode == "P":
        image = image.convert("RGBA" if "transparency" in image.info else "RGB")
    if image.mode in ("RGBA", "LA"):
        rgba = image.convert("RGBA")
        flat = Image.new("RGB", rgba.size, WHITE)
        flat.paste(rgba, mask=rgba.getchannel("A"))
        return flat
    return image.convert("RGB")


def process_photo(data: bytes) -> bytes:
    """The stored form of an uploaded photo. Raises UnreadablePhoto on bad input."""
    with PROCESSING_SLOTS:
        image = _open(data)
        upright = ImageOps.exif_transpose(image) or image
        flat = _flatten(upright)
        flat.thumbnail((MAX_EDGE, MAX_EDGE), Image.Resampling.LANCZOS)
    # Nothing from the original file is carried over: no EXIF, no ICC profile.
    flat.info = {}
    out = io.BytesIO()
    flat.save(out, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    return out.getvalue()
