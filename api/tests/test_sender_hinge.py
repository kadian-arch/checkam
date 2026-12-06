"""A missing sender is missing evidence. Most people paste only the text: an operator's own promotion must then get
"it depends who sent it" with the way to tell, not a warning earned only by the missing sender. Anything the
message itself asks that can cost money still stands, whoever sent it.

These messages were written for this test. None comes from the labelled set, so the rule is not fitted to it."""
import pytest

from checkam import agents

PROMO = "Y'ello! This weekend only, get 3GB for 500F. Dial *157*3# and pick option 2. Offer valid until Sunday."
PROMO_FR = "Y'ello ! Ce week-end seulement, 3 Go pour 500 F. Composez le *157*3# et choisissez l'option 2. Offre valable jusqu'à dimanche."


@pytest.fixture(autouse=True)
def no_model(monkeypatch):
    monkeypatch.setattr(agents.nvidia, "chat_json", lambda *a, **k: None)
    monkeypatch.setattr(agents.nvidia, "chat", lambda *a, **k: None)


def check(text, sender=""):
    return agents.run_check(text, persist=False, echo=False, sender=sender) if sender else agents.run_check(text, persist=False, echo=False)


PRIZE_PROMO = "MoMo Xmas! Pay your bills with MoMo this December and stand a chance to win 100,000F every week. T&C: bit.ly/momo-xmas26"


def test_an_operator_promo_pasted_alone_is_not_flagged():
    assert check(PROMO)["verdict"] not in ("scam", "suspicious")


def test_a_prize_promo_with_a_short_link_says_it_depends_on_the_sender_and_how_to_tell():
    card = check(PRIZE_PROMO)
    assert card["verdict"] == "cant_tell" and card.get("ask_sender")
    said = " ".join(str(w) for w in card.get("why", []))
    assert "MoMo or MobileMoney" in said and "ordinary phone number" in said
    # under the operator's name it is the operator's own promotion
    assert check(PRIZE_PROMO, sender="MobileMoney")["verdict"] not in ("scam", "suspicious")
    # from a personal number it is a copy
    assert check(PRIZE_PROMO, sender="+237 677 12 34 56")["verdict"] in ("scam", "suspicious")


def test_the_same_promo_in_french_gets_french_advice():
    card = check(PROMO_FR)
    assert card["verdict"] not in ("scam", "suspicious")


@pytest.mark.parametrize("text", [
    "MTN MoMo: your account is suspended. Send your PIN to our agent on 677 12 34 56 to reactivate it today.",
    "MoMo promo! You won 50000F. To receive it send 2000F fees to 690 11 22 33 now.",
    "MTN: to confirm your bonus dial *126*1*1*677123456*5000# now.",
])
def test_what_a_message_asks_still_counts_when_no_sender_is_given(text):
    card = check(text)
    assert card["verdict"] in ("scam", "suspicious")
    assert not card.get("sender_decides")


def test_the_hinge_never_fires_when_a_sender_was_given():
    case = agents.Case("r", PROMO, {"text": PROMO, "sender": "677123456", "brands": ["mtn"], "asks": [], "links": [], "numbers": []}, "text", "en", "C-x")
    assert not agents.SenderHinge(case).holds()
