"""The word "scam" rests only on what holds whoever sent the message. Found in the model-on run of 7 Dec 2026: real
operator messages pasted without their sender were called scams because a reported fake used the same words, an OTP's
Web OTP line was read as a wrong site, a chat link was read as a fake site, a payer's number in a receipt was read as a
number to call, and a form asking for your own number was not caught.

These messages were written for this test. None comes from the labelled set, so the rules are not fitted to it."""
import pytest

from checkam import agents, privacy


@pytest.fixture(autouse=True)
def no_model(monkeypatch):
    monkeypatch.setattr(agents.nvidia, "chat_json", lambda *a, **k: None)
    monkeypatch.setattr(agents.nvidia, "chat", lambda *a, **k: None)


def check(text, sender=""):
    return agents.run_check(text, persist=False, echo=False, sender=sender) if sender else agents.run_check(text, persist=False, echo=False)


OTP = "Your Orange Max It code is 482913. Do not share this code with anyone.\n\nlogin.orange-maxit.example.com #482913"
CHAT = "Y'ello merchants! Follow your MoMo sales every day with our assistant on WhatsApp: https://wa.me/237600000000"
CASH_OUT = ("Cash out initiated by Paul Ndi (677 12 34 56) on 2026-11-02 10:14 is successfully completed. "
            "You can pay out 3000 XAF in cash to the customer. Your new balance: 41000 XAF. Commission: 21 XAF. Transaction ID: 99812")
OWN_NUMBER = ("Chers clients Orange, 20 Go gratuits pour vos fêtes. Entrez votre numéro Orange ci-dessous et cliquez sur Valider "
              "pour activer votre cadeau.")


def test_the_web_otp_line_is_not_a_link():
    assert privacy.extract(OTP)["links"] == []
    assert check(OTP)["verdict"] not in ("scam", "suspicious")


def test_a_chat_link_is_not_the_wrong_site():
    out = check(CHAT)
    assert out["verdict"] != "scam"
    assert not any("not one of their sites" in w["text"] for w in out.get("why", []))


def test_a_chat_link_from_a_personal_number_still_counts():
    assert check(CHAT, sender="677 00 11 22")["verdict"] in ("scam", "suspicious")


def test_the_payer_in_a_receipt_is_not_a_number_to_call():
    stripped = agents.counterparty_out(CASH_OUT)
    assert "677" not in stripped
    assert agents.counterparty_out("Call me now on 677 12 34 56 to claim your prize") == "Call me now on 677 12 34 56 to claim your prize"


def test_a_form_asking_for_your_own_number_is_caught_without_a_sender():
    assert check(OWN_NUMBER)["verdict"] in ("scam", "suspicious")


def test_asking_for_the_recipients_number_is_not_the_same():
    assert not agents.own_number_form("Pour envoyer, composez *126# puis entrez le numéro du bénéficiaire.")


def test_the_model_cannot_cite_records_that_did_not_speak():
    assert agents.CITES_RECORDS.search("Le numéro 676 ressemble à une arnaque connue selon les éléments des enquêteurs")
    assert not agents.CITES_RECORDS.search("It asks the reader to send 5000 FCFA to a personal number")
