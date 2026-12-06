"""Point the Telegram bot at the live API and set its profile and menu. Run after a deploy that changes the bot:

    python api/scripts/telegram_webhook.py https://checkam.me          sets the webhook, name, descriptions, menu and picture
    python api/scripts/telegram_webhook.py --info                      shows what Telegram has registered and the last error

Reads TELEGRAM_BOT_TOKEN and TELEGRAM_WEBHOOK_SECRET from the environment or .env."""
import json
import os
import sys

import httpx

sys.path.insert(0, "api")
from checkam import telegram  # noqa: E402


def call(method: str, **body) -> dict:
    return httpx.post(f"{telegram.API}/{method}", timeout=30, json=body).json()


def say(method: str, r: dict) -> None:
    print(f"{method}: {'ok' if r.get('ok') else r.get('description')}")


if len(sys.argv) > 1 and sys.argv[1] == "--info":
    info = call("getWebhookInfo").get("result", {})
    print(json.dumps({k: info.get(k) for k in ("url", "allowed_updates", "pending_update_count", "last_error_date", "last_error_message", "max_connections")}, indent=2))
    print(json.dumps(call("getMe").get("result", {}), indent=2))
    sys.exit(0)

base = sys.argv[1].rstrip("/")
say("setWebhook", call("setWebhook", url=f"{base}/telegram/{telegram.SECRET}", secret_token=telegram.SECRET,
                       allowed_updates=["message", "callback_query"], drop_pending_updates=True, max_connections=20))

# the name, descriptions and command menu come from the bot's own code, in one place: telegram_profile.py
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import telegram_profile  # noqa: E402

if telegram_profile.main([]):
    print("The profile was not fully set: see above.")

# the profile picture: newer Bot API versions accept it here; otherwise BotFather does it in two taps
picture = os.path.join("web", "public", "icon-512.png")
try:
    with open(picture, "rb") as fh:
        r = httpx.post(f"{telegram.API}/setMyProfilePhoto", timeout=60,
                       data={"photo": json.dumps({"type": "static", "photo": "attach://pic"})}, files={"pic": ("icon-512.png", fh, "image/png")}).json()
    say("setMyProfilePhoto", r)
    if not r.get("ok"):
        print("Picture not set from here. In Telegram open @BotFather, send /setuserpic, choose the bot, then send web/public/icon-512.png as a photo.")
except OSError:
    print("Picture file not found: run this from the 05_build folder.")
