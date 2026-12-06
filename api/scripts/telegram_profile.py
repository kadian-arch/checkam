"""Set the Telegram bot's profile from the bot's own code, so it never drifts from what the bot says.

    python api/scripts/telegram_profile.py --dry-run     prints the name, descriptions and command menu, sends nothing
    python api/scripts/telegram_profile.py               sets them on Telegram (English as the default, French for French phones)

Everything comes from api/checkam/telegram.py: PROFILE (descriptions), COMMANDS (the /help list, which is also the menu)
and PROFILE_VERSION. Raise PROFILE_VERSION there when you change them, run this, and the version shows at the end of
the bot's description on Telegram. Needs TELEGRAM_BOT_TOKEN in the environment or in .env (not for --dry-run)."""
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from checkam import telegram  # noqa: E402

# Telegram's own limits
SHORT_MAX, LONG_MAX, NAME_MAX, COMMAND_MAX = 120, 512, 64, 256
# "" is the default every phone sees; "fr" is what phones set to French see
LANGS = (("", "en"), ("fr", "fr"))


def problems() -> list[str]:
    """What Telegram would refuse, found before anything is sent."""
    out = []
    for _, lang in LANGS:
        p = telegram.profile(lang)
        if len(p["short"]) > SHORT_MAX:
            out.append(f"{lang}: short description is {len(p['short'])} characters, Telegram allows {SHORT_MAX}")
        if len(p["long"]) > LONG_MAX:
            out.append(f"{lang}: description is {len(p['long'])} characters, Telegram allows {LONG_MAX}")
        if len(p["name"]) > NAME_MAX:
            out.append(f"{lang}: name is too long")
        for c in p["commands"]:
            if not (1 <= len(c["description"]) <= COMMAND_MAX):
                out.append(f"{lang}: /{c['command']} description length {len(c['description'])}")
    return out


def show() -> None:
    print(f"CheckAm Telegram profile, version {telegram.PROFILE_VERSION}\n")
    for code, lang in LANGS:
        p = telegram.profile(lang)
        print(f"=== language: {code or 'default (English)'} ===")
        print(f"name: {p['name']}")
        print(f"short description ({len(p['short'])}/{SHORT_MAX}):\n{p['short']}\n")
        print(f"description ({len(p['long'])}/{LONG_MAX}):\n{p['long']}\n")
        print("command menu:")
        for c in p["commands"]:
            print(f"  /{c['command']} - {c['description']}")
        print()


def apply() -> int:
    if not telegram.TOKEN:
        print("TELEGRAM_BOT_TOKEN is not set. Put it in .env or in this PowerShell window, then run again.")
        return 1

    def call(method: str, **body) -> dict:
        try:
            r = httpx.post(f"{telegram.API}/{method}", timeout=30, json=body).json()
        except (httpx.HTTPError, ValueError) as err:
            r = {"ok": False, "description": f"no answer ({type(err).__name__})"}
        print(f"{method}[{body.get('language_code') or 'default'}]: {'ok' if r.get('ok') else r.get('description')}")
        return r

    failed = 0
    for code, lang in LANGS:
        p = telegram.profile(lang)
        extra = {"language_code": code} if code else {}
        for method, body in (("setMyName", {"name": p["name"]}), ("setMyShortDescription", {"short_description": p["short"]}),
                             ("setMyDescription", {"description": p["long"]}), ("setMyCommands", {"commands": p["commands"]})):
            failed += not call(method, **body, **extra).get("ok")
    failed += not call("setChatMenuButton", menu_button={"type": "commands"}).get("ok")

    # read it back: what Telegram now holds must be what this code built
    for code, lang in LANGS:
        extra = {"language_code": code} if code else {}
        p = telegram.profile(lang)
        held = (call("getMyDescription", **extra).get("result") or {}).get("description", "")
        menu = call("getMyCommands", **extra).get("result") or []
        same = held == p["long"] and [c.get("command") for c in menu] == [c["command"] for c in p["commands"]]
        print(f"  {code or 'default'}: {'matches version ' + telegram.PROFILE_VERSION if same else 'DOES NOT MATCH, run again'}")
        failed += not same
    print("\nDone." if not failed else f"\n{failed} step(s) failed, see above.")
    return 1 if failed else 0


def main(argv: list[str]) -> int:
    bad = problems()
    if bad:
        print("Not sent. Fix these in api/checkam/telegram.py first:\n" + "\n".join(f"  {b}" for b in bad))
        return 1
    if "--dry-run" in argv:
        show()
        return 0
    show()
    return apply()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
