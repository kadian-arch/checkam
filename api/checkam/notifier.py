"""Tells the right people by email when something needs them.

The in-app bell (store.notify) is always written. This module adds email on top and never gets in the way of the request that
caused it: sending runs in a background thread, a failed channel is logged and skipped, and with nothing configured it does nothing.

Channels, each switched on by its own settings:
  Huawei Cloud SMN (Simple Message Notification)  HUAWEI_SMN_PROJECT_ID, HUAWEI_SMN_REGION, HUAWEI_SMN_USER, HUAWEI_SMN_PASSWORD,
                                                  HUAWEI_SMN_DOMAIN, and one topic URN per audience in HUAWEI_SMN_TOPICS (JSON).
  SMTP (any mail provider)                        CHECKAM_SMTP_HOST, CHECKAM_SMTP_PORT, CHECKAM_SMTP_USER, CHECKAM_SMTP_PASSWORD, CHECKAM_MAIL_FROM.

The email carries only a short line and a link to sign in. It never carries a phone number, a message text or any personal detail.

An account receives email only after its holder typed a code that was sent to the address (store.mail_confirm). An address typed wrong, or
one that belongs to somebody else, therefore never hears anything from a workspace it is not part of."""
from __future__ import annotations

import html
import json
import logging
import smtplib
import ssl
import threading
import urllib.request
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from pathlib import Path

from . import access, config, store

log = logging.getLogger("checkam.notifier")
SITE = config.env("CHECKAM_PUBLIC_URL", "https://checkam.me")
SUBJECT_PREFIX = "CheckAm"
LOGO = Path(__file__).resolve().parent / "assets" / "mail-logo.png"
TEXT = {
    "en": {"tag": "Fraud intelligence for Cameroon", "label": "Workspace notice", "hello": "Hello {name},", "hello_anyone": "Hello,", "open": "Open the workspace", "sign_in": "Sign in to read it:",
           "why": "You receive this because you turned on email for your CheckAm workspace account. You can turn it off in the workspace, under Notifications.",
           "code_label": "Confirm your email", "code_text": "Type this code in the workspace to receive your notices and weekly reports by email.",
           "code_life": "The code works for 15 minutes. If you did not ask for it, ignore this message and nothing will be sent to you.", "code_why": "Sent because someone signed in to this CheckAm account asked for a code.", "code_subject": "Your CheckAm confirmation code"},
    "fr": {"tag": "Analyse de la fraude pour le Cameroun", "label": "Avis de l'espace de travail", "hello": "Bonjour {name},", "hello_anyone": "Bonjour,", "open": "Ouvrir l'espace de travail", "sign_in": "Connectez-vous pour le lire :",
           "why": "Vous recevez ce message parce que vous avez activé les e-mails de votre compte CheckAm. Vous pouvez les désactiver dans l'espace de travail, sous Notifications.",
           "code_label": "Confirmez votre e-mail", "code_text": "Tapez ce code dans l'espace de travail pour recevoir vos avis et vos rapports hebdomadaires par e-mail.",
           "code_life": "Le code est valable 15 minutes. Si vous ne l'avez pas demandé, ignorez ce message et rien ne vous sera envoyé.", "code_why": "Envoyé parce qu'une personne connectée à ce compte CheckAm a demandé un code.", "code_subject": "Votre code de confirmation CheckAm"},
}


def recipients(audience: str) -> list[str]:
    """Emails of the accounts that hear about this audience: the desk side for "desk", one operator's team for "operator:<key>",
    the accounts of one partner organisation for "org:<name>" (the name as typed when the account was opened, case ignored)."""
    out = []
    for a in store.list_analysts():
        acc = access.Account(a["email"], a["role"], a["org"])
        if audience == "desk" and acc.desk and not acc.operator:
            out.append(acc.email)
        elif audience == "admin" and acc.can(access.Perm.ADMIN) and not acc.operator:
            out.append(acc.email)
        elif audience.startswith("operator:") and acc.operator == audience.split(":", 1)[1]:
            out.append(acc.email)
        elif audience.startswith("org:") and acc.role in access.EXTERNAL and (acc.org or "").strip().lower() == audience.split(":", 1)[1]:
            out.append(acc.email)
    return out


