"""Second scams on people already robbed, and text dressed up to slip past reading. Invented messages only."""
import pytest

from checkam import agents, privacy


@pytest.mark.parametrize("text", [
    "Vous avez perdu de l'argent sur une plateforme crypto? Notre cabinet recupere vos fonds. Frais d'ouverture 50000 FCFA",
    "Victime d'arnaque? We recover stolen money and hacked accounts in 48h. Contact our agent on WhatsApp",
])
def test_a_paid_offer_to_recover_what_was_lost_is_a_scam_story(text):
    assert agents.recovery_offer(text)
    assert agents.run_check(text, persist=False, echo=False)["verdict"] in ("scam", "suspicious")


def test_a_warning_about_recovery_scams_is_not_one():
    assert not agents.recovery_offer("Attention: des escrocs promettent de recuperer vos fonds contre des frais. Ne payez jamais.")


def test_styled_letters_and_digits_are_read_plain():
    e = privacy.extract("\U0001d40c\U0001d413\U0001d40d: renvoie au \uff16\uff17\uff17\uff11\uff12\uff13\uff14\uff15\uff16")
    assert e["numbers"] and e["numbers"][0]["prefix"] == "677"
    assert e["text"].startswith("MTN")


def test_a_direction_override_is_hidden_and_counted():
    clean, found = privacy.strip_invisible("https://orange-update\u202emoc.kpa\u202c")
    assert found == 2 and "\u202e" not in clean
