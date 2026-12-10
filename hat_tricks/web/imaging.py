"""Turning an upload into the JPEG the app stores.

The photo is read with Pillow, turned upright with its EXIF orientation,
flattened onto white, scaled down to 1600 px on the long edge and written as a
quality 80 JPEG with no metadata. Anything Pillow cannot read, and anything
bigger than the pixel limit, is a validation failure.
"""

import io
import warnings

import pillow_heif
from PIL import Image, ImageOps

pillow_heif.register_heif_opener()

# Some phones upload HEIC; above this many pixels the file is refused.
Image.MAX_IMAGE_PIXELS = 40_000_000

MAX_EDGE = 1600
JPEG_QUALITY = 80
WHITE = (255, 255, 255)


class UnreadablePhoto(ValueError):
    """The upload is not an image this app can read."""


def _open(data: bytes) -> Image.Image:
    try:
        with warnings.catch_warnings():
            # Over MAX_IMAGE_PIXELS Pillow warns; over twice it, it raises.
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            image = Image.open(io.BytesIO(data))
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
    image = _open(data)
    upright = ImageOps.exif_transpose(image) or image
    flat = _flatten(upright)
    flat.thumbnail((MAX_EDGE, MAX_EDGE), Image.Resampling.LANCZOS)
    # Nothing from the original file is carried over: no EXIF, no ICC profile.
    flat.info = {}
    out = io.BytesIO()
    flat.save(out, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    return out.getvalue()
