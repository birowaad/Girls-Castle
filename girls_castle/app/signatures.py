"""Turning a photo or scan of a handwritten signature into a clean transparent PNG for certificates."""
import io

from PIL import Image, ImageChops, ImageOps, UnidentifiedImageError

MAX_BYTES = 4 * 1024 * 1024
FORMATS = ("JPEG", "PNG", "WEBP", "MPO", "HEIF")


def process_signature(file_storage):
    """Return PNG bytes. Raises ValueError with a translation key."""
    raw = file_storage.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("sig.too_big")
    try:
        img = Image.open(io.BytesIO(raw))
        if img.format not in FORMATS:
            raise ValueError("sig.bad_type")
        img = ImageOps.exif_transpose(img).convert("RGBA")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ValueError("sig.bad_type")
    if img.width * img.height > 40_000_000:
        raise ValueError("sig.too_big")
    # paper → transparent: light pixels fade out, ink stays; keeps the soft edges of the pen
    lum = img.convert("L")
    ink = lum.point(lambda v: 0 if v >= 225 else 255 if v <= 110 else int((225 - v) * 255 / 115))
    alpha = ImageChops.multiply(ink, img.getchannel("A"))
    img.putalpha(alpha)
    box = alpha.point(lambda v: 255 if v > 24 else 0).getbbox()
    if not box:
        raise ValueError("sig.empty")
    pad = 12
    box = (max(box[0] - pad, 0), max(box[1] - pad, 0), min(box[2] + pad, img.width), min(box[3] + pad, img.height))
    img = img.crop(box)
    if img.width < 40 or img.height < 15:
        raise ValueError("sig.empty")
    img.thumbnail((900, 320), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    return out.getvalue()
