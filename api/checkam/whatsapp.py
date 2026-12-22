"""WhatsApp channel on Meta's WhatsApp Cloud API: forward a message or send a screenshot and get the same verdict as the app and the
Telegram bot, in the language of the message, in a compact format that reads well on a phone.

The webhook runs inside the API process, like Telegram's. Every call to Meta goes through one small client (`client`), so tests
and a judge's machine need no internet. The channel is off until WHATSAPP_TOKEN, WHATSAPP_VERIFY_TOKEN and WHATSAPP_APP_SECRET are set.

Privacy is Telegram's: the sender's number is used to send the reply and, as a one-way hash that lives only in memory, to count
requests. It is never written to the database, a log or a trace."""
import hashlib
import hmac
import html
import re
import sys
import threading
import time
import traceback

import httpx

from . import agents, assistant, claims, config, heard, kv, security, telegram, testers
from .adapters import pictures, speech

# Meta removes each Graph API version about two years after release (v21.0 goes on 21 January 2027); v25.0 is
# supported until July 2028. WHATSAPP_GRAPH_VERSION moves it without a code change
GRAPH = "https://graph.facebook.com/" + (config.env("WHATSAPP_GRAPH_VERSION") or "v25.0")
THREAD_SECONDS = 24 * 3600
SEEN_SECONDS = 24 * 3600


# ------------------------------------------------------------------------------------------------------------- settings
def token() -> str:
    return config.env("WHATSAPP_TOKEN")


def verify_token() -> str:
    return config.env("WHATSAPP_VERIFY_TOKEN")


def app_secret() -> str:
    return config.env("WHATSAPP_APP_SECRET")


def enabled() -> bool:
    """On only when all three are set. Without them the webhook does not exist and the health page says so."""
    return bool(token() and verify_token() and app_secret())


def status() -> str:
    return "on" if enabled() else "off"


def verify_signature(raw: bytes, header: str) -> bool:
    """X-Hub-Signature-256 is "sha256=" and the HMAC-SHA256 of the exact request body, keyed with the app secret."""
    secret = app_secret()
    if not secret or not header.startswith("sha256="):
        return False
    good = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(header[7:].strip().lower(), good)


# ---------------------------------------------------------------------------------------------------------------- client
def address(to: str) -> dict:
    """A phone number goes in `to`. Someone who uses a WhatsApp username may reach us without one: Meta then gives an id made for
    this business only (two letters, a dot, then letters and digits), which goes in `recipient`."""
    return {"recipient_type": "individual", "recipient": to} if USER_ID.fullmatch(to) else {"to": to}


class Cloud:
    """The only place that talks to Meta. Tests replace `whatsapp.client` with an object that has the same methods."""

    def __init__(self):
        self._http = httpx.Client(timeout=30)

    def _auth(self) -> dict:
        return {"Authorization": f"Bearer {token()}"}

    def send(self, phone_number_id: str, to: str, text: str) -> str | None:
        """Send one text message; returns the id Meta gave it (a later reply names it), or None."""
        return self._post(phone_number_id, to, {"type": "text", "text": {"body": text[:4000], "preview_url": False}})

    def _post(self, phone_number_id: str, to: str, what: dict) -> str | None:
        try:
            r = self._http.post(f"{GRAPH}/{phone_number_id}/messages", headers=self._auth(), json={"messaging_product": "whatsapp", **address(to), **what})
            out = r.json()
        except (httpx.HTTPError, ValueError):
            print("whatsapp send: no answer", file=sys.stderr, flush=True)
            return None
        if r.status_code >= 400:
            print(f"whatsapp send refused: {r.status_code} {(out.get('error') or {}).get('message', '')}", file=sys.stderr, flush=True)  # never the number
            return None
        return ((out.get("messages") or [{}])[0]).get("id")

    def offer(self, phone_number_id: str, to: str, text: str, buttons: list[tuple[str, str]], foot: str = "", picture: str = "") -> str | None:
        """A message with up to three buttons under it, and a picture above when one is given. If Meta refuses it, the words still go out."""
        box = {"type": "button", "body": {"text": text}, "action": {"buttons": [{"type": "reply", "reply": {"id": i, "title": title}} for i, title in buttons[:3]]}}
        if foot:
            box["footer"] = {"text": foot}
        if picture:
            box["header"] = {"type": "image", "image": {"link": picture}}
        return self._post(phone_number_id, to, {"type": "interactive", "interactive": box}) or self.send(phone_number_id, to, text)

    def typing(self, phone_number_id: str, message_id: str) -> None:
        """Mark the message read and show "typing…" while the agents work. Meta counts every message we send against a free
        monthly allowance (1,000 for each number, read 12 December 2026), and this is not a message."""
        try:
            self._http.post(f"{GRAPH}/{phone_number_id}/messages", headers=self._auth(),
                            json={"messaging_product": "whatsapp", "status": "read", "message_id": message_id, "typing_indicator": {"type": "text"}})
        except httpx.HTTPError:
            pass

    def download(self, media_id: str, limit: int) -> bytes | None:
        """A file the person sent, through the media API; None when it is missing or too large."""
        try:
            meta = self._http.get(f"{GRAPH}/{media_id}", headers=self._auth()).json()
            url = meta.get("url")
            if not url or (meta.get("file_size") or 0) > limit:
                return None
            raw = self._http.get(url, headers=self._auth()).content
        except (httpx.HTTPError, ValueError):
            return None
        return raw if len(raw) <= limit else None

    def media(self, media_id: str) -> tuple[str, str] | None:
        """An image the person sent, as (base64, mime type), or None."""
        raw = self.download(media_id, pictures.MAX_BYTES)
        return pictures.load(raw) if raw else None


