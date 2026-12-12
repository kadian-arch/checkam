"""One place that decides whether some bytes are a picture we can read, whatever phone made them.

iPhones save HEIC and newer Android phones AVIF or HEIC, which the reading models refuse, so those become JPEG here. The kind comes
from the bytes themselves, never from the file's name or what the app claims."""
import base64
import io

MAX_BYTES = 6_000_000
MAX_PIXELS = 60_000_000
READY = {b"\x89PNG": "image/png", b"\xff\xd8\xff": "image/jpeg", b"GIF8": "image/gif", b"RIFF": "image/webp"}


def _ready(raw: bytes) -> str | None:
    mime = next((m for sig, m in READY.items() if raw.startswith(sig)), None)
    return None if mime == "image/webp" and raw[8:12] != b"WEBP" else mime


def _to_jpeg(raw: bytes) -> bytes | None:
    from PIL import Image, ImageOps
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
    except ImportError:
        pass  # AVIF, BMP and TIFF still open without it
    try:
        img = Image.open(io.BytesIO(raw))
        if img.width * img.height > MAX_PIXELS:
            return None
        img = ImageOps.exif_transpose(img).convert("RGB")
        img.thumbnail((3000, 3000))
        out = io.BytesIO()
        img.save(out, "JPEG", quality=90)
        return out.getvalue()
    except Exception:  # not a picture, or a damaged one
        return None


def load(raw: bytes) -> tuple[str, str] | None:
    """(base64, mime type) of a picture the checks can read, or None when these bytes are not one."""
    mime = _ready(raw)
    if not mime:
        raw, mime = _to_jpeg(raw) or b"", "image/jpeg"
    return (base64.b64encode(raw).decode(), mime) if raw else None