def _page(lang: str, label: str, body: str, foot: str) -> str:
    """The CheckAm frame every email shares. Tables and inline styles, because mail clients ignore most other things."""
    t = TEXT[lang]
    sans = "font-family:'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
    return f"""<!doctype html><html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="light"><title>CheckAm</title></head>
<body style="margin:0;padding:0;background:#ece9e1;{sans};color:#0f1620">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#ece9e1"><tr><td align="center" style="padding:28px 12px">
<table role="presentation" width="600" cellpadding="0" cellspacing="0" style="max-width:600px;width:100%;background:#ffffff;border-radius:14px;overflow:hidden">
<tr><td style="background:#0f1620;padding:22px 28px"><table role="presentation" cellpadding="0" cellspacing="0"><tr>
<td style="padding-right:14px"><img src="cid:checkam-logo" width="44" height="44" alt="CheckAm" style="display:block;border-radius:10px"></td>
<td style="{sans}"><div style="color:#ffffff;font-size:22px;font-weight:700;line-height:26px">Check<span style="color:#f5a524">Am</span></div><div style="color:#a9b4c4;font-size:13px;line-height:18px">{html.escape(t["tag"])}</div></td></tr></table></td></tr>
<tr><td style="background:#f5a524;height:4px;line-height:4px;font-size:0">&nbsp;</td></tr>
<tr><td style="padding:30px 28px 32px;{sans}"><p style="margin:0 0 10px;color:#8a5a00;font-size:13px;font-weight:600">{html.escape(label)}</p>
{body}</td></tr>
<tr><td style="padding:18px 28px 22px;border-top:1px solid #e6e2d8;color:#5f6b7b;font-size:12px;line-height:18px;{sans}">{html.escape(foot)}<br><a href="{html.escape(SITE)}" style="color:#5f6b7b">checkam.me</a></td></tr>
</table></td></tr></table></body></html>"""


def first_name(email: str) -> str:
    """How an email greets its reader: the first word of the name on the account, or nothing when it has none."""
    row = next((a for a in store.list_analysts() if a["email"] == email.lower()), None)
    name = " ".join(((row or {}).get("name") or "").split())
    return name.split(" ")[0] if name else ""


def link_url(link: str = "") -> str:
    """Where the button goes: the reports page, one alert or one piece of feedback, or the workspace."""
    if link == "reports":
        return f"{SITE}/analyst?open=reports"
    return f"{SITE}/analyst" + (f"?alert={link}" if link else "")


def render(text: str, link: str = "", lang: str = "en", name: str = "", notice: dict | None = None) -> tuple[str, str]:
    """The same message as plain text and as a branded HTML page, so a mail client that cannot show HTML still reads it.
    notice, when given, is the full email in this language: label, title, paragraphs, facts (label, value) and the button's words.
    Without it the one-line text is the whole message."""
    lang = lang if lang in TEXT else "en"
    t = TEXT[lang]
    n = notice or {}
    url = link_url(link)
    hello = t["hello"].format(name=name) if name else t["hello_anyone"]
    title, lines = n.get("title") or text, n.get("lines") or []
    facts = [(f[0], f[1], f[2] if len(f) > 2 else "") for f in n.get("facts") or []]  # (label, figure, an optional quieter note under the figure)
    button = n.get("button") or t["open"]
    plain = "\n\n".join(["CheckAm", hello, title, *lines, *(["\n".join(f"{k}{' :' if lang == 'fr' else ':'} {v}{f' ({note})' if note else ''}" for k, v, note in facts)] if facts else []),
                          (f"{button}{' :' if lang == 'fr' else ':'} {url}" if n.get("button") else f"{t['sign_in']} {url}"), *([n["after"]] if n.get("after") else []), t["why"]])
    rows = "".join(f"""<tr><td style="padding:12px 16px;border-top:1px solid #e6e2d8;color:#3d4858;font-size:14px;line-height:20px">{html.escape(k)}</td>
<td align="right" style="padding:12px 16px;border-top:1px solid #e6e2d8;font-size:16px;line-height:20px;font-weight:700;color:#0f1620">{html.escape(v)}{f'<div style="font-size:12px;line-height:17px;font-weight:400;color:#5f6b7b">{html.escape(note)}</div>' if note else ''}</td></tr>""" for k, v, note in facts)
    table = f"""<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:0 0 26px;background:#f6f4ef;border-radius:10px;border-collapse:separate">{rows}</table>""" if facts else ""
    paras = "".join(f'<p style="margin:0 0 18px;font-size:15px;line-height:23px;color:#2b3442">{html.escape(x)}</p>' for x in lines)
    after = f'<p style="margin:22px 0 0;font-size:13px;line-height:20px;color:#5f6b7b">{html.escape(n["after"])}</p>' if n.get("after") else ""
    body = f"""<p style="margin:0 0 14px;font-size:15px;line-height:22px;color:#2b3442">{html.escape(hello)}</p>
<p style="margin:0 0 18px;font-size:20px;line-height:29px;font-weight:600">{html.escape(title)}</p>{paras}{table}
<table role="presentation" cellpadding="0" cellspacing="0"><tr><td style="background:#0f1620;border-radius:8px"><a href="{html.escape(url)}" style="display:inline-block;padding:14px 26px;color:#ffffff;text-decoration:none;font-size:15px;font-weight:600">{html.escape(button)}</a></td></tr></table>{after}"""
    return plain, _page(lang, n.get("label") or t["label"], body, t["why"])