client = Cloud()


# ---------------------------------------------------------------------------------------------------------------- words
TEXT = {
    "en": {"start": "Got a message you are not sure about? I check it and tell you if it is real or a scam, before you pay.\n\n"
                    "*Send me any of these*\n💬 the message, a link or a phone number\n📷 a screenshot or a photo\n🎙️ a voice note\n\n"
                    "*You get back*\n✅ a clear answer\n✅ the reasons\n✅ what to do now",
           "foot": "No sign-up. Your number is never kept.",
           "b_paid": "I already paid", "b_privacy": "My privacy", "b_right": "👍 Good answer", "b_wrong": "👎 It is wrong",
           "busy": "Too many checks from this chat. Try again in {s} s.", "error": "The check failed. Please try again in a minute.",
           "ask": "To decide, I need to know:", "reply": "Answer here in your own words and I check again.",
           "who": "Who sent it? Reply to this message with the name or number shown at the top of the message on your phone.",
           "unsupported": "I can read text, links, screenshots, photos and voice notes, but not this kind of file. Type or paste what it says, or send a screenshot of it, and I will check it.",
           "waiting_hint": "(I am still waiting for the sender, or what the message asks, if you want me to look at it again.)",
           "signed": "🔏 Signed answer",
           "privacy": "*Your privacy*\n\n"
                      "🔒 *Your number is never kept.* I use it to answer you, nothing else.\n"
                      "🔢 *Numbers in your messages become codes* before anything is saved. PINs and codes are removed.\n"
                      "🖼️ *Screenshots and voice notes are not kept.* An AI service reads them once, as they are, so hide anything private first.\n"
                      "🚨 *If it is a scam,* the number asking for money is kept locked for fraud teams. Only the administrator can open it, and must write down why.\n"
                      "🚫 I never sell or publish your messages.\n\n"
                      "Want a check removed? Write to groundtruth.cm@gmail.com with its signed link.\nEverything in detail: https://checkam.me/privacy",
           "help": "*What you can send me*\n💬 a message, a link, a number, a screenshot or a voice note, and I check it\n\n"
                   "*Or one of these words*\n*paid*: you already paid or gave a code\n*pay*: before you pay someone\n*call*: you are on a call\n*alerts*: scams going round\n"
                   "*privacy*: how I treat your data\n*language*: change language"},
    "fr": {"start": "Vous avez reçu un message et vous avez un doute ? Je le vérifie et je vous dis s'il est vrai ou si c'est une arnaque, avant que vous ne payiez.\n\n"
                    "*Envoyez-moi*\n💬 le message, un lien ou un numéro\n📷 une capture d'écran ou une photo\n🎙️ un message vocal\n\n"
                    "*Vous recevez*\n✅ une réponse claire\n✅ les raisons\n✅ quoi faire maintenant",
           "foot": "Sans inscription. Numéro jamais conservé.",
           "b_paid": "J'ai déjà payé", "b_privacy": "Ma vie privée", "b_right": "👍 Bonne réponse", "b_wrong": "👎 C'est faux",
           "busy": "Trop de vérifications depuis cette conversation. Réessayez dans {s} s.", "error": "La vérification a échoué. Réessayez dans une minute.",
           "ask": "Pour trancher, j'ai besoin de savoir :", "reply": "Répondez ici avec vos mots et je vérifie à nouveau.",
           "who": "Qui l'a envoyé ? Répondez à ce message avec le nom ou le numéro affiché en haut du message sur votre téléphone.",
           "unsupported": "Je lis les textes, les liens, les captures, les photos et les messages vocaux, mais pas ce type de fichier. Écrivez ou collez ce qu'il dit, ou envoyez-en une capture, et je vérifie.",
           "waiting_hint": "(J'attends toujours l'expéditeur, ou ce que le message demande, si vous voulez que je le regarde à nouveau.)",
           "signed": "🔏 Réponse signée",
           "privacy": "*Votre vie privée*\n\n"
                      "🔒 *Votre numéro n'est jamais conservé.* Il me sert à vous répondre, rien d'autre.\n"
                      "🔢 *Les numéros de vos messages deviennent des codes* avant toute sauvegarde. Les codes secrets sont supprimés.\n"
                      "🖼️ *Les captures et les messages vocaux ne sont pas conservés.* Un service d'IA les lit une fois, tels quels : cachez d'abord ce qui est privé.\n"
                      "🚨 *Si c'est une arnaque,* le numéro qui demande l'argent est gardé sous clé pour les équipes anti-fraude. Seul l'administrateur peut l'ouvrir, et il doit écrire pourquoi.\n"
                      "🚫 Je ne vends et ne publie jamais vos messages.\n\n"
                      "Pour faire supprimer une vérification, écrivez à groundtruth.cm@gmail.com avec son lien signé.\nTout en détail : https://checkam.me/privacy",
           "help": "*Ce que vous pouvez m'envoyer*\n💬 un message, un lien, un numéro, une capture ou un message vocal, et je vérifie\n\n"
                   "*Ou un de ces mots*\n*payé* : vous avez déjà payé ou donné un code\n*payer* : avant de payer quelqu'un\n*appel* : vous êtes au téléphone\n*alertes* : les arnaques du moment\n"
                   "*confidentialité* : comment je traite vos données\n*langue* : changer de langue"},
}
NAMES = {"en": "English", "fr": "Français"}  # each language is offered under its own name, whatever the chat speaks
PICTURE = telegram.SITE + "/whatsapp-{lang}.png"
USER_ID = re.compile(r"[A-Z]{2}\.(?:ENT\.)?[A-Za-z0-9]{1,128}")

