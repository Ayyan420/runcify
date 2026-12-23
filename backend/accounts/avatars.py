"""Profile pictures: any photo in, a small square WebP out. Re-encoding drops the original file, its metadata (a phone writes the place into
it) and anything hidden in it."""

import base64
import io

from PIL import Image, ImageOps, UnidentifiedImageError

SIZE = 128
MAX_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 50_000_000


class BadPicture(ValueError):
    pass


def make(data: bytes) -> bytes:
    if len(data) > MAX_BYTES:
        raise BadPicture("The picture is larger than 8 MB.")
    try:
        picture = Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP", "GIF"])
        if picture.width * picture.height > MAX_PIXELS:
            raise BadPicture("The picture has too many pixels.")
        picture = ImageOps.fit(ImageOps.exif_transpose(picture).convert("RGBA"), (SIZE, SIZE))
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise BadPicture("That is not a JPEG, PNG, WebP or GIF picture.") from exc
    out = io.BytesIO()
    picture.save(out, "WEBP", quality=82)
    return out.getvalue()


def data_url(user) -> str:
    return "data:image/webp;base64," + base64.b64encode(bytes(user.avatar)).decode() if user.avatar else ""
