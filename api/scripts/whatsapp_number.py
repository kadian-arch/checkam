"""Connect a WhatsApp business number after it was added and verified in the Meta app. Run it where WHATSAPP_TOKEN is set (the Render shell):

    python api/scripts/whatsapp_number.py                                  the accounts and numbers this token can see
    python api/scripts/whatsapp_number.py --account ACCOUNT_ID             the numbers of one account, when the list is empty
    python api/scripts/whatsapp_number.py --account ACCOUNT_ID --link      a number Meta already shows as Connected: the webhook, the profile
                                                                           with its picture, and the suggestions of a new chat. Safe to run again
    python api/scripts/whatsapp_number.py --account ACCOUNT_ID --register NUMBER_ID

--register asks for a 6-digit PIN without showing it: a new one you choose, or the one already set on the number. Keep it in a password
manager, Meta asks for it when the number is moved. Meta allows 10 tries in 72 hours. The token and the PIN are never printed."""
import argparse
import getpass
import os
import re
import sys

import httpx

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from checkam import whatsapp  # noqa: E402

# Meta keeps one description, one picture and one list of suggestions for everybody, whatever language a phone is set to. One language
# then, and the chat itself answers each person in theirs.
PROFILE = {"messaging_product": "whatsapp", "about": "Check a message before you pay. Free.", "vertical": "OTHER", "email": "groundtruth.cm@gmail.com",
           "websites": ["https://checkam.me"],
           "description": "CheckAm tells you if a message is real or a scam, before you pay. Send the message, a link, a number, a screenshot or a voice note. "
                          "You get a clear answer, the reasons and what to do. Made for Cameroon. Free, no sign-up, your number is never kept. Answers in English and French."}
SUGGESTIONS = {"prompts": ["How does CheckAm work?", "I already paid or gave a code", "I am on a call with someone asking for money"],
               "commands": [{"command_name": "start", "command_description": "What CheckAm does"},
                            {"command_name": "paid", "command_description": "You already paid or gave a code"},
                            {"command_name": "pay", "command_description": "Before you pay someone"},
                            {"command_name": "call", "command_description": "You are on a call"},
                            {"command_name": "alerts", "command_description": "Scams going round"},
                            {"command_name": "privacy", "command_description": "How your data is treated"},
                            {"command_name": "language", "command_description": "English or French"}]}
PICTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "web", "public", "icon-512.png")


def call(method: str, path: str, **k) -> dict:
    try:
        return httpx.request(method, f"{whatsapp.GRAPH}/{path}", headers=k.pop("headers", {"Authorization": f"Bearer {whatsapp.token()}"}), timeout=30, **k).json()
    except (httpx.HTTPError, ValueError):
        return {"error": {"message": "no answer from Meta"}}


def say(what: str, out: dict) -> bool:
    bad = out.get("error")
    print(f"{what}: {'ok' if not bad else 'REFUSED, ' + str(bad.get('message', ''))}")
    return not bad


def accounts() -> list[str]:
    """The WhatsApp accounts the token was given, from the token's own description."""
    out = call("GET", "debug_token", params={"input_token": whatsapp.token()})
    ids = {i for s in (out.get("data") or {}).get("granular_scopes", []) if "whatsapp" in s.get("scope", "") for i in s.get("target_ids", [])}
    if ids:
        return sorted(ids)
    # a token that may use everything its user was given lists nothing here: ask the businesses it belongs to
    for b in call("GET", "me/businesses", params={"fields": "id"}).get("data") or []:
        for edge in ("owned_whatsapp_business_accounts", "client_whatsapp_business_accounts"):
            ids |= {a["id"] for a in call("GET", f"{b['id']}/{edge}", params={"fields": "id"}).get("data") or []}
    return sorted(ids)


def show(account: str) -> None:
    out = call("GET", f"{account}/phone_numbers", params={"fields": "id,display_phone_number,verified_name,code_verification_status,platform_type,name_status"})
    print(f"\nAccount {account}")
    if out.get("error"):
        say("  numbers", out)
    for n in out.get("data", []):
        live = "connected" if n.get("platform_type") == "CLOUD_API" else "NOT registered yet"
        print(f"  {n.get('display_phone_number')}  name: {n.get('verified_name')}  verified: {n.get('code_verification_status')}  {live}  number id: {n.get('id')}")


def picture() -> str:
    """Give Meta the logo (its resumable upload) and get back the handle a profile needs, or ""."""
    app = (call("GET", "debug_token", params={"input_token": whatsapp.token()}).get("data") or {}).get("app_id", "")
    path = PICTURE if os.path.exists(PICTURE) else os.path.join(os.path.dirname(PICTURE), "..", "dist", "icon-512.png")
    if not app or not os.path.exists(path):
        return ""
    with open(path, "rb") as f:
        raw = f.read()
    place = call("POST", f"{app}/uploads", params={"file_name": "checkam.png", "file_length": len(raw), "file_type": "image/png"})
    if not say("logo, place to upload", place):
        return ""
    sent = call("POST", place["id"], content=raw, headers={"Authorization": f"OAuth {whatsapp.token()}", "file_offset": "0"})
    return sent.get("h", "") if say("logo", sent) else ""


def register(account: str, number: str) -> int:
    pin = getpass.getpass("6-digit PIN (nothing shows while you type): ").strip()
    if not re.fullmatch(r"\d{6}", pin):
        print("The PIN must be 6 digits. Nothing was sent.")
        return 1
    ok = say("register the number", call("POST", f"{number}/register", json={"messaging_product": "whatsapp", "pin": pin}))
    return 0 if link(account, [number]) and ok else 1


def link(account: str, numbers: list[str]) -> bool:
    ok = say("link the account to our webhook", call("POST", f"{account}/subscribed_apps"))
    logo = picture()
    for n in numbers:
        ok = say("business profile", call("POST", f"{n}/whatsapp_business_profile", json={**PROFILE, **({"profile_picture_handle": logo} if logo else {})})) and ok
        ok = say("suggestions in a new chat", call("POST", f"{n}/conversational_automation", json=SUGGESTIONS)) and ok
    show(account)
    return ok


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--account", default="")
    ap.add_argument("--register", default="", metavar="NUMBER_ID")
    ap.add_argument("--link", action="store_true")
    args = ap.parse_args(argv)
    if not whatsapp.token():
        print("WHATSAPP_TOKEN is not set here. Run this in the Render shell.")
        return 1
    if args.link and args.account:
        found = [n["id"] for n in call("GET", f"{args.account}/phone_numbers", params={"fields": "id"}).get("data") or []]
        return 0 if link(args.account, found) else 1
    if args.register or args.link:
        if not args.account:
            print("Give the account too: --account ACCOUNT_ID --register NUMBER_ID")
            return 1
        return register(args.account, args.register)
    found = [args.account] if args.account else accounts()
    for a in found:
        show(a)
    if not found:
        print("Meta does not say which accounts this token can use. That is normal for a system user. Copy the account ID from Business settings, "
              "Messaging accounts, and give it with --account")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
