"""Profile pictures: built-in feminine avatars or an uploaded photo (cropped, resized, metadata removed)."""
import io

from PIL import Image, ImageOps, UnidentifiedImageError

# Built-in avatars: a veiled figure on a coloured circle — (background, scarf, face)
PRESETS = {
    1: ("#fbe4e1", "#800008", "#f6d9c6"), 2: ("#f6e8d3", "#b06a43", "#f1d1b5"),
    3: ("#e8f1ea", "#2e6b4a", "#e9c7a8"), 4: ("#ece6f5", "#5b3b8c", "#d9b393"),
    5: ("#fff1d6", "#c89858", "#8d5a3b"), 6: ("#e3eef7", "#2f5d86", "#c58f6b"),
    7: ("#fde3ea", "#c2416b", "#f3d0b8"), 8: ("#efe7df", "#3a1418", "#a8714f"),
}
MAX_BYTES = 5 * 1024 * 1024
SIZE = 256


def process_photo(file_storage):
    """Return WEBP bytes of a centred 256x256 crop. Raises ValueError with a translation key."""
    raw = file_storage.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("avatar.too_big")
    try:
        img = Image.open(io.BytesIO(raw))
        if img.format not in ("JPEG", "PNG", "WEBP", "MPO", "HEIF", "GIF"):
            raise ValueError("avatar.bad_type")
        img = ImageOps.exif_transpose(img)  # respect phone orientation, then drop all metadata
        img = img.convert("RGB")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ValueError("avatar.bad_type")
    img = ImageOps.fit(img, (SIZE, SIZE), Image.LANCZOS, centering=(0.5, 0.4))
    out = io.BytesIO()
    img.save(out, "WEBP", quality=80, method=4)
    return out.getvalue()
