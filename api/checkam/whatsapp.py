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

from . import agents, assistant, claims, config, heard, kv, security, telegram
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
    """The only place that talks to Meta. Tests replace `whatsapp.client` with an object that has the same two methods."""

    def __init__(self):
        self._http = httpx.Client(timeout=30)

    def _auth(self) -> dict:
        return {"Authorization": f"Bearer {token()}"}

    def send(self, phone_number_id: str, to: str, text: str) -> str | None:
        """Send one text message; returns the id Meta gave it (a later reply names it), or None."""
        try:
            r = self._http.post(f"{GRAPH}/{phone_number_id}/messages", headers=self._auth(),
                                json={"messaging_product": "whatsapp", **address(to), "type": "text", "text": {"body": text[:4000], "preview_url": False}})
            out = r.json()
        except (httpx.HTTPError, ValueError):
            print("whatsapp send: no answer", file=sys.stderr, flush=True)
            return None
        if r.status_code >= 400:
            print(f"whatsapp send refused: {r.status_code} {(out.get('error') or {}).get('message', '')}", file=sys.stderr, flush=True)  # never the number
            return None
        return ((out.get("messages") or [{}])[0]).get("id")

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
    "en": {"start": "Hi, I'm *CheckAm* 🛡️\n\nForward me anything that feels off (a message, a job or scholarship offer, a prize, a seller, a romance, a threat), or send a screenshot or a voice note. "
                    "I compare it with real scam reports and official messages, then tell you what it is, why, and what to do. There is no sign-up and I do not keep your number.\n\n"
                    "Try it: forward the last suspicious message you got. Send *privacy* to see how I treat your data.",
           "busy": "Too many checks from this chat. Try again in {s} s.", "error": "The check failed. Please try again in a minute.",
           "ask": "To decide, I need to know:", "reply": "Reply to this message in your own words and I'll check again with your answer.",
           "who": "Who sent it? Reply to this message with the name or number shown at the top of the message on your phone.",
           "unsupported": "I can read text, links, screenshots, photos and voice notes, but not this kind of file. Type or paste what it says, or send a screenshot of it, and I will check it.",
           "waiting_hint": "(I am still waiting for the sender, or what the message asks, if you want me to look at it again.)",
           "signed": "🔏 Signed answer", "privacy": "*Your privacy*\nI never keep your own phone number. Numbers in the messages you send are replaced by codes before anything is saved. "
                                                "If a message is judged a scam, the number it asks you to call or pay is also kept encrypted so fraud teams can act on it; only the administrator can open it, "
                                                "for a written reason that is logged. Codes and PINs you type are removed, and screenshots and voice notes are never stored. To read or hear one, it is sent as it is to an AI service. "
                                                "I do not publish or sell messages. To have a check removed, write to groundtruth.cm@gmail.com with its signed link."},
    "fr": {"start": "Bonjour, je suis *CheckAm* 🛡️\n\nTransférez-moi tout ce qui vous paraît louche (message, offre d'emploi ou de bourse, gain, vendeur, relation, menace), ou envoyez une capture d'écran ou un message vocal. "
                    "Je le compare à de vrais signalements et de vrais messages officiels, puis je vous dis ce que c'est, pourquoi, et quoi faire. Aucune inscription, et je ne garde pas votre numéro.\n\n"
                    "Essayez : transférez le dernier message suspect que vous avez reçu. Envoyez *confidentialité* pour voir comment je traite vos données.",
           "busy": "Trop de vérifications depuis cette conversation. Réessayez dans {s} s.", "error": "La vérification a échoué. Réessayez dans une minute.",
           "ask": "Pour trancher, j'ai besoin de savoir :", "reply": "Répondez à ce message avec vos mots et je vérifie à nouveau avec votre réponse.",
           "who": "Qui l'a envoyé ? Répondez à ce message avec le nom ou le numéro affiché en haut du message sur votre téléphone.",
           "unsupported": "Je lis les textes, les liens, les captures, les photos et les messages vocaux, mais pas ce type de fichier. Écrivez ou collez ce qu'il dit, ou envoyez-en une capture, et je vérifie.",
           "waiting_hint": "(J'attends toujours l'expéditeur, ou ce que le message demande, si vous voulez que je le regarde à nouveau.)",
           "signed": "🔏 Réponse signée", "privacy": "*Votre vie privée*\nJe ne garde jamais votre propre numéro. Les numéros des messages que vous envoyez sont remplacés par des codes avant toute sauvegarde. "
                                                  "Si un message est jugé arnaque, le numéro qu'il demande d'appeler ou de payer est aussi conservé chiffré pour que les équipes anti-fraude puissent agir ; "
                                                  "seul l'administrateur peut l'ouvrir, pour une raison écrite et enregistrée. Les codes et PIN que vous tapez sont supprimés, et les captures et messages vocaux ne sont jamais conservés. Pour les lire ou les écouter, ils sont envoyés tels quels à un service d'IA. "
                                                  "Je ne publie ni ne vends aucun message. Pour faire supprimer une vérification, écrivez à groundtruth.cm@gmail.com avec son lien signé."},
}
USER_ID = re.compile(r"[A-Z]{2}\.(?:ENT\.)?[A-Za-z0-9]{1,128}")
HELP = re.compile(r"(?i)^\W*(/?start|/?help|aide|menu|/?aide)\W*$")
PRIVACY = re.compile(r"(?i)^\W*/?(privacy|confidentialit[ée]|vie priv[ée]e)\W*$")


def _clean(s: str) -> str:
    """WhatsApp reads * and _ as formatting: remove them from text we did not write, so a reason cannot break the layout."""
    return re.sub(r"[*_~`]", "", html.unescape(str(s or ""))).strip()