# A message that is only one of these words is a request to the bot. (what it opens, English, French)
WORDS = [
    ("start", r"start|how does checkam work|hi|hello|hey|good (?:morning|afternoon|evening)", r"bonjour|bonsoir|salut|coucou|d[ée]marrer"),
    ("help", r"help|menu", r"aide"),
    ("privacy", r"privacy|my privacy", r"confidentialit[ée]|(?:ma )?vie priv[ée]e"),
    ("paid", r"paid|i (?:have )?already paid(?: or gave a code)?", r"pay[ée]|j['’]?ai d[ée]j[àa] pay[ée]"),
    ("pay", r"pay", r"payer"),
    ("call", r"call|i am on a call(?: with someone asking for money)?", r"appel"),
    ("alerts", r"alerts?", r"alertes?"),
    ("language", r"language", r"langue"),
    ("en", r"english|anglais", r"(?!)"),
    ("fr", r"(?!)", r"fran[çc]ais|french"),
]


def asked_for(text: str) -> tuple[str, str]:
    """("privacy", "fr") when the whole message is one of our words, with the language of that word; ("", "") otherwise."""
    said = re.sub(r"^[\W_]+|[\W_]+$", "", text.lower())
    said = re.sub(r"[\s,]+checkam$", "", said)
    for what, en, fr in WORDS:
        for lang, pattern in (("en", en), ("fr", fr)):
            if re.fullmatch(pattern, said):
                return what, lang
    return "", ""