def render_code(code: str, lang: str = "en") -> tuple[str, str, str]:
    """The email that proves an address belongs to the account holder: subject, plain text, HTML."""
    lang = lang if lang in TEXT else "en"
    t = TEXT[lang]
    plain = f"CheckAm\n\n{t['code_text']}\n\n{code}\n\n{t['code_life']}"
    body = f"""<p style="margin:0 0 20px;font-size:17px;line-height:26px">{html.escape(t["code_text"])}</p>
<p style="margin:0 0 20px;padding:16px 0;background:#f6f4ef;border-radius:10px;text-align:center;font-size:34px;line-height:40px;font-weight:700;letter-spacing:8px">{html.escape(code)}</p>
<p style="margin:0;color:#3d4858;font-size:14px;line-height:21px">{html.escape(t["code_life"])}</p>"""
    return t["code_subject"], plain, _page(lang, t["code_label"], body, t["code_why"])


class Channel:
    name = "channel"
    by_person = True  # sends to the addresses it is given; a channel that keeps its own list of subscribers says False

    def enabled(self) -> bool:
        return False

    def send(self, audience: str, emails: list[str], subject: str, plain: str, page: str) -> None:
        raise NotImplementedError


class Smtp(Channel):
    name = "smtp"

    def enabled(self) -> bool:
        return bool(config.env("CHECKAM_SMTP_HOST") and config.env("CHECKAM_MAIL_FROM"))

    def send(self, audience, emails, subject, plain, page):
        host, port = config.env("CHECKAM_SMTP_HOST"), int(config.env("CHECKAM_SMTP_PORT", "587"))
        sender = config.env("CHECKAM_MAIL_FROM")
        with smtplib.SMTP(host, port, timeout=15) as s:
            s.starttls(context=ssl.create_default_context())
            if config.env("CHECKAM_SMTP_USER"):
                s.login(config.env("CHECKAM_SMTP_USER"), config.env("CHECKAM_SMTP_PASSWORD"))
            for to in emails:   # one message each, so nobody sees who else is on the list
                s.send_message(self.message(sender, to, subject, plain, page))

    @staticmethod
    def message(sender: str, to: str, subject: str, plain: str, page: str) -> EmailMessage:
        m = EmailMessage()
        m["Subject"], m["From"], m["To"] = " ".join(subject.split()), formataddr(("CheckAm", sender)), to
        m["Date"], m["Message-ID"], m["Auto-Submitted"] = formatdate(), make_msgid(domain="checkam.me"), "auto-generated"
        m.set_content(plain)
        m.add_alternative(page, subtype="html")
        m.get_payload()[1].add_related(LOGO.read_bytes(), "image", "png", cid="<checkam-logo>", filename="checkam.png", disposition="inline")
        return m


