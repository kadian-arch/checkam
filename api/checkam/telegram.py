"""Telegram bot: forward a message or a screenshot and get the same verdict as the app; talk to it and it
answers like a person would. Webhook mode, so it runs inside the API process on Render with no extra worker.

The bot says what the website says. Short shared names (the radar title, the page names) are read from the site's own
i18n files when they are there, with the copies below as a fallback; api/tests/test_telegram_in_step.py fails when a copy
drifts. The bot's Telegram profile (descriptions and command menu) is built from PROFILE and COMMANDS below by
api/scripts/telegram_profile.py, so it cannot drift from /help either."""
import functools
import html
import json
import re
import sys
import threading
import time
import traceback
from urllib.parse import quote

import httpx

from . import agents, assistant, claims, config, heard, kv, security, testers
from .adapters import pictures, speech
from .wording import typeset_fr

TOKEN = config.env("TELEGRAM_BOT_TOKEN")
SECRET = config.env("TELEGRAM_WEBHOOK_SECRET")
API = f"https://api.telegram.org/bot{TOKEN}"
_client = httpx.Client(timeout=30)
SITE = config.env("CHECKAM_PUBLIC_URL", "https://checkam.me").rstrip("/")

# Semantic Versioning (semver.org) for what the bot shows and offers. Telegram keeps no version for a bot, so this one is
# ours: MAJOR when a command is removed or renamed, MINOR when a command or section is added, PATCH for wording only. Raise it
# whenever PROFILE, TEXT or COMMANDS change, then run api/scripts/telegram_profile.py. It shows in /about and at the end of
# the bot's description, so anyone can see which version is live.
PROFILE_VERSION = "1.0.1"

# the site's pages the bot sends people to; every path must be one of app.PUBLIC_PAGES (the test checks it)
PAGE = {"home": SITE, "pay": f"{SITE}/pay", "call": f"{SITE}/call", "paid": f"{SITE}/paid", "library": f"{SITE}/library",
        "privacy": f"{SITE}/privacy", "alerts": f"{SITE}/#alerts"}

LABEL = {
    "en": {"scam": "🔴 SCAM", "suspicious": "🟠 BE CAREFUL", "looks_genuine": "🟢 LOOKS GENUINE", "cant_tell": "⚪ NEED MORE DETAILS", "quiet": "⚪ NOTHING TO CHECK YET"},
    "fr": {"scam": "🔴 ARNAQUE", "suspicious": "🟠 PRUDENCE", "looks_genuine": "🟢 SEMBLE AUTHENTIQUE", "cant_tell": "⚪ IL FAUT PLUS DE DÉTAILS", "quiet": "⚪ RIEN À VÉRIFIER POUR L'INSTANT"},
}
EVIDENCE = {
    "en": {"strong": "strong evidence", "positive": "positive signs", "limited": "limited evidence, confirm at the source", "none": "not enough to judge", "quiet": "nothing risky in it"},
    "fr": {"strong": "preuves solides", "positive": "signes positifs", "limited": "preuves limitées, confirmez à la source", "none": "pas assez d'éléments", "quiet": "rien de risqué dedans"},
}

# The bot's commands, in the order /help and the Telegram menu show them. (command, English, French)
COMMANDS = [
    ("check", "Check a message (in a group, reply to it)", "Vérifier un message (en groupe, répondez-y)"),
    ("pay", "Before you pay", "Avant de payer"),
    ("call", "I am on a call", "Je suis au téléphone"),
    ("paid", "I already paid or gave a code", "J'ai déjà payé ou donné un code"),
    ("alerts", "Live scam alerts", "Alertes d'arnaque en direct"),
    ("radar", "Going round this week", "Ce qui circule cette semaine"),
    ("library", "Scam library", "Bibliothèque des arnaques"),
    ("alertme", "Get new alerts in this chat", "Recevoir les nouvelles alertes ici"),
    ("stopalerts", "Stop the alerts", "Arrêter les alertes"),
    ("language", "English or French", "Français ou anglais"),
    ("privacy", "How I treat your data", "Comment je traite vos données"),
    ("about", "What CheckAm is", "Ce qu'est CheckAm"),
    ("help", "What I can do", "Ce que je sais faire"),
]

# What Telegram shows before /start (long) and on the bot's profile (short). Set with api/scripts/telegram_profile.py.
PROFILE = {
    "en": {"name": "CheckAm",
           "short": "Fraud intelligence for Cameroon. Send a message, link, number or screenshot. I tell you what to do.",
           "long": "CheckAm checks fraud for everyone in Cameroon. Forward a message, a link or a phone number, send a screenshot, or write what happened on a call. "
                   "I compare it with real scam reports, public alerts and genuine MTN and Orange messages. Then I tell you what it is, why and what to do.\n\n"
                   "About to pay? /pay. On a call? /call. Already paid? /paid.\n"
                   "No sign-up. English and French. Your number is never kept.\n\nVersion {version}"},
    "fr": {"name": "CheckAm",
           "short": "L'intelligence antifraude du Cameroun. Envoyez un message, un lien, un numéro ou une capture.",
           "long": "CheckAm vérifie les fraudes pour tout le Cameroun. Transférez un message, un lien ou un numéro, envoyez une capture, ou écrivez ce qui s'est passé lors d'un appel. "
                   "Je le compare à de vrais signalements, aux alertes publiques et à de vrais messages de MTN et d'Orange. Puis je vous dis ce que c'est, pourquoi et quoi faire.\n\n"
                   "Vous allez payer ? /pay. Au téléphone ? /call. Déjà payé ? /paid.\n"
                   "Sans inscription. Français et anglais. Votre numéro n'est jamais conservé.\n\nVersion {version}"},
}

