import hashlib
import hmac
import json
import re

import pytest
from fastapi.testclient import TestClient

from checkam import security, store, testers, whatsapp
from checkam.app import app

client = TestClient(app)
SECRET = "app-secret-for-tests"
PID = "106540352242922"


class FakeCloud:
    """Stands in for Meta: records what would be sent, serves a fixed image."""

    def __init__(self):
        self.sent, self.media_asked, self.typed, self.offers = [], [], [], []

    def typing(self, phone_number_id, message_id):
        self.typed.append(message_id)

    def send(self, phone_number_id, to, text):
        self.sent.append((phone_number_id, to, text))
        return f"wamid.OUT{len(self.sent)}"

    def offer(self, phone_number_id, to, text, buttons, foot="", picture=""):
        assert 1 <= len(buttons) <= 3 and all(0 < len(title) <= 20 and len(i) <= 256 for i, title in buttons)  # Meta's limits
        assert len(text) <= 1024 and len(foot) <= 60
        self.offers.append({"text": text, "buttons": buttons, "foot": foot, "picture": picture})
        return self.send(phone_number_id, to, text)

    def media(self, media_id):
        self.media_asked.append(media_id)
        return "aGVsbG8=", "image/jpeg"


def payload(*messages, statuses=None):
    """The shape in Meta's WhatsApp Cloud API webhook documentation."""
    value = {"messaging_product": "whatsapp", "metadata": {"display_phone_number": "15550783881", "phone_number_id": PID},
             "contacts": [{"profile": {"name": "Test"}, "wa_id": "237671000001"}]}
    if messages:
        value["messages"] = list(messages)
    if statuses:
        value["statuses"] = statuses
    return {"object": "whatsapp_business_account", "entry": [{"id": "102290129340398", "changes": [{"value": value, "field": "messages"}]}]}


def text_msg(body, mid="wamid.A1", **extra):
    return {"from": "237671000001", "id": mid, "timestamp": "1700000000", "type": "text", "text": {"body": body}, **extra}


def image_msg(media_id="MEDIA1", caption="", mid="wamid.I1"):
    return {"from": "237671000001", "id": mid, "timestamp": "1700000000", "type": "image", "image": {"caption": caption, "mime_type": "image/jpeg", "sha256": "x", "id": media_id}}


@pytest.fixture
def wa(monkeypatch):
    monkeypatch.setenv("WHATSAPP_TOKEN", "tok")
    monkeypatch.setenv("WHATSAPP_VERIFY_TOKEN", "verify-me")
    monkeypatch.setenv("WHATSAPP_APP_SECRET", SECRET)
    fake = FakeCloud()
    monkeypatch.setattr(whatsapp, "client", fake)
    monkeypatch.setattr(whatsapp.threading, "Thread", lambda target, args, daemon: type("T", (), {"start": lambda self: target(*args)})())
    whatsapp._seen.clear()
    whatsapp._threads.clear()
    whatsapp._langs.clear()
    testers._until.clear()
    security._hits.clear()
    return fake


