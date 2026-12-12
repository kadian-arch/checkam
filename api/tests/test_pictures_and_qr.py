"""Pictures from any phone, and QR codes read on the server so that no phone or browser is left out."""
import base64
import io

import pytest
from PIL import Image

from checkam import agents, telegram, whatsapp
from checkam.adapters import pictures, qr

zxingcpp = pytest.importorskip("zxingcpp")


def code(text: str) -> Image.Image:
    grid = zxingcpp.create_barcode(text, zxingcpp.BarcodeFormat.QRCode).to_image(scale=6)
    page = Image.new("RGB", (700, 900), "white")
    page.paste(Image.fromarray(__import__("numpy").array(grid)).convert("RGB"), (120, 300))
    return page


def b64(img: Image.Image, kind="PNG") -> tuple[str, str]:
    buf = io.BytesIO()
    img.save(buf, kind)
    return base64.b64encode(buf.getvalue()).decode(), "image/" + kind.lower()


def test_only_addresses_and_dial_codes_are_taken():
    assert qr.addresses(["https://a.cm/x", " https://a.cm/x ", "WIFI:S:home;P:secret;;", "javascript:alert(1)", "www.b.cm", "mtn-gift.xyz/win", "tel:*126#", "BEGIN:VCARD"]) == \
        ["https://a.cm/x", "https://www.b.cm", "https://mtn-gift.xyz/win", "*126#"]


def test_a_qr_code_in_a_photo_is_read_even_turned():
    assert qr.read([b64(code("https://mtn-cadeau.xyz/gagner"))]) == ["https://mtn-cadeau.xyz/gagner"]
    assert qr.read([b64(code("https://mtn-cadeau.xyz/gagner").rotate(90, expand=True), "JPEG")]) == ["https://mtn-cadeau.xyz/gagner"]
    assert qr.read([("bm90IGFuIGltYWdl", "image/png")]) == []


def test_the_link_behind_the_code_is_checked_and_shown(monkeypatch):
    monkeypatch.setattr(agents, "read_screenshots", lambda images, trace: "")
    card = agents.run_check("", images=[b64(code("https://mtn-cadeau.xyz/gagner"))], persist=False, echo=False)
    assert card["verdict"] in ("scam", "suspicious", "cant_tell") and "mtn-cadeau.xyz" in card["qr_note"]
    assert "mtn-cadeau.xyz" in telegram.render(card, "en") and "mtn-cadeau.xyz" in whatsapp.render(card, "en")


def test_iphone_and_modern_android_photos_become_jpeg():
    heif = pytest.importorskip("pillow_heif")
    buf = io.BytesIO()
    heif.from_pillow(Image.new("RGB", (64, 48), "red")).save(buf)
    got = pictures.load(buf.getvalue())
    assert got and got[1] == "image/jpeg" and base64.b64decode(got[0]).startswith(b"\xff\xd8\xff")
    assert pictures.load(b"%PDF-1.4 not a picture") is None and pictures.load(b"RIFF0000WAVE") is None