# ----------------------------------------------------------------------------------------------- one language for each person
# Meta does not say which language the phone is set to. So: the one the person picked with the button, else the one they write in, and
# English until they have written anything. An answer is never in two languages.
LANG_DAYS = 90
_langs: dict[str, tuple[str, bool]] = {}  # person -> (language, picked by them)


def _language(person: str) -> tuple[str, bool]:
    if person not in _langs:
        kept = (kv.get(f"wa:lang:{person}") or "").split("|")
        if kept[0] in TEXT:
            _langs[person] = (kept[0], kept[-1] == "picked")
    return _langs.get(person, ("en", False))


def _speaks(person: str, lang: str, picked: bool = False) -> None:
    if not picked and _language(person)[1]:
        return  # what they picked stays until they pick again
    if len(_langs) > 20_000:
        _langs.clear()
    _langs[person] = (lang, picked)
    kv.put(f"wa:lang:{person}", f"{lang}|{'picked' if picked else ''}", LANG_DAYS * 86400)


def _known_words(text: str) -> str:
    """The language a text is clearly in, "" when nothing in it tells."""
    lang = agents._guess_lang(text)
    return "fr" if lang == "fr" else "en" if re.search(r"(?i)\b(you|your|the|is|have|received|for|please|it|this|my)\b", text) else ""


def _clean(s: str) -> str:
    """WhatsApp reads * and _ as formatting: remove them from text we did not write, so a reason cannot break the layout.
    The star of an operator's code (*126#) stays: without it the code does something else."""
    return re.sub(r"\*(?!\d[\d*]*#)|[_~`]", "", html.unescape(str(s or ""))).strip()


def render(card: dict, ui: str, seconds: float | None = None, most: int = 3) -> str:
    lang = card.get("language") if card.get("language") in TEXT else ui
    t, tg = TEXT[lang], telegram.TEXT[lang]
    label = telegram.LABEL[lang]["quiet"] if card.get("quiet") else telegram.LABEL[lang].get(card["verdict"], card["verdict"])
    out = [f"*{label}*  · {telegram.EVIDENCE[lang].get(card.get('evidence_level', 'limited'), '')}", f"*{_clean(card.get('headline', ''))}*"]
    if card.get("explain"):
        out.append(_clean(card["explain"]))
    out += [f"ℹ️ {_clean(card[k])}" for k in ("qr_note", "image_note") if card.get(k)]
    if card.get("why"):
        out += ["", f"*{tg['why']}*"] + [f"• {_clean(w['text'])}" for w in card["why"][:most]]
    if card.get("do_now"):
        out += ["", f"*{tg['do']}*"] + [f"✅ {_clean(d)}" for d in card["do_now"][:most]]
    if card.get("dont"):
        out += ["", f"*{tg['dont']}*"] + [f"⛔ {_clean(d)}" for d in card["dont"][:2]]
    foot = []
    if card.get("cached"):
        foot.append(tg["again"].format(n=card["cached"]))
    if seconds is not None:
        foot.append(tg["seconds"].format(s=round(seconds)))
    link = (card.get("receipt") or {}).get("url")
    if link:
        out += ["", f"{t['signed']}: {link}"]
    if foot:
        out += ["", "_" + " · ".join(foot) + "_"]
    return "\n".join(out)[:3500]


BODY = 1024  # the longest text Meta allows above buttons


def _answer(card: dict, ui: str, seconds: float) -> tuple[str, list[tuple[str, str]]]:
    """The answer and its buttons. A long answer loses its third reason
    and third step before it loses the buttons, and never anything else."""
    lang, check_id = card.get("language") if card.get("language") in TEXT else ui, card.get("check_id", "")
    full = render(card, ui, seconds)
    if not check_id or card.get("quiet"):
        return full, []
    t = TEXT[lang]
    buttons = ([(f"a:money:{check_id}", t["b_paid"])] if card["verdict"] in ("scam", "suspicious") else []) + [(f"f:right:{check_id}", t["b_right"]), (f"f:wrong:{check_id}", t["b_wrong"])]
    short = next((x for x in (full, render(card, ui, seconds, most=2)) if len(x) <= BODY), "")
    return (short, buttons) if short else (full, [])


