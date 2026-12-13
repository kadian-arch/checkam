"""The QR code that opens the CheckAm WhatsApp chat, one for each language: python docs/tools/render_whatsapp_qr.py
The first word is already written, so the bot answers in the language of the page the person came from. Needs: pip install qrcode"""
from pathlib import Path

import qrcode
import qrcode.image.svg

PUBLIC = Path(__file__).resolve().parents[2] / "web" / "public"
CHAT = "https://wa.me/237640951202?text="

for lang, hello in (("en", "Hello"), ("fr", "Bonjour")):
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=3)
    qr.add_data(CHAT + hello)
    qr.make_image(image_factory=qrcode.image.svg.SvgPathFillImage).save(PUBLIC / f"whatsapp-qr-{lang}.svg")