TEXT = {
    "en": {"start": "<b>CheckAm</b> 🛡️ Before you send, CheckAm.\n\n"
                    "Got a message you are not sure about? I check it and tell you if it is real or a scam, before you pay.\n\n"
                    "<b>Send me any of these</b>\n💬 the message, a link or a phone number\n📷 a screenshot or a photo\n🎙️ a voice note\n"
                    "📝 or write what happened on a call or in person\n\n"
                    "<b>You get back</b>\n✅ a clear answer\n✅ the reasons\n✅ what to do now\n\n"
                    "About to pay someone? /pay\nOn a suspicious call? /call\nAlready paid or gave a code? /paid\n\n"
                    "<i>No sign-up. Your number is never kept.</i>",
           "wait": "🔎 Checking…", "busy": "Too many checks from this chat. Try again in {s} s.",
           "why": "Why", "do": "What to do", "dont": "Don't", "error": "The check failed. Please try again in a minute.",
           "web": "🔏 Signed answer", "warn": "📣 Warn a friend",
           "who": "Who sent it? Reply with the name or number shown at the top of the message on your phone, and I'll check again.",
           "ask": "To decide, I need to know:", "reply": "Just reply here in your own words and I'll check again with your answer.",
           "seconds": "checked in {s} s", "more": "(What I can add:", "unsupported": "I can read text, links, screenshots, photos and voice notes, but not this kind of file. Type or paste what it says, or send a screenshot of it, and I will check it.", "again": "Seen before: same answer as {n} earlier check(s)",
           "stage": {"Intake": "📖 Reading your message", "Planner": "🧭 Choosing what to check", "Investigator": "🔍 Checking it against known scams",
                     "Critic": "⚖️ Weighing the evidence", "Reporter": "✍️ Writing your answer"},
           "after_title": "What to do now, since you already {did}", "thanks": "Thank you. The CheckAm team will look at this.", "gone": "I no longer have that check.",
           "did": {"money": "sent money", "code": "gave a code", "documents": "sent your ID", "clicked": "opened the link", "installed": "installed an app"},
           "paid": "💸 I paid", "gavecode": "🔑 I gave a code", "sentid": "🪪 I sent my ID", "right": "👍 Right answer", "wrong": "👎 Wrong answer",
           "help_intro": "<b>What I can do</b>\n• Forward me any message that feels off, send a link, a number, screenshots or a voice note, or write what happened. I tell you what it is, why and what to do.\n"
                         "• Under an answer, tell me what you already did (paid, gave a code) and I give you the steps for that.",
           "about": "<b>CheckAm</b>\nFraud intelligence for Cameroon. Send me a message, a link, a phone number or a screenshot, or tell me what happened on a call or in person. "
                    "I compare it with real scam reports, public alerts and genuine MTN and Orange messages. Then I tell you what it is, why and what to do.\n"
                    "No sign-up. English and French, and I understand Pidgin.\n\n"
                    "/pay before you pay someone\n/call during a suspicious call\n/paid if you already paid or gave a code\n/library the scams seen in Cameroon\n\n"
                    "Built on Stop Arnaque 237, an open dataset of real scams reported in Cameroon.\nWebsite: {home}\nOpen source: https://github.com/kadian-arch/checkam\nVersion {version}",
           "privacy": "<b>Your privacy</b>\nNo account, no name and no phone number are needed. I never know or keep your own number.\n"
                      "Numbers in a message become codes and PINs are removed before anything is saved. Screenshots and voice notes are not saved. To read or hear one, it is sent as it is to an AI service.\n"
                      "If the answer is scam or be careful, the number the message asks you to call or pay is kept encrypted so fraud teams can act on it. Only the administrator can open it, for a written reason that is logged.\n"
                      "{keep}\nIf you use /alertme, I keep this chat number until you send /stopalerts.\n"
                      "To see, correct or delete a check, write to groundtruth.cm@gmail.com with its signed link.\nAll the details: {link}",
           "keep_archive": "A record is kept for {keep} months. Then it moves to a compressed archive and is deleted after at most {years} years. Records are not published and not sold.",
           "keep_plain": "A record is kept for {keep} months, then it is counted into anonymous monthly totals and deleted. Records are not published and not sold.",
           "alerts_more": "All alerts and how to verify them:", "alerts_sub": "/alertme to get new alerts in this chat.",
           "radar_none": "Not enough checks this week to show a trend yet.",
           "pay_here": "Send me here who is asking, how much and why, or forward their message. Or use the form:",
           "call_here": "Type here in a few words what the caller is asking you to do, and I tell you if you should hang up. I do not listen to your call. I only read what you type.",
           "call_rule": "If they ask for a code, a PIN or money, hang up. Then call the company yourself on a number you already know.",
           "call_page": "The page made for calls:",
           "library_intro": "The scams in our data, grouped by how they work. Each card says how it starts, the red flags and what to do.",
           "library_seen": "{n} messages",
           "paid_bot": "Send me their message here and I check the number they used.",
           "lang_now": "Language: English. I will answer in English.", "lang_hint": "Use /language to switch to French.",
           "noted": "Thank you, noted.", "to_analyst": "Thank you. The CheckAm team will look at this answer.", "sent_steps": "✅ Steps sent below",
           "thanks_row": "✅ Thank you for your feedback", "waiting_hint": "(I am still waiting for the sender, or what the message asks, if you want me to look at it again.)",
           "m_lang": "🌍 Français", "unknown_cmd": "I do not know that command. /help shows what I can do.",
           # the site's own words, read live from web/src/i18n when it is there; these copies are the fallback and are tested
           "radar_title": "Going round this week", "radar_sub": "{n} scams caught in the last {days} days, by kind",
           "alerts_title": "Live scam alerts", "alerts_empty": "No alert published yet.", "nav_alerts": "Alerts",
           "nav_pay": "Before you pay", "nav_call": "I am on a call", "nav_paid": "I already paid", "nav_library": "Scam library", "privacy_title": "Privacy",
           "share_text": "I checked this message on CheckAm: {verdict}. Before you send, check it:", "share_receipt": "CheckAm checked this message: {verdict}. See the signed answer:",
           "paid_from_verdict": "All the steps: save the proof, report it, warn your family"},
    "fr": {"start": "<b>CheckAm</b> 🛡️ Avant d'envoyer de l'argent, CheckAm.\n\n"
                    "Vous avez reçu un message et vous avez un doute ? Je le vérifie et je vous dis s'il est vrai ou si c'est une arnaque, avant que vous ne payiez.\n\n"
                    "<b>Envoyez-moi</b>\n💬 le message, un lien ou un numéro\n📷 une capture d'écran ou une photo\n🎙️ un message vocal\n"
                    "📝 ou écrivez ce qui s'est passé lors d'un appel ou en personne\n\n"
                    "<b>Vous recevez</b>\n✅ une réponse claire\n✅ les raisons\n✅ quoi faire maintenant\n\n"
                    "Vous allez payer quelqu'un ? /pay\nUn appel suspect ? /call\nDéjà payé ou donné un code ? /paid\n\n"
                    "<i>Sans inscription. Votre numéro n'est jamais conservé.</i>",
           "wait": "🔎 Vérification…", "busy": "Trop de vérifications depuis ce chat. Réessayez dans {s} s.",
           "why": "Pourquoi", "do": "Que faire", "dont": "À ne pas faire", "error": "La vérification a échoué. Réessayez dans une minute.",
           "web": "🔏 Réponse signée", "warn": "📣 Prévenir un proche",
           "who": "Qui l'a envoyé ? Répondez avec le nom ou le numéro affiché en haut du message sur votre téléphone, et je vérifie à nouveau.",
           "ask": "Pour trancher, j'ai besoin de savoir :", "reply": "Répondez simplement ici avec vos mots et je vérifie à nouveau avec votre réponse.",
           "more": "(Ce que je peux ajouter :",
           "seconds": "vérifié en {s} s", "unsupported": "Je lis les textes, les liens, les captures, les photos et les messages vocaux, mais pas ce type de fichier. Écrivez ou collez ce qu'il dit, ou envoyez-en une capture, et je vérifie.", "again": "Déjà vu : même réponse que {n} vérification(s) précédente(s)",
           "stage": {"Intake": "📖 Lecture de votre message", "Planner": "🧭 Choix des vérifications", "Investigator": "🔍 Comparaison avec les arnaques connues",
                     "Critic": "⚖️ Pesée des preuves", "Reporter": "✍️ Rédaction de votre réponse"},
           "after_title": "Que faire maintenant, puisque vous avez déjà {did}", "thanks": "Merci. L'équipe CheckAm va regarder cela.", "gone": "Je n'ai plus cette vérification.",
           "did": {"money": "envoyé de l'argent", "code": "donné un code", "documents": "envoyé votre pièce d'identité", "clicked": "ouvert le lien", "installed": "installé une application"},
           "paid": "💸 J'ai envoyé de l'argent", "gavecode": "🔑 J'ai donné un code", "sentid": "🪪 J'ai envoyé ma CNI", "right": "👍 Bonne réponse", "wrong": "👎 Mauvaise réponse",
           "help_intro": "<b>Ce que je sais faire</b>\n• Transférez-moi tout message qui vous paraît louche, envoyez un lien, un numéro, des captures d'écran ou un message vocal, ou écrivez ce qui s'est passé. Je vous dis ce que c'est, pourquoi et quoi faire.\n"
                         "• Sous une réponse, dites-moi ce que vous avez déjà fait (payé, donné un code) et je vous donne les étapes pour ce cas.",
           "about": "<b>CheckAm</b>\nL'intelligence antifraude du Cameroun. Envoyez-moi un message, un lien, un numéro de téléphone ou une capture d'écran, ou racontez ce qui s'est passé lors d'un appel ou en personne. "
                    "Je le compare à de vrais signalements, aux alertes publiques et à de vrais messages de MTN et d'Orange. Puis je vous dis ce que c'est, pourquoi et quoi faire.\n"
                    "Sans inscription. Français et anglais, et je comprends le pidgin.\n\n"
                    "/pay avant de payer quelqu'un\n/call pendant un appel suspect\n/paid si vous avez déjà payé ou donné un code\n/library les arnaques vues au Cameroun\n\n"
                    "Construit sur Stop Arnaque 237, un jeu de données ouvert de vraies arnaques signalées au Cameroun.\nSite : {home}\nCode source ouvert : https://github.com/kadian-arch/checkam\nVersion {version}",
           "privacy": "<b>Votre vie privée</b>\nAucun compte, aucun nom et aucun numéro de téléphone ne sont nécessaires. Je ne connais ni ne garde jamais votre propre numéro.\n"
                      "Les numéros d'un message sont remplacés par des codes et les codes secrets sont supprimés avant toute sauvegarde. Les captures et les messages vocaux ne sont pas conservés. Pour les lire ou les écouter, ils sont envoyés tels quels à un service d'IA.\n"
                      "Si la réponse est arnaque ou prudence, le numéro que le message demande d'appeler ou de payer est conservé chiffré pour que les équipes anti-fraude puissent agir. Seul l'administrateur peut l'ouvrir, pour une raison écrite et enregistrée.\n"
                      "{keep}\nSi vous utilisez /alertme, je garde le numéro de cette discussion jusqu'à ce que vous envoyiez /stopalerts.\n"
                      "Pour voir, corriger ou supprimer une vérification, écrivez à groundtruth.cm@gmail.com avec son lien signé.\nTous les détails : {link}",
           "keep_archive": "Un enregistrement est conservé {keep} mois. Ensuite, il passe dans une archive compressée et il est supprimé au plus tard après {years} ans. Les enregistrements ne sont ni publiés ni vendus.",
           "keep_plain": "Un enregistrement est conservé {keep} mois, puis il est compté dans des totaux mensuels anonymes et supprimé. Les enregistrements ne sont ni publiés ni vendus.",
           "alerts_more": "Toutes les alertes et comment les vérifier :", "alerts_sub": "/alertme pour recevoir les nouvelles alertes ici.",
           "radar_none": "Pas assez de vérifications cette semaine pour montrer une tendance.",
           "pay_here": "Envoyez-moi ici qui demande, combien et pourquoi, ou transférez son message. Ou utilisez le formulaire :",
           "call_here": "Écrivez ici en quelques mots ce que l'appelant vous demande de faire, et je vous dis s'il faut raccrocher. Je n'écoute pas votre appel. Je lis seulement ce que vous écrivez.",
           "call_rule": "S'il demande un code, un code secret ou de l'argent, raccrochez. Puis appelez vous-même l'entreprise sur un numéro que vous connaissez déjà.",
           "call_page": "La page faite pour les appels :",
           "library_intro": "Les arnaques de nos données, regroupées selon leur fonctionnement. Chaque fiche dit comment ça commence, les signaux d'alerte et quoi faire.",
           "library_seen": "{n} messages",
           "paid_bot": "Envoyez-moi leur message ici et je vérifie le numéro utilisé.",
           "lang_now": "Langue : français. Je répondrai en français.", "lang_hint": "Utilisez /language pour passer à l'anglais.",
           "noted": "Merci, c'est noté.", "to_analyst": "Merci. L'équipe CheckAm va regarder cette réponse.", "sent_steps": "✅ Étapes envoyées ci-dessous",
           "thanks_row": "✅ Merci pour votre retour", "waiting_hint": "(J'attends toujours l'expéditeur, ou ce que le message demande, si vous voulez que je le regarde à nouveau.)",
           "m_lang": "🌍 English", "unknown_cmd": "Je ne connais pas cette commande. /help montre ce que je sais faire.",
           "radar_title": "Ce qui circule cette semaine", "radar_sub": "{n} arnaques repérées ces {days} derniers jours, par type",
           "alerts_title": "Alertes d'arnaque en direct", "alerts_empty": "Aucune alerte publiée pour l'instant.", "nav_alerts": "Alertes",
           "nav_pay": "Avant de payer", "nav_call": "Je suis au téléphone", "nav_paid": "J'ai déjà payé", "nav_library": "Bibliothèque des arnaques", "privacy_title": "Confidentialité",
           "share_text": "J'ai vérifié ce message sur CheckAm : {verdict}. Avant d'envoyer de l'argent, vérifiez :", "share_receipt": "CheckAm a vérifié ce message : {verdict}. Voir la réponse signée :",
           "paid_from_verdict": "Toutes les étapes : garder les preuves, porter plainte, prévenir vos proches"},
}
# the keys above that are the site's own words: read live from the site, and kept equal to it by the test
SITE_KEYS = ("radar_title", "radar_sub", "alerts_title", "alerts_empty", "nav_alerts", "nav_pay", "nav_call", "nav_paid", "nav_library",
             "privacy_title", "share_text", "share_receipt", "paid_from_verdict")