def _plain(text: str) -> str:
    """A page written for Telegram (HTML, slash commands) in WhatsApp's own marks."""
    text = "\n".join(line for line in text.split("\n") if not line.startswith("/"))
    return html.unescape(re.sub(r"</?i>", "_", re.sub(r"</?b>", "*", text))).strip()


def _welcome(pid: str, to: str, ui: str) -> None:
    t, other = TEXT[ui], "fr" if ui == "en" else "en"
    client.offer(pid, to, t["start"], [("m:paid", t["b_paid"]), ("m:privacy", t["b_privacy"]), (f"l:{other}", NAMES[other])], t["foot"], PICTURE.format(lang=ui))


def _open(pid: str, to: str, person: str, ui: str, what: str) -> None:
    """One of the bot's own pages: the same texts as the site and Telegram, so a number is written in one place."""
    if what in TEXT:
        _speaks(person, what, picked=True)
        _welcome(pid, to, what)
    elif what == "start":
        _welcome(pid, to, ui)
    elif what == "language":
        client.offer(pid, to, "🌍", [(f"l:{k}", name) for k, name in NAMES.items()])
    elif what in ("help", "privacy"):
        _send(pid, to, TEXT[ui][what])
    else:
        _send(pid, to, _plain(telegram.INFO[what][0](ui)))


def _pressed(pid: str, to: str, person: str, ui: str, pressed: str) -> None:
    """A press on one of our buttons."""
    from . import store
    m = re.fullmatch(r"([aflm]):([a-z]+)(?::(C-[0-9a-f]{8,16}))?", pressed)
    if not m or not security.allowed(f"wacb:{person}", "default")[0]:
        return
    kind, what, check_id = m.groups()
    if kind == "l" and what in TEXT or kind == "m" and what in ("paid", "privacy"):
        _open(pid, to, person, ui, what)
        return
    row = store.get_check(check_id) if check_id else None
    lang = row["language"] if row and row.get("language") in TEXT else ui
    said = telegram.TEXT[lang]
    if kind == "a" and what == "money":  # the official steps go out even when the saved check is gone
        _open(pid, to, person, lang, "paid")
    elif kind == "f" and what in ("right", "wrong"):
        if what == "wrong" and row and not row.get("test"):
            store.add_flag(check_id, "", "via WhatsApp: the person says this answer is wrong")
        _send(pid, to, said["to_analyst"] if what == "wrong" else said["noted"])


# ----------------------------------------------------------------------------------------------- who, seen, threads
def who(wa_id: str) -> str:
    """A one-way code for counting requests and tying replies to a check. In memory only; the number itself is never kept."""
    return hashlib.sha256(f"{config.SECRET}|wa|{wa_id}".encode()).hexdigest()[:20]


_seen: dict[str, float] = {}
_seen_lock = threading.Lock()
_threads: dict[tuple[str, str], tuple[float, str, str, str]] = {}  # (person, id of one of our messages) -> (when, the message checked, sender so far, check id)
_asking: dict[str, tuple[float, str, str, str]] = {}  # person -> the same four, while our last words to them were a question


def first_time(message_id: str) -> bool:
    """Meta sends a message again when it did not get a quick answer. The same message id is answered once."""
    shared = kv.incr(f"wa:mid:{message_id}", SEEN_SECONDS)
    if shared is not None:
        return shared == 1
    now = time.monotonic()
    with _seen_lock:
        for old in [k for k, t in _seen.items() if now - t > SEEN_SECONDS]:
            _seen.pop(old, None)
        if message_id in _seen:
            return False
        _seen[message_id] = now
    return True


def _remember(person: str, message_ids: list, held: str, sender: str, check_id: str = "", asked: bool = False) -> None:
    now = time.monotonic()
    for stale in [k for k, v in _threads.items() if now - v[0] > THREAD_SECONDS]:
        _threads.pop(stale, None)
    for mid in message_ids:
        if mid:
            _threads[(person, mid)] = (now, held, sender, check_id)
    _asking.pop(person, None)
    if asked:
        _asking[person] = (now, held, sender, check_id)


# --------------------------------------------------------------------------------------------------------- the checks
def _send(pid: str, to: str, text: str) -> str | None:
    return client.send(pid, to, text)


