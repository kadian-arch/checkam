"""Test mode: the team's own checks run like anybody's, and are left out of every figure, campaign and reputation.

  website    open https://checkam.me/?test=on once on that phone or computer; ?test=off ends it
  Telegram   send /test on or /test off
  WhatsApp   send "test on" or "test off"

In a chat it lasts 24 hours, so it cannot be forgotten. It is not a secret: all anybody can do with it is leave their own checks out
of the count. Checks saved before this existed, or made without it, are marked with api/scripts/mark_tests.py."""
import re
import threading
import time

from . import config, kv

HOURS = 24
HEADER = "x-checkam-test"
COMMAND = re.compile(r"(?i)^\W*test(?:e|ing)?\s+(on|off)\W*$")
TEXT = {
    "en": {"on": "🧪 Test mode is on in this chat for 24 hours. Your checks work as usual but are not counted. Send “test off” to end it.",
           "off": "Test mode is off. Your checks count again."},
    "fr": {"on": "🧪 Le mode test est activé ici pendant 24 heures. Vos vérifications marchent comme d'habitude mais ne sont pas comptées. Envoyez « test off » pour l'arrêter.",
           "off": "Le mode test est désactivé. Vos vérifications comptent à nouveau."},
}
_until: dict[str, float] = {}
_lock = threading.Lock()


def switch(chat: str, on: bool) -> None:
    with _lock:
        for old in [k for k, t in _until.items() if t < time.time()]:
            _until.pop(old)
        if on:
            _until[chat] = time.time() + HOURS * 3600
        else:
            _until.pop(chat, None)
    kv.put(f"tester:{chat}", "1" if on else "0", HOURS * 3600)


def active(chat: str) -> bool:
    if not config.PILOT:
        return False
    with _lock:
        if _until.get(chat, 0) > time.time():
            return True
    return kv.get(f"tester:{chat}") == "1"


def command(chat: str, text: str) -> str:
    """"on" or "off" when the message switches test mode, after doing it; "" otherwise."""
    m = COMMAND.match(text or "") if config.PILOT else None
    if not m:
        return ""
    switch(chat, m.group(1).lower() == "on")
    return m.group(1).lower()
