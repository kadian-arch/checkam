"""Connect a WhatsApp business number after it was added and verified in the Meta app. Run it where WHATSAPP_TOKEN is set (the Render shell):

    python api/scripts/whatsapp_number.py                                  the accounts and numbers this token can see
    python api/scripts/whatsapp_number.py --account ACCOUNT_ID             the numbers of one account, when the list is empty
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

PROFILE = {"messaging_product": "whatsapp", "about": "Check a message before you pay. Free.", "vertical": "OTHER", "email": "groundtruth.cm@gmail.com",
           "websites": ["https://checkam.me"],
           "description": "Forward a suspicious message, screenshot or voice note and CheckAm tells you if it is a scam, why, and what to do. "
                          "Transférez un message suspect : CheckAm vous dit si c'est une arnaque, pourquoi, et quoi faire."}


def call(method: str, path: str, **k) -> dict:
    try:
        return httpx.request(method, f"{whatsapp.GRAPH}/{path}", headers={"Authorization": f"Bearer {whatsapp.token()}"}, timeout=30, **k).json()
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
    return sorted(ids)


def show(account: str) -> None:
    out = call("GET", f"{account}/phone_numbers", params={"fields": "id,display_phone_number,verified_name,code_verification_status,platform_type,name_status"})
    print(f"\nAccount {account}")
    if out.get("error"):
        say("  numbers", out)
    for n in out.get("data", []):
        live = "connected" if n.get("platform_type") == "CLOUD_API" else "NOT registered yet"
        print(f"  {n.get('display_phone_number')}  name: {n.get('verified_name')}  verified: {n.get('code_verification_status')}  {live}  number id: {n.get('id')}")


def register(account: str, number: str) -> int:
    pin = getpass.getpass("6-digit PIN (nothing shows while you type): ").strip()
    if not re.fullmatch(r"\d{6}", pin):
        print("The PIN must be 6 digits. Nothing was sent.")
        return 1
    ok = say("register the number", call("POST", f"{number}/register", json={"messaging_product": "whatsapp", "pin": pin}))
    ok = say("link the account to our webhook", call("POST", f"{account}/subscribed_apps")) and ok
    ok = say("business profile", call("POST", f"{number}/whatsapp_business_profile", json=PROFILE)) and ok
    show(account)
    return 0 if ok else 1


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--account", default="")
    ap.add_argument("--register", default="", metavar="NUMBER_ID")
    args = ap.parse_args(argv)
    if not whatsapp.token():
        print("WHATSAPP_TOKEN is not set here. Run this in the Render shell.")
        return 1
    if args.register:
        if not args.account:
            print("Give the account too: --account ACCOUNT_ID --register NUMBER_ID")
            return 1
        return register(args.account, args.register)
    found = [args.account] if args.account else accounts()
    for a in found:
        show(a)
    if not found:
        print("This token lists no WhatsApp account. Give its id with --account, or assign the account to the system user.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