def _check(mid: str, pid: str, to: str, person: str, ui: str, text: str, media_ids: list[str], sender: str = "", follows: str = "", context: dict | None = None) -> None:
    picked = _language(person)[1]  # the language they picked wins over the language of the message
    lang = ui if picked or not text else ("fr" if agents._guess_lang(text) == "fr" else ui)
    client.typing(pid, mid)
    started = time.monotonic()
    try:
        images = [m for m in (client.media(i) for i in media_ids[:agents.MAX_SHOTS]) if m]
        if media_ids and not images and not text:
            _send(pid, to, TEXT[lang]["error"])
            return
        card = agents.run_check(text, images=images, sender=sender, echo=False, follows=follows, context=context, language=ui if picked else "",
                                test=testers.active(f"wa:{person}"))
        if "verdict" not in card:
            _send(pid, to, _clean(card.get("error", TEXT[lang]["error"])))
            return
        seconds, asks, buttons = time.monotonic() - started, False, []
        if card["verdict"] in ("cant_tell", "suspicious") and text and (card.get("questions") or card.get("ask_sender")):
            lang_ = card.get("language") if card.get("language") in TEXT else ui
            asked = ([claims.GENERAL["sender"][1 if lang_ == "fr" else 0]] if card.get("ask_sender") else []) + card.get("questions", [])
            answer, asks = "\n".join([render(card, ui, seconds), "", TEXT[lang_]["ask"]] + [f"❓ {_clean(q)}" for q in asked[:3]] + ["", TEXT[lang_]["reply"]]), True  # no buttons here: the question waits for words
        else:
            answer, buttons = _answer(card, ui, seconds)
        sent = client.offer(pid, to, answer, buttons) if buttons else _send(pid, to, answer)  # one message for one check
        if text:
            _remember(person, [sent], text, sender, card.get("check_id", ""), asked=asks)
    except Exception:
        traceback.print_exc()
        _send(pid, to, TEXT[lang]["error"])


def _chat(pid: str, to: str, lang: str, text: str, waiting: bool = False) -> None:
    body = _clean(assistant.reply(text, lang))
    if not body:
        _welcome(pid, to, lang)
        return
    _send(pid, to, body + (f"\n\n_{TEXT[lang]['waiting_hint']}_" if waiting else ""))


def handle(payload: dict) -> None:
    """One webhook delivery. A failure is logged and never raised: Meta would only send the same delivery again."""
    try:
        _handle(payload)
    except Exception:
        traceback.print_exc()


def _handle(payload: dict) -> None:
    if payload.get("object") != "whatsapp_business_account":
        return
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            if change.get("field") != "messages":
                continue
            pid = (value.get("metadata") or {}).get("phone_number_id", "")
            # one line per delivery, so the logs show whether Meta reaches us; never a number or a word of the message
            print(f"whatsapp delivery: {len(value.get('messages') or [])} message(s), {len(value.get('statuses') or [])} status(es)", file=sys.stderr, flush=True)
            for s in value.get("statuses") or []:
                if s.get("status") == "failed":  # Meta accepted the message and could not deliver it: say why, never to whom
                    print("whatsapp not delivered: " + "; ".join(f"{e.get('code')} {e.get('title', '')}" for e in s.get("errors") or []), file=sys.stderr, flush=True)
            for msg in value.get("messages") or []:  # "statuses" (sent, delivered, read) carry no message and are ignored
                sender = msg.get("from") or msg.get("from_user_id")  # no number when the person uses a username
                if pid and sender and msg.get("id") and first_time(msg["id"]):
                    _on_message(pid, {**msg, "from": sender})


def _hear(pid: str, to: str, ui: str, msg: dict, media_id: str, caption: str) -> None:
    """Turn a voice note into words, show them, then treat them exactly like a message that was typed or forwarded."""
    raw = client.download(media_id, speech.MAX_BYTES)
    if raw is None:
        _send(pid, to, heard.TEXT[ui]["big"])
        return
    result = speech.transcribe(raw)
    _send(pid, to, _clean(heard.words(result, ui, speech.MAX_SECONDS)))
    if not result["text"]:
        return
    said = "\n".join(x for x in (caption, result["text"]) if x)[:4000]
    _on_message(pid, {"from": msg["from"], "id": msg["id"], "context": msg.get("context"), "type": "text", "text": {"body": said}, "spoken": True})