class HuaweiSmn(Channel):
    """Huawei Cloud Simple Message Notification: publishes to the topic that holds the audience's subscribers. SMN delivers the email
    and, if people subscribe a phone number too, an SMS. The people on a topic are managed in the Huawei console, so this class sends
    the message and the console decides who receives it. SMN mail is plain text."""
    name = "huawei-smn"
    by_person = False

    def enabled(self) -> bool:
        return all(config.env(k) for k in ("HUAWEI_SMN_PROJECT_ID", "HUAWEI_SMN_REGION", "HUAWEI_SMN_USER", "HUAWEI_SMN_PASSWORD", "HUAWEI_SMN_DOMAIN", "HUAWEI_SMN_TOPICS"))

    def _call(self, url: str, body: dict, token: str = "") -> tuple[int, dict, str]:
        req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json;charset=utf8", **({"X-Auth-Token": token} if token else {})})
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read()
            return r.status, json.loads(raw or b"{}"), r.headers.get("X-Subject-Token", "")

    def token(self) -> str:
        region = config.env("HUAWEI_SMN_REGION")
        body = {"auth": {"identity": {"methods": ["password"], "password": {"user": {"name": config.env("HUAWEI_SMN_USER"), "password": config.env("HUAWEI_SMN_PASSWORD"),
                "domain": {"name": config.env("HUAWEI_SMN_DOMAIN")}}}}, "scope": {"project": {"id": config.env("HUAWEI_SMN_PROJECT_ID")}}}}
        return self._call(f"https://iam.{region}.myhuaweicloud.com/v3/auth/tokens", body)[2]

    def send(self, audience, emails, subject, plain, page):
        urn = json.loads(config.env("HUAWEI_SMN_TOPICS")).get(audience) or json.loads(config.env("HUAWEI_SMN_TOPICS")).get("default")
        if not urn:
            return
        region, project = config.env("HUAWEI_SMN_REGION"), config.env("HUAWEI_SMN_PROJECT_ID")
        self._call(f"https://smn.{region}.myhuaweicloud.com/v2/{project}/notifications/topics/{urn}/publish", {"subject": subject[:100], "message": plain}, self.token())


CHANNELS: list[Channel] = [HuaweiSmn(), Smtp()]


def by_language(emails: list[str]) -> dict[str, list[str]]:
    """The addresses that may receive mail, grouped by the language their holder chose. An address nobody confirmed is left out."""
    out: dict[str, list[str]] = {}
    for e in emails:
        pref = store.mail_pref(e)
        if pref["on"]:
            out.setdefault(pref["lang"], []).append(e)
    return out


def _deliver(audience: str, text: str, link: str, fr: str = "", notices: dict | None = None) -> None:
    """notices holds the full email per language ({"en": {...}, "fr": {...}}); each person is greeted by name in the language they chose."""
    channels = [c for c in CHANNELS if c.enabled()]
    if not channels:
        return
    notices = notices or {}
    groups = by_language(recipients(audience))
    for c in channels:
        for lang, emails in (groups.items() if c.by_person else [("en", [])]):
            said, n = (fr if lang == "fr" and fr else text), notices.get(lang)
            subject = (n or {}).get("subject") or f"{SUBJECT_PREFIX}: {said}"
            for to in (emails if c.by_person else [None]):
                plain, page = render(said, link, lang, first_name(to) if to else "", n)
                try:
                    c.send(audience, [to] if to else [], subject[:120], plain, page)
                except Exception as e:   # a failed channel must never stop the others or the request
                    log.warning("notification by %s failed: %s", c.name, type(e).__name__)


def can_mail() -> bool:
    return Smtp().enabled()


def send_code(email: str, code: str, lang: str) -> bool:
    """Waits for the answer, because the person is looking at the screen. False when the mail server refused."""
    subject, plain, page = render_code(code, lang)
    try:
        Smtp().send("", [email], subject, plain, page)
        return True
    except Exception as e:
        log.warning("confirmation email failed: %s", type(e).__name__)
        return False


def dispatch(audience: str, text: str, link: str = "", wait: bool = False, fr: str = "", notices: dict | None = None) -> None:
    """Fire and forget. wait=True is for tests."""
    t = threading.Thread(target=_deliver, args=(audience, text, link, fr, notices), daemon=True)
    t.start()
    if wait:
        t.join()