ALERTME = {
    "en": {"on": "Done. I will message you when CheckAm publishes a new public alert. I keep only this chat and your language, nothing else. /stopalerts turns it off.",
           "off": "Done. I will not send you alerts any more, and I have deleted this chat from the list.", "none": "You were not on the alert list.",
           "push": "📣 <b>New public alert</b>\n{title}\n\nRead it and see how to verify it: {link}\n\n/stopalerts to stop these messages."},
    "fr": {"on": "C'est fait. Je vous écrirai quand CheckAm publie une nouvelle alerte publique. Je ne garde que cette conversation et votre langue. /stopalerts l'arrête.",
           "off": "C'est fait. Je ne vous enverrai plus d'alertes et j'ai retiré cette conversation de la liste.", "none": "Vous n'étiez pas sur la liste des alertes.",
           "push": "📣 <b>Nouvelle alerte publique</b>\n{title}\n\nLisez-la et voyez comment la vérifier : {link}\n\n/stopalerts pour arrêter ces messages."},
}


def _typeset_tree(x):
    """French typography for every French string the bot holds: a non-breaking space before : ; ? ! and inside « »."""
    if isinstance(x, dict):
        return {k: _typeset_tree(v) for k, v in x.items()}
    return typeset_fr(x) if isinstance(x, str) else x


for _table in (TEXT, ALERTME, PROFILE, LABEL, EVIDENCE):
    _table["fr"] = _typeset_tree(_table["fr"])
COMMANDS = [(c, en, typeset_fr(fr)) for c, en, fr in COMMANDS]

# a message worth checking carries something that can cost money: a link, a number, an amount, a code, a demand
SIGNALS = re.compile(r"(?i)https?://|www\.|\b[a-z0-9-]+\.(com|cm|net|org|me|xyz|top|online|site|link|info|app)\b|[*#]\d{2,4}|\b[26]\d{8}\b|\d[\d .,]*\s*(f|fcfa|xaf|frs?|francs?)\b|"
                     r"\b(pin|otp|code|momo|mobile money|orange money|transf|envoy|send|pay|pai|gagn|won|prize|visa|bourse|scholarship|recrut|job|emploi|loan|pr[êe]t|invest|bonus|cadeau|promo)\b")
