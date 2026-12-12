"""Where the QR codes in a picture lead, read on the server.

A QR code hides its address, and scam posters and fake payment pages use that. Reading it here means it works for every phone,
browser and chat app that can send a picture. The address is checked like any pasted link."""
import base64
import io
import re

from ..trace import Trace, timer

try:
    import zxingcpp
    from PIL import Image, ImageOps
except ImportError:
    zxingcpp = None

MAX_LINKS = 5
WEB = re.compile(r"(?i)^(?:https?://|www\.)\S+$|^[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}(?:/\S*)?$")
DIAL = re.compile(r"(?i)^tel:([+\d*#]{3,30})$")


def addresses(values: list[str]) -> list[str]:
    """The web addresses and dial codes in what the codes say, each once. Anything else (a Wi-Fi password, a contact card, a payment
    reference) is left alone: it may be private and it is not a link to check."""
    out = []
    for v in (v.strip() for v in values):
        dial = DIAL.match(v)
        if dial:
            v = dial.group(1)
        elif not WEB.match(v) or len(v) > 1000:
            continue
        elif not re.match(r"(?i)https?://", v):
            v = "https://" + v
        if v not in out:
            out.append(v)
    return out[:MAX_LINKS]


def _scan(image_b64: str) -> list[str]:
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(base64.b64decode(image_b64)))).convert("L")
    img.thumbnail((2400, 2400))
    return [c.text for c in zxingcpp.read_barcodes(img, formats=zxingcpp.BarcodeFormat.QRCode) if c.text]


def read(images: list[tuple[str, str]], trace: Trace | None = None) -> list[str]:
    if zxingcpp is None or not images:
        return []
    values: list[str] = []
    with timer() as t:
        for image_b64, _ in images:
            try:
                values += _scan(image_b64)
            except Exception:
                continue  # an unreadable picture still goes to the normal check
    found = addresses(values)
    if values and trace:
        trace.log("Intake", "read_qr", input=f"{len(values)} QR code(s)", output=found or "no link in it", target="Investigator", sponsor="none", latency_ms=t.ms)
    return found