def _on_message(pid: str, msg: dict) -> None:
    to = str(msg["from"])
    person = who(to)
    kind = msg.get("type")
    ui, picked = _language(person)
    if kind == "interactive":
        _pressed(pid, to, person, ui, str(((msg.get("interactive") or {}).get("button_reply") or {}).get("id", "")))
        return
    if kind == "document":  # a photo or a recording sent "as a file"
        mime = str((msg.get("document") or {}).get("mime_type", "")).split("/")[0]
        if mime in ("image", "audio", "video"):
            msg, kind = {**msg, "type": mime, mime: msg["document"]}, mime
    if kind in ("audio", "video"):  # a video is heard, not watched
        sound = msg.get(kind) or {}
        ok, wait = security.allowed(f"wa:{person}", "speech")
        if not ok:
            _send(pid, to, TEXT[ui]["busy"].format(s=wait))
        elif sound.get("id"):
            threading.Thread(target=_hear, args=(pid, to, ui, msg, sound["id"], (sound.get("caption") or "").strip()), daemon=True).start()
        return
    if kind == "text":
        text = ((msg.get("text") or {}).get("body") or "")[:4000]
        media = []
    elif kind == "image":
        text = ((msg.get("image") or {}).get("caption") or "")[:4000]
        media = [(msg.get("image") or {}).get("id")]
    elif kind in ("reaction", "system", "ephemeral", "request_welcome"):
        return
    else:
        _send(pid, to, TEXT[ui]["unsupported"])
        return
    media = [m for m in media if m]
    if kind == "image" and not media:
        _send(pid, to, TEXT[ui]["unsupported"])
        return
    text = text.strip()
    if not text and not media:
        _welcome(pid, to, ui)
        return
    switched = testers.command(f"wa:{person}", text)
    if switched:
        _send(pid, to, testers.TEXT[ui][switched])
        return
    what, word_lang = asked_for(text) if not media else ("", "")
    said = word_lang or _known_words(text)
    if said and not picked:
        ui = said
    if what:
        _speaks(person, ui)
        if security.allowed(f"wachat:{person}", "default")[0]:
            _open(pid, to, person, ui, what)
        return
    replied_to = (msg.get("context") or {}).get("id")
    waiting = _threads.get((person, replied_to)) if replied_to else None
    if waiting and time.monotonic() - waiting[0] >= THREAD_SECONDS:
        _threads.pop((person, replied_to), None)
        waiting = None
    forwarded = bool((msg.get("context") or {}).get("forwarded") or (msg.get("context") or {}).get("frequently_forwarded"))
    follow = telegram.follow_up_kind(text, waiting[2]) if waiting and not media and not forwarded else None
    new = telegram.wants_check({"photo": True} if media else ({"forward_origin": True} if forwarded else {}), text) if follow is None else False
    asking = _asking.pop(person, None)  # whatever they send now, our question has had its turn
    if follow is None and not replied_to and not media and not forwarded:
        follow = telegram.answers_unprompted(asking, text, new)
        waiting = asking if follow else waiting
    if said and (person not in _langs or not (media or forwarded or new)):
        _speaks(person, said)  # their own words; a message they pass on says little about them
    if follow in ("sender", "answer"):
        _, held, known, check_id = waiting
        if follow == "sender":
            args = (pid, to, person, ui, held, [], text, check_id)
        else:
            # the reply is tied to the questions it answers, never pasted onto the message as if the message said it
            args = (pid, to, person, ui, held, [], known, check_id, {"answers": claims.from_reply(held, text)})
    elif follow == "new" or new:
        args = (pid, to, person, ui, text, media, "", "", heard.CONTEXT if msg.get("spoken") else None)
    else:
        ok, _ = security.allowed(f"wachat:{person}", "default")
        if ok:
            threading.Thread(target=_chat, args=(pid, to, ui, text, bool(waiting)), daemon=True).start()
        return
    ok, wait = security.allowed(f"wa:{person}", "check")  # per person, since every delivery comes from Meta's own addresses
    if not ok:
        _send(pid, to, TEXT[ui]["busy"].format(s=wait))
        return
    threading.Thread(target=_check, args=(msg["id"], *args), daemon=True).start()