# Conversations are threads: a person replies to a particular answer, and only then is the reply a follow-up to that case.
# (chat, id of one of our messages) -> (when, the message that was checked, the sender known so far, the id of that check)
_threads: dict[tuple[int, int], tuple[float, str, str, str]] = {}
# chat -> (when, the same four) while our last words to them were a question: the only time an answer needs no swipe
_asking: dict = {}
ASKING_SECONDS = 15 * 60
THREAD_SECONDS = 24 * 3600


def _remember(chat_id: int, message_ids: list, held: str, sender: str, check_id: str = "", asked: bool = False) -> None:
    """Tie our messages about one check (the answer and its questions) to that check, so a reply to either continues it."""
    now = time.monotonic()
    for stale in [k for k, v in _threads.items() if now - v[0] > THREAD_SECONDS]:
        _threads.pop(stale, None)
    for mid in message_ids:
        if mid:
            _threads[(chat_id, mid)] = (now, held, sender, check_id)
    _asking.pop(chat_id, None)
    if asked:
        _asking[chat_id] = (now, held, sender, check_id)
_prefs: dict[int, str] = {}  # chat -> language chosen with /language


# ---------- the site's own words and facts, read where the site keeps them ----------
@functools.lru_cache(maxsize=4)
def site_strings(lang: str) -> dict:
    """The website's text for one language (web/src/i18n), or {} when the files are not shipped with this copy."""
    try:
        return json.loads((config.ROOT / "web" / "src" / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


@functools.lru_cache(maxsize=1)
def library() -> dict:
    """The scam library the site shows at /library (web/src/content/library.json), or {}."""
    try:
        return json.loads((config.ROOT / "web" / "src" / "content" / "library.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def s(lang: str, key: str) -> str:
    """One of the site's own strings, French typeset; the bot's tested copy when the site files are not there."""
    v = site_strings(lang).get(key)
    if not isinstance(v, str) or not v:
        return TEXT[lang].get(key, "")
    return typeset_fr(v) if lang == "fr" else v


def _e(text: str, lang: str) -> str:
    """Typeset first, escape after: an escaped "&lt;" must never get a space before its ";"."""
    return html.escape(typeset_fr(text) if lang == "fr" else text, quote=False)


def help_text(ui: str) -> str:
    i = 2 if ui == "fr" else 1
    return TEXT[ui]["help_intro"] + "\n\n" + "\n".join(f"/{c[0]} {c[i]}" for c in COMMANDS)


def about_text(ui: str) -> str:
    return TEXT[ui]["about"].format(home=PAGE["home"], version=PROFILE_VERSION)


def profile(lang: str) -> dict:
    """What api/scripts/telegram_profile.py sets on Telegram for one language: name, short and long description, menu."""
    i = 2 if lang == "fr" else 1
    p = PROFILE[lang]
    return {"name": p["name"], "short": p["short"], "long": p["long"].format(version=PROFILE_VERSION),
            "commands": [{"command": c[0], "description": c[i]} for c in COMMANDS]}


def _wa_number(brand: str) -> str:
    """The operator's WhatsApp line, from the validated operator lines in advice (never typed twice)."""
    from . import advice
    m = re.search(r"\d{3} \d{2} \d{2} \d{2}", advice.OPERATOR.get(brand, {}).get("en", ""))
    return m.group(0) if m else ""


def _paid_text(ui: str) -> str:
    """The /paid page in a message: the official MTN, Orange, bank and ANTIC steps, in the site's own words."""
    from . import advice
    t, st = TEXT[ui], site_strings(ui)
    e = lambda x: _e(x, ui)  # noqa: E731
    if not st.get("paid_mtn_1"):
        # the site's words are not shipped with this copy: the fixed official steps from advice, and the page
        steps = advice.after_action("money", [], ui)
        return "\n".join([f"<b>{e(s(ui, 'nav_paid'))}</b>"] + [f"✅ {e(x)}" for x in steps] + ["", _page_line(ui)])

    def wa(line: str, brand: str) -> str:
        """The site's line about the operator's WhatsApp, with the number from advice.OPERATOR."""
        n = _wa_number(brand)
        if not n or "WhatsApp" not in line:
            return e(line)
        if line.rstrip(".").endswith("WhatsApp"):
            return e(f"{line.rstrip('.')} {n}.")
        return e(f"{line.rstrip('.')} ({st.get('paid_wa', 'WhatsApp {n}').replace('{n}', n)}).")
    out = [f"<b>{e(st['paid_title'])}</b>", e(st["paid_sub"]), "",
           f"<b>{e(st['paid_s1'])}</b>",
           f"<b>{e(st['paid_where_mtn'])}</b>", f"✅ {e(st['paid_mtn_1'])}", f"✅ {wa(st['paid_mtn_2'], 'mtn')}",
           f"<b>{e(st['paid_where_orange'])}</b>", f"✅ {e(st['paid_orange_1'])}", f"✅ {wa(st['paid_orange_2'], 'orange')}",
           f"<b>{e(st['paid_where_bank'])}</b>", f"✅ {e(st['paid_bank_1'])}",
           f"{e(st['paid_say_title'])} {e(st['paid_say'])}", "",
           f"<b>{e(st['paid_s6'])}</b>", f"✅ {e(st['paid_s6_2'])}", "",
           f"<b>{e(st['paid_s4'])}</b>", f"⚠️ {e(st['paid_s4_1'])}", "",
           e(t["paid_bot"]), _page_line(ui)]
    return "\n".join(out)[:4000]


def _page_line(lang: str) -> str:
    """"All the steps: ..." and the /paid page, typeset as one sentence so French gets its space before the colon."""
    return f"{_e(s(lang, 'paid_from_verdict') + ':', lang)} {PAGE['paid']}"


def _pay_text(ui: str) -> str:
    t, st = TEXT[ui], site_strings(ui)
    e = lambda x: _e(x, ui)  # noqa: E731
    out = [f"<b>{e(s(ui, 'nav_pay'))}</b>"]
    if st.get("pay_sub"):
        out.append(e(st["pay_sub"]))
    out += ["", f"{e(t['pay_here'])} {PAGE['pay']}"]
    questions = [st.get("pay_q", {}).get(k) for k in ("why_first", "wait", "official")]
    if st.get("pay_ask_title") and all(questions):
        out += ["", f"<b>{e(st['pay_ask_title'])}</b>"] + [f"❓ {e(q)}" for q in questions]
    if st.get("pay_unsure"):
        out += ["", f"<b>{e(st['pay_unsure'])}</b>"]
    return "\n".join(out)


def _call_text(ui: str) -> str:
    t, st = TEXT[ui], site_strings(ui)
    e = lambda x: _e(x, ui)  # noqa: E731
    out = [f"<b>{e(s(ui, 'nav_call'))}</b>", e(t["call_here"]), "", f"⛔ {e(t['call_rule'])}"]
    if st.get("paid_s4_2"):
        out.append(f"⛔ {e(st['paid_s4_2'])}")
    out += ["", f"{e(t['call_page'])} {PAGE['call']}"]
    return "\n".join(out)


def _library_text(ui: str) -> str:
    t = TEXT[ui]
    out = [f"<b>{_e(s(ui, 'nav_library'), ui)}</b>", _e(t["library_intro"], ui)]
    schemes = sorted(library().get("schemes", []), key=lambda x: -(x.get("count") or 0))
    for x in schemes[:8]:
        name = (x.get(ui) or x.get("en") or {}).get("name")
        if name:
            out.append(f"• {_e(name, ui)} <i>({t['library_seen'].format(n=x.get('count', 0))})</i>")
    out += ["", PAGE["library"]]
    return "\n".join(out)




def enabled() -> bool:
    return bool(TOKEN and SECRET)


def _lang(code: str) -> str:
    return "fr" if (code or "").lower().startswith("fr") else "en"


def _picked(chat_id: int) -> str:
    """The language chosen with /language or the menu, "" when none was."""
    if chat_id not in _prefs:
        _prefs[chat_id] = kv.get(f"tg:lang:{chat_id}") or ""
    return _prefs[chat_id]


def _pick(chat_id: int, lang: str) -> None:
    _prefs[chat_id] = lang
    kv.put(f"tg:lang:{chat_id}", lang, 90 * 86400)


def _ui(chat_id: int, code: str) -> str:
    """The language chosen with /language, else the one the phone is set to."""
    return _picked(chat_id) or _lang(code)


def menu(ui: str) -> list:
    """Under /start, /help and /about: the same doors the website has, with the site's names for them."""
    return [[{"text": "📣 " + s(ui, "nav_alerts"), "callback_data": "m:alerts"}, {"text": "📊 " + s(ui, "radar_title"), "callback_data": "m:radar"}],
            [{"text": "💳 " + s(ui, "nav_pay"), "url": PAGE["pay"]}, {"text": "📞 " + s(ui, "nav_call"), "url": PAGE["call"]}],
            [{"text": "🆘 " + s(ui, "nav_paid"), "callback_data": "m:paid"}, {"text": "📚 " + s(ui, "nav_library"), "url": PAGE["library"]}],
            [{"text": "🔒 " + s(ui, "privacy_title"), "callback_data": "m:privacy"}, {"text": TEXT[ui]["m_lang"], "callback_data": "m:lang"}]]


def _privacy_text(ui: str) -> str:
    """The retention periods are read from the live settings, the same ones the site's privacy page shows."""
    from . import store
    cfg, t = store.settings(), TEXT[ui]
    keep = round(cfg["check_keep_days"] / 30.4)
    years = round(cfg["archive_keep_days"] / 365) if cfg["archive_keep_days"] else 0
    kept = t["keep_archive"].format(keep=keep, years=years) if years else t["keep_plain"].format(keep=keep)
    return t["privacy"].format(keep=kept, link=PAGE["privacy"])


def _alerts_text(ui: str) -> str:
    """The alerts the home page shows right now (same store call, same one-per-campaign rule)."""
    from . import store
    t = TEXT[ui]
    seen, items = set(), []
    for a in store.alerts(50, display=True):
        if a.get("campaign_id") and a["campaign_id"] in seen:
            continue
        seen.add(a.get("campaign_id"))
        items.append(a)
    if not items:
        return f"<b>{_e(s(ui, 'alerts_title'), ui)}</b>\n{_e(s(ui, 'alerts_empty'), ui)}\n\n{t['alerts_sub']}"
    lines = [f"<b>{_e(s(ui, 'alerts_title'), ui)}</b>"]
    for a in items[:3]:
        title = (a.get("title_fr") if ui == "fr" and a.get("title_fr") else a.get("title")) or ""
        lines.append(f"• {_e(title, ui)} <i>({(a.get('created') or '')[:10]})</i>")
    lines += [f"{t['alerts_more']} {PAGE['alerts']}", t["alerts_sub"]]
    return "\n".join(lines)


def _scheme_name(scheme: str, ui: str) -> str:
    """The site's name for a kind of scam (web/src/i18n schemes), else the backend's own label."""
    from . import advice
    name = (site_strings(ui).get("schemes") or {}).get(scheme)
    if name:
        return name
    meta = advice.SCHEMES.get(scheme)
    return meta[2 if ui == "fr" else 1] if meta else scheme.replace("_", " ")


def _radar_text(ui: str) -> str:
    """Going round this week: counted live from the store, as the home page does, never from a file."""
    from . import store
    t = TEXT[ui]
    r = store.radar()
    title = f"<b>📊 {_e(s(ui, 'radar_title'), ui)}</b>"
    if not r.get("top"):
        return f"{title}\n{t['radar_none']}"
    sub = s(ui, "radar_sub").replace("{n}", str(r["flagged"])).replace("{days}", str(r["days"]))
    lines = [title, _e(sub, ui)]
    for row in r["top"]:
        lines.append("• " + _e(f"{_scheme_name(row['scheme'], ui)}: {row['n']}", ui))
    lines += ["", PAGE["home"]]
    return "\n".join(lines)


def _call(method: str, **body) -> dict:
    try:
        out = _client.post(f"{API}/{method}", json=body).json()
    except (httpx.HTTPError, ValueError):
        print(f"telegram {method}: no answer", file=sys.stderr, flush=True)
        return {}
    if not out.get("ok"):
        print(f"telegram {method} refused: {out.get('description')}", file=sys.stderr, flush=True)  # visible in the host's logs
    return out


def _send(chat_id: int, text: str, buttons: list | None = None) -> int | None:
    body = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
    if buttons:
        body["reply_markup"] = {"inline_keyboard": buttons}
    return ((_call("sendMessage", **body)).get("result") or {}).get("message_id")


def _edit(chat_id: int, message_id: int | None, text: str, buttons: list | None = None) -> None:
    if not message_id:
        _send(chat_id, text, buttons)
        return
    body = {"chat_id": chat_id, "message_id": message_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
    if buttons:
        body["reply_markup"] = {"inline_keyboard": buttons}
    _call("editMessageText", **body)


def render(card: dict, ui: str, seconds: float | None = None) -> str:
    lang = card.get("language") if card.get("language") in TEXT else ui
    t, e = TEXT[lang], (lambda x: _e(x, lang))  # Telegram needs only & < > escaped; French is typeset first
    out = [f"<b>{LABEL[lang]['quiet'] if card.get('quiet') else LABEL[lang].get(card['verdict'], card['verdict'])}</b>  · {EVIDENCE[lang].get(card.get('evidence_level', 'limited'), '')}", f"<b>{e(card.get('headline', ''))}</b>"]
    if card.get("explain"):
        out.append(e(card["explain"]))
    out += [f"ℹ️ {e(card[k])}" for k in ("qr_note", "image_note") if card.get(k)]
    if card.get("why"):
        out += ["", f"<b>{t['why']}</b>"] + [f"• {e(w['text'])}" for w in card["why"][:4]]
    if card.get("do_now"):
        out += ["", f"<b>{t['do']}</b>"] + [f"✅ {e(d)}" for d in card["do_now"]]
    if card.get("dont"):
        out += ["", f"<b>{t['dont']}</b>"] + [f"⛔ {e(d)}" for d in card["dont"][:3]]
    foot = []
    if card.get("cached"):
        foot.append(t["again"].format(n=card["cached"]))
    if seconds is not None:
        foot.append(t["seconds"].format(s=round(seconds)))
    if foot:
        out += ["", "<i>" + " · ".join(foot) + "</i>"]
    return "\n".join(out)[:4000]


def buttons(card: dict, ui: str) -> list:
    lang = card.get("language") if card.get("language") in TEXT else ui
    t = TEXT[lang]
    verdict = site_strings(lang).get(f"verdict_{card['verdict']}") or LABEL[lang].get(card["verdict"], "").split(" ", 1)[-1]
    # the signed answer travels with the warning, so whoever receives it can check it is real; the words are the site's
    receipt = (card.get("receipt") or {}).get("url")
    link = receipt or PAGE["home"]
    words = s(lang, "share_receipt" if receipt else "share_text").replace("{verdict}", verdict)
    share = f"https://t.me/share/url?url={quote(link)}&text={quote(words)}"
    rows = [[{"text": t["web"], "url": link}, {"text": t["warn"], "url": share}]]
    cid = card.get("check_id")
    if cid and re.fullmatch(r"C-[0-9a-f]{8,16}", cid):
        if card["verdict"] != "looks_genuine" and not card.get("quiet"):
            rows.append([{"text": t["paid"], "callback_data": f"a:money:{cid}"}, {"text": t["gavecode"], "callback_data": f"a:code:{cid}"},
                         {"text": t["sentid"], "callback_data": f"a:documents:{cid}"}])
        rows.append([{"text": t["right"], "callback_data": f"f:right:{cid}"}, {"text": t["wrong"], "callback_data": f"f:wrong:{cid}"}])
    return rows


def _file(file_id: str, limit: int) -> bytes | None:
    meta = _call("getFile", file_id=file_id)
    path = (meta.get("result") or {}).get("file_path")
    if not path or (meta["result"].get("file_size") or 0) > limit:
        return None
    return _client.get(f"https://api.telegram.org/file/bot{TOKEN}/{path}").content


def _photo(file_id: str) -> tuple[str, str] | None:
    raw = _file(file_id, pictures.MAX_BYTES)
    return pictures.load(raw) if raw else None


def _sound(msg: dict) -> dict | None:
    """The voice note, audio file or video in a message. A video is heard, not watched."""
    doc = msg.get("document") or {}
    if str(doc.get("mime_type", "")).startswith(("audio/", "video/")):
        return doc
    return next((msg[k] for k in ("voice", "audio", "video_note", "video") if msg.get(k)), None)


def _hear(chat_id: int, ui: str, msg: dict, sound: dict, caption: str) -> None:
    """Turn a voice note into words, show them, then treat them exactly like a message that was typed or forwarded."""
    mid = _send(chat_id, heard.TEXT[ui]["wait"])
    _call("sendChatAction", chat_id=chat_id, action="typing")
    raw = _file(sound["file_id"], speech.MAX_BYTES) if (sound.get("file_size") or 0) <= speech.MAX_BYTES else None
    if raw is None:
        _edit(chat_id, mid, heard.TEXT[ui]["big"])
        return
    result = speech.transcribe(raw)
    _edit(chat_id, mid, _e(heard.words(result, ui, speech.MAX_SECONDS), ui))
    if result["text"]:
        said = "\n".join(x for x in (caption, result["text"]) if x)[:4000]
        _route(chat_id, ui, {**{k: v for k, v in msg.items() if k not in ("voice", "audio", "video_note", "video", "document", "caption")}, "text": said, "spoken": True}, said)


GREETINGS = {"en": r"hi|hello|hey|hiya|good (?:morning|afternoon|evening|day)|start|how does checkam work",
             "fr": r"bonjour|bonsoir|salut|coucou|d[ée]marrer|comment (?:ça|ca) marche"}


def greeting(text: str) -> str:
    """"en" or "fr" when the whole message is a greeting in that language, "" otherwise."""
    said = re.sub(r"^[\W_]+|[\W_]+$", "", text.lower())
    said = re.sub(r"[\s,]+(?:checkam|bot|there)$", "", said)
    for lang, rx in GREETINGS.items():
        if re.fullmatch(rx, said):
            return lang
    return ""


def is_sender(text: str) -> bool:
    """A phone number, or a short name like "MTN" or "Customer Care": what the top of a message shows."""
    s = text.strip()
    return bool(re.fullmatch(r"[+\d\s().-]{6,20}", s)) or (len(s.split()) <= 3 and not re.search(r"(?i)\b(yes|no|oui|non|il|elle|he|she|they|asked|demand\w*|pay|code)\b", s))


def wants_check(msg: dict, text: str) -> bool:
    """Forwarded messages and screenshots are always checked; a sentence typed to the bot is a conversation
    unless it carries something that can cost money."""
    if msg.get("photo") or any(k in msg for k in ("forward_origin", "forward_from", "forward_sender_name", "forward_date")):
        return True
    words = len(text.split())
    if SIGNALS.search(text) and words >= 4:
        return True
    if words >= 25:
        return True
    if words <= 8:
        return False
    kind = assistant.classify(text)
    return kind == "check"


QUESTION_OPENERS = re.compile(r"(?i)^\W*(how|what|why|who|when|where|are|is|do|does|can|could|would|should|hi|hello|hey|salut|bonjour|thanks?|thank|merci|ok|okay|"
                              r"comment|quoi|pourquoi|qui|quand|[ou]u|peux|peut|est-ce)\b")
ANSWER = re.compile(r"(?i)\b(ask(?:s|ed|ing)?|demand\w*|wants?|told|said|send|sent|money|argent|code|pin|otp|call\w*|appel\w*|link|lien|click\w*|open\w*|nothing|rien|yes|no|oui|non|nobody|"
                    r"personne|friend|ami|stranger|inconnu|number|num[ée]ro|demande|veut)\b")
FRESH = re.compile(r"(?i)https?://|www\.|\d[\d .,]{3,}|[*#]\d{2,4}")


def follow_up_kind(text: str, known_sender: str) -> str:
    """What a reply means while the agents are waiting for an answer: the sender they asked for, an answer to their questions,
    a new message to check, or just conversation (which must never be checked as if it were the message)."""
    t = text.strip()
    n = len(t.split())
    if re.fullmatch(r"(?i)\W*(yes|no|oui|non|nothing|rien|nobody|personne)\W*", t):
        return "answer"  # a plain yes or no answers the questions asked
    if n >= 3 and re.match(r"(?i)\W*(yes|no|oui|non)\b(?!\W*(?:thanks?|thank|merci)\b)", t) and not t.endswith("?"):
        return "new" if n >= 25 else "answer"  # "Yes, he asked me for a code": the same answer, with its detail
    if agents.GREETING.match(t) or (QUESTION_OPENERS.match(t) and not (n >= 6 and ANSWER.search(t))) or (t.endswith("?") and n <= 8):
        return "chat"
    if not known_sender and (re.fullmatch(r"[+\d\s().-]{6,20}", t) or (n <= 3 and not ANSWER.search(t) and re.fullmatch(r"[\w .&'’-]{2,40}", t))):
        return "sender"
    if n >= 25 or (FRESH.search(t) and n >= 8):
        return "new"
    if ANSWER.search(t):
        return "answer"
    return "chat"


# "then he asked me...", "she said...", "it was MTN": words that point back at something both of us already know
POINTS_BACK = re.compile(r"(?i)^\W*(?:(?:and|then|after that|but|so|because|et|puis|ensuite|apr[èe]s|mais|alors)\b\W*)?"
                         r"(?:he|she|they|it|that (?:person|number|man|woman)|the (?:person|caller|sender|number|man|woman)|"
                         r"il|elle|ils|elles|[çc]a|c'est|c'[ée]tait|on m'|la personne|le num[ée]ro|l'homme|la dame)\b")


def answers_unprompted(asking: tuple | None, text: str, looks_new: bool) -> str | None:
    """A message sent on its own, without swiping on our answer. It is a new one unless the conversation says otherwise: we asked
    a question a moment ago, nothing was said since, and these words answer it. Returns "sender", "answer" or None."""
    if not asking or time.monotonic() - asking[0] >= ASKING_SECONDS:
        return None
    kind = follow_up_kind(text, asking[2])
    if kind == "sender":
        # two free words could be anything ("my God"): without a swipe only a sender we can place counts as the answer
        return kind if agents.sender_kind(text) in ("official", "personal", "contact") or text.strip().isdigit() else None
    if kind == "answer" and (not looks_new or POINTS_BACK.match(text)):
        return kind
    return None


def _progress(chat_id: int, message_id: int | None, lang: str):
    seen, last = set(), [0.0]

    def on_line(line: dict) -> None:
        agent = line.get("agent_name")
        if agent in seen or agent not in TEXT[lang]["stage"] or time.monotonic() - last[0] < 2.5:
            return
        seen.add(agent)
        last[0] = time.monotonic()
        _edit(chat_id, message_id, f"{TEXT[lang]['wait']}\n{TEXT[lang]['stage'][agent]}…")
    return on_line


def _check(chat_id: int, ui: str, text: str, photo_id: str | list[str], sender: str = "", follows: str = "", context: dict | None = None) -> None:
    picked = _picked(chat_id)  # the language picked with /language wins over the language of the message
    lang = picked or (ui if not text else "fr" if agents._guess_lang(text) == "fr" else ui)
    mid = _send(chat_id, TEXT[lang]["wait"])
    _call("sendChatAction", chat_id=chat_id, action="typing")
    started = time.monotonic()
    try:
        ids = [photo_id] if isinstance(photo_id, str) else list(photo_id)
        images = [p for p in (_photo(i) for i in ids[:agents.MAX_SHOTS] if i) if p]
        card = agents.run_check(text, images=images, sender=sender, echo=False, on_line=_progress(chat_id, mid, lang), follows=follows, context=context, language=picked, test=testers.active(f"tg:{chat_id}"))
        if "verdict" not in card:
            _edit(chat_id, mid, _e(card.get("error", TEXT[lang]["error"]), lang))
            return
        _edit(chat_id, mid, render(card, ui, time.monotonic() - started), buttons(card, ui))
        thread = [mid]
        if card["verdict"] in ("cant_tell", "suspicious") and text and (card.get("questions") or card.get("ask_sender")):
            # the agents ask what they need to decide; a reply to this answer or to the questions goes back to them with the message
            lang_ = card.get("language") if card.get("language") in TEXT else ui
            t = TEXT[lang_]
            asked = ([claims.GENERAL["sender"][1 if lang_ == "fr" else 0]] if card.get("ask_sender") else []) + card.get("questions", [])
            thread.append(_send(chat_id, "\n".join([t["ask"]] + [f"❓ {_e(q, lang_)}" for q in asked[:3]] + ["", t["reply"]])))
        if text:
            _remember(chat_id, thread, text, sender, card.get("check_id", ""), asked=len(thread) > 1)
    except Exception:
        _edit(chat_id, mid, TEXT[lang]["error"])


def _chat(chat_id: int, ui: str, text: str, waiting: bool = False) -> None:
    _call("sendChatAction", chat_id=chat_id, action="typing")
    lang = "fr" if agents._guess_lang(text) == "fr" else ui
    body = _e(assistant.reply(text, lang) or TEXT[lang]["start"], lang)
    _send(chat_id, body + (f"\n\n<i>{TEXT[lang]['waiting_hint']}</i>" if waiting else ""))


ALBUM_WAIT = 1.5  # seconds: Telegram delivers an album as one update per photo, a moment apart
_albums: dict[tuple[int, str], dict] = {}
_albums_lock = threading.Lock()


def _album_add(chat_id: int, ui: str, msg: dict, text: str) -> None:
    """Screenshots sent together are one conversation: gather them, then check them once, in order."""
    key = (chat_id, str(msg["media_group_id"]))
    with _albums_lock:
        first = key not in _albums
        album = _albums.setdefault(key, {"shots": [], "text": ""})
        album["shots"].append((msg.get("message_id", 0), msg["photo"][-1]["file_id"]))
        album["text"] = album["text"] or text
    if first:
        threading.Timer(ALBUM_WAIT, _album_done, args=(key, ui)).start()


def _album_done(key: tuple[int, str], ui: str) -> None:
    with _albums_lock:
        album = _albums.pop(key, None)
    if not album:
        return
    chat_id = key[0]
    ok, wait = security.allowed(f"tg:{chat_id}", "check")  # an album is one check, not one per photo
    if not ok:
        _send(chat_id, TEXT[ui]["busy"].format(s=wait))
        return
    _check(chat_id, ui, album["text"], [fid for _, fid in sorted(album["shots"])])


def _mark(cq: dict, drop_prefix: str, new_row: list) -> None:
    """Replace the pressed row of buttons with a line that says it worked, so a press is never silent."""
    msg = cq.get("message") or {}
    rows = ((msg.get("reply_markup") or {}).get("inline_keyboard")) or []
    kept = [r for r in rows if not any(str(b.get("callback_data", "")).startswith(drop_prefix) for b in r)]
    if len(kept) == len(rows) or not msg.get("message_id"):
        return
    _call("editMessageReplyMarkup", chat_id=(msg.get("chat") or {}).get("id"), message_id=msg["message_id"], reply_markup={"inline_keyboard": kept + [new_row]})


def _callback(cq: dict) -> None:
    """A press on a button: the menu, what to do after what you already did, or whether the answer was right.
    Every press is answered on screen, even when something goes wrong."""
    from . import advice, store
    qid = cq.get("id")
    chat_id = ((cq.get("message") or {}).get("chat") or {}).get("id")
    ui = _ui(chat_id or 0, (cq.get("from") or {}).get("language_code", ""))
    t = TEXT[ui]
    m = re.fullmatch(r"([afm]):([a-z_]+)(?::(C-[0-9a-f]{8,16}))?", cq.get("data") or "")
    if not chat_id or not m:
        _call("answerCallbackQuery", callback_query_id=qid)
        return
    ok, _ = security.allowed(f"tgcb:{chat_id}", "default")
    if not ok:
        _call("answerCallbackQuery", callback_query_id=qid, text="…")
        return
    kind, what, check_id = m.groups()
    if kind == "m":
        _call("answerCallbackQuery", callback_query_id=qid)
        if what == "lang":
            _pick(chat_id, "en" if ui == "fr" else "fr")
            _send(chat_id, TEXT[_prefs[chat_id]]["lang_now"], menu(_prefs[chat_id]))
        elif what in INFO:
            text, with_menu = INFO[what]
            _send(chat_id, text(ui), menu(ui) if with_menu else None)
        return
    row = store.get_check(check_id) if check_id else None
    lang = row.get("language") if row and row.get("language") in TEXT else ui
    t = TEXT[lang]
    if kind == "a" and what in advice.ACTED:
        # the steps go out even when the saved check is gone: what to do after paying never depends on the record
        steps = advice.after_action(what, [(row or {}).get("operator") or ""], lang)
        _call("answerCallbackQuery", callback_query_id=qid, text=t["noted"])
        # money and codes have a whole page of official steps on the site: the answer points to it
        more = ["", _page_line(lang)] if what in ("money", "code") else []
        _send(chat_id, f"<b>{_e(t['after_title'].format(did=t['did'].get(what, what)), lang)}</b>\n" + "\n".join([f"✅ {_e(x, lang)}" for x in steps] + more))
        _mark(cq, "a:", [{"text": t["sent_steps"], "callback_data": "m:noop"}])
    elif kind == "f" and what in ("right", "wrong"):
        if what == "wrong" and row and not row.get("test"):
            store.add_flag(check_id, "", "via Telegram: the person says this answer is wrong")
        _call("answerCallbackQuery", callback_query_id=qid, text=t["to_analyst"] if what == "wrong" else t["noted"], show_alert=(what == "wrong"))
        _mark(cq, "f:", [{"text": t["thanks_row"], "callback_data": "m:noop"}])
    else:
        _call("answerCallbackQuery", callback_query_id=qid)


def handle(update: dict) -> None:
    try:
        _handle(update)
    except Exception:
        traceback.print_exc()  # a failure is logged, never raised: Telegram would only send the same update again


# the commands (and menu buttons) that answer with a text: command -> (the text for a language, show the menu under it)
INFO = {
    "start": (lambda ui: TEXT[ui]["start"], True),
    "help": (help_text, True),
    "about": (about_text, True),
    "privacy": (_privacy_text, False),
    "alerts": (_alerts_text, False),
    "radar": (_radar_text, False),
    "pay": (_pay_text, False),
    "call": (_call_text, False),
    "paid": (_paid_text, False),
    "library": (_library_text, False),
}


def push_alert(title: str, title_fr: str = "") -> None:
    """Tell the people who asked for it. Runs in the background and never raises: a blocked chat is simply skipped."""
    def run():
        from . import store
        for sub in store.tg_subs():
            lang = "fr" if sub["lang"] == "fr" else "en"
            try:
                _send(sub["chat_id"], ALERTME[lang]["push"].format(title=_e((title_fr if lang == "fr" and title_fr else title)[:200], lang), link=PAGE["alerts"]))
            except Exception:
                pass
            time.sleep(0.05)   # stay under Telegram's sending limit
    threading.Thread(target=run, daemon=True).start()


def _command(chat_id: int, ui: str, text: str) -> bool:
    """The bot's own commands. Returns True when the text was one of them."""
    cmd = re.match(r"^/(\w+)(?:@\w+)?", text)
    if not cmd:
        return False
    name = cmd.group(1).lower()
    t = TEXT[ui]
    if name in INFO:
        text, with_menu = INFO[name]
        _send(chat_id, text(ui), menu(ui) if with_menu else None)
    elif name == "alertme":
        from . import store
        store.tg_sub_set(chat_id, ui)
        _send(chat_id, ALERTME[ui]["on"])
    elif name == "stopalerts":
        from . import store
        _send(chat_id, ALERTME[ui]["off" if store.tg_sub_del(chat_id) else "none"])
    elif name == "language":
        arg = text.split(None, 1)[1].strip().lower()[:2] if len(text.split(None, 1)) > 1 else ""
        _pick(chat_id, arg if arg in ("en", "fr") else ("en" if ui == "fr" else "fr"))
        _send(chat_id, TEXT[_prefs[chat_id]]["lang_now"], menu(_prefs[chat_id]))
    elif name == "test":
        did = testers.command(f"tg:{chat_id}", text.lstrip("/"))
        _send(chat_id, testers.TEXT[ui][did or ("on" if testers.active(f"tg:{chat_id}") else "off")])
    elif name == "check":
        return False
    else:
        _send(chat_id, t["unknown_cmd"])
    return True


def _handle(update: dict) -> None:
    if update.get("callback_query"):
        _callback(update["callback_query"])
        return
    msg = update.get("message") or {}  # edits are ignored: a corrected message is not checked twice
    chat_id = (msg.get("chat") or {}).get("id")
    if not chat_id:
        return
    ui = _ui(chat_id, (msg.get("from") or {}).get("language_code", ""))
    text = (msg.get("text") or msg.get("caption") or "")[:4000]
    if (msg.get("chat") or {}).get("type") in ("group", "supergroup"):
        # in a group the bot speaks only when someone calls it: a mention, a reply to it, or /check
        me = config.env("TELEGRAM_BOT_USERNAME", "checkam_bot").lower()
        replied = ((msg.get("reply_to_message") or {}).get("from") or {}).get("username", "").lower() == me
        called = f"@{me}" in text.lower() or text.startswith("/check")
        if not (called or replied):
            return
        target = msg.get("reply_to_message") if called and msg.get("reply_to_message") else None
        if target:  # "@checkam_bot" in reply to a suspicious message: check that message
            msg, text = target, (target.get("text") or target.get("caption") or "")[:4000]
        text = re.sub(rf"(?i)@{re.escape(me)}|^/check\S*", "", text).strip()
    _route(chat_id, ui, msg, text)


def _route(chat_id: int, ui: str, msg: dict, text: str) -> None:
    """One message, whatever it came as, to the thing that answers it: a command, a check, a follow-up or conversation."""
    sound = _sound(msg)
    if sound:
        ok, wait = security.allowed(f"tg:{chat_id}", "speech")
        if ok:
            threading.Thread(target=_hear, args=(chat_id, ui, msg, sound, re.sub(r"^/check(@\w+)?", "", text).strip()), daemon=True).start()
        else:
            _send(chat_id, TEXT[ui]["busy"].format(s=wait))
        return
    context = heard.CONTEXT if msg.get("spoken") else None
    if text.startswith("/") and not text.startswith("/check") and _command(chat_id, ui, text):
        return
    if text.startswith("/check"):
        text = re.sub(r"^/check(@\w+)?", "", text).strip()  # "/check <message>" works anywhere
        if not text and not msg.get("photo"):
            _send(chat_id, TEXT[ui]["start"])
            return
    doc = msg.get("document") or {}
    if str(doc.get("mime_type", "")).startswith("image/"):
        msg = {**msg, "photo": [{"file_id": doc["file_id"]}]}  # a screenshot sent "as a file"
    if not text and not msg.get("photo") and not msg.get("text"):
        # stickers, files, locations: say what works instead of guessing
        _send(chat_id, TEXT[ui]["unsupported"])
        return
    if msg.get("media_group_id") and msg.get("photo"):
        _album_add(chat_id, ui, msg, text)
        return
    photo_id = msg["photo"][-1]["file_id"] if msg.get("photo") else ""
    if not text and not photo_id:
        _send(chat_id, TEXT[ui]["start"], menu(ui))
        return
    hello = greeting(text)
    if hello and not photo_id and "forward_origin" not in msg:
        # a greeting gets the same welcome as /start (and as WhatsApp), never a model's improvised small talk
        lang = hello if hello != "any" else ui
        _send(chat_id, TEXT[lang]["start"], menu(lang))
        return
    # A reply to one of our answers continues that very case. It is judged by what it says: the sender we asked for, an answer, a new
    # message, or conversation, which is answered as conversation and never checked as if it were the message. A message sent on its
    # own is a new one, unless we had just asked a question and it answers it (answers_unprompted).
    replied_to = (msg.get("reply_to_message") or {}).get("message_id")
    waiting = _threads.get((chat_id, replied_to)) if replied_to else None
    if waiting and time.monotonic() - waiting[0] >= THREAD_SECONDS:
        _threads.pop((chat_id, replied_to), None)
        waiting = None
    kind = follow_up_kind(text, waiting[2]) if waiting and not photo_id and "forward_origin" not in msg else None
    asking = _asking.pop(chat_id, None)  # whatever they send now, our question has had its turn
    if kind is None and not replied_to and not photo_id and "forward_origin" not in msg:
        kind = answers_unprompted(asking, text, wants_check(msg, text))
        waiting = asking if kind else waiting
    if kind in ("sender", "answer"):
        when, held, known, check_id = waiting
        if kind == "sender":
            target, args = _check, (chat_id, ui, held, "", text.strip(), check_id)
        else:
            # the reply is tied to the questions it answers, never pasted onto the message as if the message said it
            target, args = _check, (chat_id, ui, held, "", known, check_id, {"answers": claims.from_reply(held, text)})
    elif kind == "new" or (kind is None and wants_check(msg, text)):
        target, args = _check, (chat_id, ui, text, photo_id, "", "", context)
    else:
        ok, wait = security.allowed(f"tgchat:{chat_id}", "default")
        if ok:
            threading.Thread(target=_chat, args=(chat_id, ui, text, bool(waiting)), daemon=True).start()
        return
    ok, wait = security.allowed(f"tg:{chat_id}", "check")  # per chat, since every update comes from Telegram's own IPs
    if not ok:
        _send(chat_id, TEXT[ui]["busy"].format(s=wait))
        return
    threading.Thread(target=target, args=args, daemon=True).start()

