"""The picture above the WhatsApp welcome, one for each language: python docs/tools/render_whatsapp_cards.py
Draws on the site's own share picture, so the logo and colours never differ. Needs Pillow and the Georgia and Segoe UI fonts (Windows)."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

PUBLIC = Path(__file__).resolve().parents[2] / "web" / "public"
FONTS = Path("C:/Windows/Fonts")
WORDS = {"en": ("Before you send, CheckAm.", "Is it real or a scam? Ask before you pay."),
         "fr": ("Avant de payer, CheckAm.", "Vrai message ou arnaque ? Demandez avant de payer.")}


def main() -> None:
    base = Image.open(PUBLIC / "og.png").convert("RGB")
    for lang, (line, small) in WORDS.items():
        card = base.copy()
        strip = base.crop((0, 280, 40, 630)).resize((1200, 350))  # the plain background at the left edge, stretched over the words
        card.paste(strip, (0, 280))
        d = ImageDraw.Draw(card)
        d.text((80, 320), line, font=ImageFont.truetype(str(FONTS / "georgiai.ttf"), 68), fill="#ffffff")
        d.text((80, 440), small, font=ImageFont.truetype(str(FONTS / "segoeui.ttf"), 40), fill="#f4a338")
        card.save(PUBLIC / f"whatsapp-{lang}.png", optimize=True)


if __name__ == "__main__":
    main()
