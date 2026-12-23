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


def test_the_name_an_operator_receipt_prints_is_hidden():
    t = privacy.mask("You have withdrawn 3100 XAF from your mobile money account at JOHN NDIP MBAH on 2026-12-22 15:11:08.")
    assert "JOHN" not in t and "MBAH" not in t and "[NAME" in t
    t = privacy.mask("Cash in of 550 XAF on 2026-09-19 to JOHN MBAH (237650000000) has been successfully completed.")
    assert "MBAH" not in t


def test_a_service_name_in_a_receipt_stays():
    t = privacy.mask("A transaction of 250 XAF by MTNC BUNDLES_FORFAITS (MTN_Bundles) on your mobile money account")
    assert "MTNC BUNDLES_FORFAITS" in t


def test_an_export_masks_rows_stored_before_the_rule():
    from checkam import store
    out = store.contributions_csv([{"date": "2026-12-22", "who": "", "source": "checkam_contribution", "link": "",
                                    "text": "withdrawn 3100 XAF at JOHN NDIP MBAH on 2026-12-22 15:11", "language": "en",
                                    "label": "genuine", "organisation_or_scam_type": "", "notes": ""}])
    assert "MBAH" not in out