def render(card: dict, ui: str, seconds: float | None = None) -> str:
    lang = card.get("language") if card.get("language") in TEXT else ui
    t, tg = TEXT[lang], telegram.TEXT[lang]
    label = telegram.LABEL[lang]["quiet"] if card.get("quiet") else telegram.LABEL[lang].get(card["verdict"], card["verdict"])
    out = [f"*{label}*  · {telegram.EVIDENCE[lang].get(card.get('evidence_level', 'limited'), '')}", f"*{_clean(card.get('headline', ''))}*"]
    if card.get("explain"):
        out.append(_clean(card["explain"]))
    out += [f"ℹ️ {_clean(card[k])}" for k in ("qr_note", "image_note") if card.get(k)]
    if card.get("why"):
        out += ["", f"*{tg['why']}*"] + [f"• {_clean(w['text'])}" for w in card["why"][:3]]
    if card.get("do_now"):
        out += ["", f"*{tg['do']}*"] + [f"✅ {_clean(d)}" for d in card["do_now"][:3]]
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
    lang = ui if not text else ("fr" if agents._guess_lang(text) == "fr" else ui)
    client.typing(pid, mid)
    started = time.monotonic()
    try:
        images = [m for m in (client.media(i) for i in media_ids[:agents.MAX_SHOTS]) if m]
        if media_ids and not images and not text:
            _send(pid, to, TEXT[lang]["error"])
            return
        card = agents.run_check(text, images=images, sender=sender, echo=False, follows=follows, context=context)
        if "verdict" not in card:
            _send(pid, to, _clean(card.get("error", TEXT[lang]["error"])))
            return
        answer, asks = render(card, ui, time.monotonic() - started), False
        if card["verdict"] in ("cant_tell", "suspicious") and text and (card.get("questions") or card.get("ask_sender")):
            lang_ = card.get("language") if card.get("language") in TEXT else ui
            asked = ([claims.GENERAL["sender"][1 if lang_ == "fr" else 0]] if card.get("ask_sender") else []) + card.get("questions", [])
            answer, asks = "\n".join([answer, "", TEXT[lang_]["ask"]] + [f"❓ {_clean(q)}" for q in asked[:3]] + ["", TEXT[lang_]["reply"]]), True
        sent = _send(pid, to, answer)  # one message for one check
        if text:
            _remember(person, [sent], text, sender, card.get("check_id", ""), asked=asks)
    except Exception:
        traceback.print_exc()
        _send(pid, to, TEXT[lang]["error"])


def _chat(pid: str, to: str, ui: str, text: str, waiting: bool = False) -> None:
    lang = "fr" if agents._guess_lang(text) == "fr" else ui
    body = _clean(assistant.reply(text, lang) or TEXT[lang]["start"])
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
            for msg in value.get("messages") or []:  # "statuses" (sent, delivered, read) carry no message and are ignored
                sender = msg.get("from") or msg.get("from_user_id")  # no number when the person uses a username
                if pid and sender and msg.get("id") and first_time(msg["id"]):
                    _on_message(pid, {**msg, "from": sender})


def _hear(pid: str, to: str, msg: dict, media_id: str, caption: str) -> None:
    """Turn a voice note into words, show them, then treat them exactly like a message that was typed or forwarded."""
    raw = client.download(media_id, speech.MAX_BYTES)
    if raw is None:
        _send(pid, to, heard.TEXT["en"]["big"] + "\n\n" + heard.TEXT["fr"]["big"])
        return
    result = speech.transcribe(raw)
    if not result["text"]:  # nothing was heard, so the person's language is not known yet
        _send(pid, to, "\n\n".join(heard.words(result, ui, speech.MAX_SECONDS) for ui in ("en", "fr")))
        return
    _send(pid, to, _clean(heard.words(result, "en", speech.MAX_SECONDS)))
    said = "\n".join(x for x in (caption, result["text"]) if x)[:4000]
    _on_message(pid, {"from": msg["from"], "id": msg["id"], "context": msg.get("context"), "type": "text", "text": {"body": said}, "spoken": True})


def _on_message(pid: str, msg: dict) -> None:
    to = str(msg["from"])
    person = who(to)
    kind = msg.get("type")
    ui = "en"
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
            threading.Thread(target=_hear, args=(pid, to, msg, sound["id"], (sound.get("caption") or "").strip()), daemon=True).start()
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
        _send(pid, to, TEXT[ui]["unsupported"] + "\n\n" + TEXT["fr"]["unsupported"])
        return
    media = [m for m in media if m]
    if kind == "image" and not media:
        _send(pid, to, TEXT[ui]["unsupported"])
        return
    if text and agents._guess_lang(text) == "fr":
        ui = "fr"
    text = text.strip()
    if not text and not media:
        _send(pid, to, TEXT[ui]["start"])
        return
    if (HELP.match(text) or PRIVACY.match(text)) and not media:
        ui = "fr" if re.search(r"(?i)aide|confidentialit|vie priv", text) else ui  # a French keyword is answered in French
        _send(pid, to, TEXT[ui]["privacy" if PRIVACY.match(text) else "start"])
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
    if follow in ("sender", "answer"):
        _, held, known, check_id = waiting
        if follow == "sender":
            args = (pid, to, person, ui, held, [], text, check_id)
        else:
            more = f"{held}\n\n{telegram.TEXT['fr' if agents._guess_lang(held) == 'fr' else ui]['more']} {text})"
            args = (pid, to, person, ui, more, [], known, check_id)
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