def sign(raw: bytes, secret=SECRET) -> dict:
    return {"X-Hub-Signature-256": "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest(), "Content-Type": "application/json"}


def post(body: dict, headers=None):
    raw = json.dumps(body).encode()
    return client.post("/whatsapp/webhook", content=raw, headers=sign(raw) if headers is None else headers)


def test_the_channel_is_off_without_its_settings_and_health_says_so(monkeypatch):
    for k in ("WHATSAPP_TOKEN", "WHATSAPP_VERIFY_TOKEN", "WHATSAPP_APP_SECRET"):
        monkeypatch.delenv(k, raising=False)
    assert not whatsapp.enabled() and client.get("/health/channels").json()["whatsapp"] == "off"
    assert client.get("/whatsapp/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "", "hub.challenge": "1"}).status_code == 403
    assert client.post("/whatsapp/webhook", json=payload(text_msg("hi"))).status_code == 404
    monkeypatch.setenv("WHATSAPP_TOKEN", "t")
    assert not whatsapp.enabled()  # all three are needed
    monkeypatch.setenv("WHATSAPP_VERIFY_TOKEN", "v")
    monkeypatch.setenv("WHATSAPP_APP_SECRET", "s")
    assert whatsapp.enabled() and client.get("/health/channels").json()["whatsapp"] == "on"
    assert client.get("/health").json() == {"ok": True}


def test_meta_verification_handshake_echoes_the_challenge_only_for_our_token(wa):
    ok = client.get("/whatsapp/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "1158201444"})
    assert ok.status_code == 200 and ok.text == "1158201444"
    assert client.get("/whatsapp/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "1"}).status_code == 403
    assert client.get("/whatsapp/webhook", params={"hub.mode": "unsubscribe", "hub.verify_token": "verify-me", "hub.challenge": "1"}).status_code == 403


def test_a_bad_or_missing_signature_is_rejected_and_nothing_is_processed(wa, monkeypatch):
    ran = []
    monkeypatch.setattr(whatsapp, "handle", lambda p: ran.append(p))
    raw = json.dumps(payload(text_msg("Send 5000 to 677000000 now"))).encode()
    assert client.post("/whatsapp/webhook", content=raw, headers={"Content-Type": "application/json"}).status_code == 403
    assert client.post("/whatsapp/webhook", content=raw, headers=sign(raw, "another-secret")).status_code == 403
    assert client.post("/whatsapp/webhook", content=raw + b" ", headers=sign(raw)).status_code == 403  # body changed after signing
    assert ran == []
    assert client.post("/whatsapp/webhook", content=raw, headers=sign(raw)).status_code == 200 and len(ran) == 1


def test_a_text_message_is_checked_and_answered_in_french_with_the_card(wa, monkeypatch):
    seen = {}
    card = {"verdict": "scam", "language": "fr", "evidence_level": "strong", "headline": "Arnaque *connue*", "explain": "Ne payez rien.",
            "why": [{"text": "Le numéro est signalé 4 fois"}], "do_now": ["Ne payez pas"], "dont": ["Ne donnez pas votre code"],
            "receipt": {"url": "https://checkam.me/v/C-1a2b3c4d"}, "check_id": "C-1a2b3c4d"}
    monkeypatch.setattr(whatsapp.agents, "run_check", lambda text, **k: seen.update(text=text, **k) or card)
    r = post(payload(text_msg("Bonjour vous avez gagné 500000 FCFA envoyez 5000 au 677000000 pour recevoir votre prix")))
    assert r.status_code == 200
    assert seen["text"].startswith("Bonjour vous avez gagné") and seen["images"] == []
    assert wa.typed == ["wamid.A1"] and len(wa.sent) == 1  # "typing" is free, every message is counted
    answer = wa.sent[-1][2]
    assert answer.startswith("*🔴 ARNAQUE*") and "*Arnaque connue*" in answer and "Pourquoi" in answer and "Réponse signée: https://checkam.me/v/C-1a2b3c4d" in answer
    assert len(answer) < 1500 and all(pid == PID and to == "237671000001" for pid, to, _ in wa.sent)


def test_an_image_is_downloaded_through_the_media_api_and_checked(wa, monkeypatch):
    seen = {}
    monkeypatch.setattr(whatsapp.agents, "run_check", lambda text, **k: seen.update(text=text, **k) or {"verdict": "looks_genuine", "language": "en", "evidence_level": "positive", "headline": "Looks real"})
    assert post(payload(image_msg("MEDIA77", caption="is this real?"))).status_code == 200
    assert wa.media_asked == ["MEDIA77"] and seen["images"] == [("aGVsbG8=", "image/jpeg")] and seen["text"] == "is this real?"
    assert wa.sent[-1][2].startswith("*🟢 LOOKS GENUINE*")


def test_status_callbacks_and_reactions_are_ignored(wa, monkeypatch):
    ran = []
    monkeypatch.setattr(whatsapp.agents, "run_check", lambda *a, **k: ran.append(1) or {})
    statuses = [{"id": "wamid.S1", "status": "delivered", "timestamp": "1700000001", "recipient_id": "237671000001"}]
    assert post(payload(statuses=statuses)).status_code == 200
    reaction = {"from": "237671000001", "id": "wamid.R1", "type": "reaction", "reaction": {"message_id": "wamid.X", "emoji": "👍"}}
    assert post(payload(reaction)).status_code == 200
    assert wa.sent == [] and ran == []
    assert post({"object": "page", "entry": []}).status_code == 200 and wa.sent == []


def test_the_same_message_id_is_answered_once(wa, monkeypatch):
    ran = []
    monkeypatch.setattr(whatsapp.agents, "run_check", lambda text, **k: ran.append(text) or {"verdict": "cant_tell", "language": "en", "headline": "x"})
    body = payload(text_msg("Send 5000 to 677000000 now", mid="wamid.DUP"))
    post(body)
    post(body)  # Meta delivers again when it hears nothing in time
    assert len(ran) == 1


def test_checks_are_rate_limited_like_telegram_and_unknown_files_are_explained(wa, monkeypatch):
    ran = []
    monkeypatch.setattr(whatsapp.agents, "run_check", lambda text, **k: ran.append(text) or {"verdict": "cant_tell", "language": "en", "headline": "x"})
    for i in range(12):
        post(payload(text_msg("Send 5000 to 677000000 now", mid=f"wamid.RL{i}")))
    assert len(ran) == 8 and "Too many checks" in wa.sent[-1][2]
    contact = {"from": "237671000002", "id": "wamid.V1", "type": "contacts", "contacts": []}
    post(payload(contact))
    assert "not this kind of file" in wa.sent[-1][2]


def test_start_and_privacy_need_no_check_and_the_number_is_never_kept(wa, monkeypatch):
    ran = []
    monkeypatch.setattr(whatsapp.agents, "run_check", lambda *a, **k: ran.append(1) or {})
    post(payload(text_msg("start", mid="wamid.S")))
    assert "real or a scam" in wa.sent[-1][2] and wa.offers[-1]["picture"].endswith("/whatsapp-en.png") and "never kept" in wa.offers[-1]["foot"]
    post(payload(text_msg("confidentialité", mid="wamid.P")))
    assert "Votre vie privée" in wa.sent[-1][2] and ran == []
    # what the channel keeps in memory is hashed: the number appears in no key
    held = " ".join(str(k) for k in list(whatsapp._threads) + list(whatsapp._seen) + list(whatsapp._langs) + [k for k in security._hits])
    assert "237671000001" not in held and "671000001" not in held
    assert whatsapp.who("237671000001") != "237671000001" and len(whatsapp.who("237671000001")) == 20


def test_a_reply_to_our_questions_goes_back_to_the_agents_with_the_message(wa, monkeypatch):
    seen = []
    card = {"verdict": "cant_tell", "language": "en", "headline": "Need more", "questions": ["Did anyone ask you for money?"], "ask_sender": False, "evidence_level": "none"}
    monkeypatch.setattr(whatsapp.agents, "run_check", lambda text, **k: seen.append((text, k.get("context"))) or card)
    post(payload(text_msg("You have received 30 000 FCFA, transaction 123 from a stranger please confirm", mid="wamid.F1")))
    assert "Did anyone ask you" in wa.sent[-1][2] and len(wa.sent) == 1
    question_id = f"wamid.OUT{len(wa.sent)}"
    post(payload(text_msg("Then a man called asking me to send it back to him", mid="wamid.F2", context={"from": "15550783881", "id": question_id})))
    assert len(seen) == 2 and seen[1][0] == seen[0][0]  # the message is checked as it was, never with the reply pasted in
    assert "send it back" in seen[1][1]["answers"]["ask"]


def test_a_failure_inside_the_channel_is_logged_and_never_raised(monkeypatch, capsys):
    monkeypatch.setattr(whatsapp, "_handle", lambda p: 1 / 0)
    whatsapp.handle({"object": "whatsapp_business_account"})
    assert "ZeroDivisionError" in capsys.readouterr().err


def test_the_cloud_client_calls_meta_with_the_token(monkeypatch):
    monkeypatch.setenv("WHATSAPP_TOKEN", "tok-123")
    calls = []

    class R:
        status_code = 200
        content = b"\x89PNG-bytes"

        def __init__(self, data):
            self.data = data

        def json(self):
            return self.data

    class Http:
        def post(self, url, headers=None, json=None):
            calls.append(("post", url, headers, json))
            return R({"messages": [{"id": "wamid.OK"}]})

        def get(self, url, headers=None):
            calls.append(("get", url, headers))
            return R({"url": "https://lookaside.example/x", "mime_type": "image/png", "file_size": 9})

    c = whatsapp.Cloud()
    c._http = Http()
    assert c.send("PID", "237600000000", "hello") == "wamid.OK"
    assert calls[0][1].endswith("/PID/messages") and calls[0][2]["Authorization"] == "Bearer tok-123"
    assert calls[0][3] == {"messaging_product": "whatsapp", "to": "237600000000", "type": "text", "text": {"body": "hello", "preview_url": False}}
    assert c.media("MID") == ("iVBORy1ieXRlcw==", "image/png") and calls[1][1].endswith("/MID") and calls[2][1] == "https://lookaside.example/x"


def test_someone_who_uses_a_username_and_shows_no_number_is_answered(wa, monkeypatch):
    """Meta hides the number of people who use a username and sends an id made for this business instead."""
    monkeypatch.setattr(whatsapp.agents, "run_check", lambda text, **k: {"verdict": "cant_tell", "language": "en", "headline": "x"})
    msg = text_msg("Is this a scam? You won 500000", mid="wamid.U1")
    msg.pop("from")
    assert post(payload({**msg, "from_user_id": "CM.13491208655302741918"})).status_code == 200
    assert wa.sent and all(s[1] == "CM.13491208655302741918" for s in wa.sent)


def test_an_id_and_a_number_go_to_meta_in_their_own_fields():
    assert whatsapp.address("237677000001") == {"to": "237677000001"}
    assert whatsapp.address("CM.13491208655302741918") == {"recipient_type": "individual", "recipient": "CM.13491208655302741918"}


def test_the_number_script_registers_links_and_never_prints_the_token_or_the_pin(monkeypatch, capsys):
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("whatsapp_number", Path(__file__).resolve().parents[1] / "scripts" / "whatsapp_number.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    asked = []
    monkeypatch.setenv("WHATSAPP_TOKEN", "tok-secret")
    monkeypatch.setattr(script, "call", lambda method, path, **k: asked.append((method, path, k.get("json"))) or {"success": True, "data": []})
    monkeypatch.setattr(script.getpass, "getpass", lambda prompt: "12ab")
    assert script.main(["--account", "A1", "--register", "N1"]) == 1 and asked == []
    monkeypatch.setattr(script.getpass, "getpass", lambda prompt: "135790")
    assert script.main(["--account", "A1", "--register", "N1"]) == 0
    assert [p for _, p, _ in asked if p != "debug_token"][:4] == ["N1/register", "A1/subscribed_apps", "N1/whatsapp_business_profile", "N1/conversational_automation"]
    out = capsys.readouterr().out
    assert "135790" not in out and "tok-secret" not in out
    assert len(script.PROFILE["about"]) <= 139 and len(script.PROFILE["description"]) <= 512


def press(button_id, mid, sender="237671000001"):
    return {"from": sender, "id": mid, "type": "interactive", "context": {"id": "wamid.OUT1"}, "interactive": {"type": "button_reply", "button_reply": {"id": button_id, "title": "x"}}}


FRENCH = re.compile(r"(?i)\b(vous|votre|je|les|une|pour|envoyez|réponse)\b")
ENGLISH = re.compile(r"(?i)\b(you|your|the|and|send|answer|this)\b")


def test_each_person_gets_one_language_and_their_choice_stays(wa, monkeypatch):
    seen = []
    monkeypatch.setattr(whatsapp.agents, "run_check", lambda text, **k: seen.append(k["language"]) or {"verdict": "cant_tell", "language": k["language"] or "en", "headline": "x"})
    post(payload(text_msg("Bonjour", mid="wamid.L1")))
    assert wa.offers[-1]["picture"].endswith("/whatsapp-fr.png") and ("l:en", "English") in wa.offers[-1]["buttons"]
    contact = {"from": "237671000001", "id": "wamid.L2", "type": "contacts", "contacts": []}
    post(payload(contact))
    assert FRENCH.search(wa.sent[-1][2]) and not ENGLISH.search(wa.sent[-1][2])
    post(payload(press("l:en", "wamid.L3")))
    assert ENGLISH.search(wa.sent[-1][2]) and not FRENCH.search(wa.sent[-1][2])
    # a French message passed on by somebody who picked English is answered in English
    post(payload(text_msg("Vous avez gagné 500000 FCFA, envoyez 5000 au 677000000", mid="wamid.L4", context={"forwarded": True})))
    assert seen == ["en"]
    post(payload({**contact, "id": "wamid.L5"}))
    assert not FRENCH.search(wa.sent[-1][2])


def test_no_text_of_the_channel_mixes_two_languages():
    for words, other in ((whatsapp.TEXT["en"], FRENCH), (whatsapp.TEXT["fr"], ENGLISH)):
        assert [k for k, v in words.items() if other.search(v)] == []
    assert set(whatsapp.TEXT["en"]) == set(whatsapp.TEXT["fr"])


@pytest.mark.parametrize("said, opens", [("paid", "8787"), ("J'ai déjà payé", "8787"), ("privacy", "Your privacy"), ("aide", "Ou un de ces mots"), ("alertes", "Alertes"),
                                         ("I already paid or gave a code", "8787"), ("How does CheckAm work?", "real or a scam"), ("Bonjour CheckAm", "doute"), ("payer", "Avant de payer"), ("call", "I am on a call")])
def test_one_word_opens_a_page_in_whatsapp_marks(wa, said, opens):
    post(payload(text_msg(said, mid="wamid.W")))
    out = wa.sent[-1][2]
    assert opens in out and "<b>" not in out and "&" not in out and "\n/" not in out


def test_a_verdict_carries_buttons_and_each_press_is_answered(wa, monkeypatch):
    card = {"verdict": "scam", "language": "en", "evidence_level": "strong", "headline": "Known scam", "explain": "Do not pay.", "why": [{"text": "Reported 4 times"}],
            "do_now": ["Do not pay"], "dont": ["Do not share your PIN"], "check_id": "C-1a2b3c4d", "receipt": {"url": "https://checkam.me/v/C-1a2b3c4d"}}
    monkeypatch.setattr(whatsapp.agents, "run_check", lambda text, **k: card)
    flags = []
    monkeypatch.setattr(store, "get_check", lambda cid: {"id": cid, "language": "en", "operator": "mtn", "test": None})
    monkeypatch.setattr(store, "add_flag", lambda *a: flags.append(a))
    post(payload(text_msg("You won 500000, send 5000 to 677000000", mid="wamid.B1")))
    assert len(wa.sent) == 1 and [i for i, _ in wa.offers[-1]["buttons"]] == ["a:money:C-1a2b3c4d", "f:right:C-1a2b3c4d", "f:wrong:C-1a2b3c4d"]
    post(payload(press("a:money:C-1a2b3c4d", "wamid.B2")))
    assert "8787" in wa.sent[-1][2] and "/paid" in wa.sent[-1][2]
    post(payload(press("f:wrong:C-1a2b3c4d", "wamid.B3")))
    assert len(flags) == 1 and "CheckAm team" in wa.sent[-1][2]
    before = len(wa.sent)
    post(payload(press("x:drop", "wamid.B4"), press("", "wamid.B5")))
    assert len(wa.sent) == before and len(flags) == 1


def test_an_answer_too_long_for_buttons_is_still_sent_whole(wa, monkeypatch):
    card = {"verdict": "scam", "language": "en", "evidence_level": "strong", "headline": "Known scam", "explain": "x" * 900, "why": [{"text": "y" * 300}], "check_id": "C-1a2b3c4d"}
    monkeypatch.setattr(whatsapp.agents, "run_check", lambda text, **k: card)
    post(payload(text_msg("You won 500000, send 5000 to 677000000", mid="wamid.LONG")))
    assert wa.offers == [] and "x" * 900 in wa.sent[-1][2] and "y" * 300 in wa.sent[-1][2]


def test_a_refused_button_message_goes_out_as_text(monkeypatch):
    c, tried = whatsapp.Cloud(), []
    monkeypatch.setattr(c, "_post", lambda pid, to, what: tried.append(what["type"]) or (None if what["type"] == "interactive" else "wamid.T"))
    assert c.offer("P", "2376", "hello", [("m:paid", "Paid")]) == "wamid.T" and tried == ["interactive", "text"]


def test_the_suggestions_and_the_profile_fit_metas_limits_and_every_suggestion_opens_something():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("whatsapp_number", Path(__file__).resolve().parents[1] / "scripts" / "whatsapp_number.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    assert len(script.PROFILE["description"]) <= 512 and not FRENCH.search(script.PROFILE["description"])
    assert len(script.SUGGESTIONS["prompts"]) <= 4 and all(len(p) <= 80 and whatsapp.asked_for(p)[0] for p in script.SUGGESTIONS["prompts"])
    for c in script.SUGGESTIONS["commands"]:
        assert len(c["command_name"]) <= 32 and len(c["command_description"]) <= 256 and whatsapp.asked_for("/" + c["command_name"])[0]


def test_an_operator_code_keeps_its_star_and_nothing_else_does():
    assert whatsapp._clean("Dial *126# or *126*1#, *now* and _read_") == "Dial *126# or *126*1#, now and read"
