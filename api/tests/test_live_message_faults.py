"""Faults found on 12 December 2026 in the first messages people gave through the live site. Each test is about the
mechanism; the wording is our own."""
import pytest

from checkam import agents, privacy, store, textlang


@pytest.mark.parametrize("text", ["Chaque jour gagne 500F-1500F.Top 10 par region", "Bonus de 2000FCFA.Online demain", "Forfait 2GB.Live ce soir"])
def test_an_amount_before_the_next_sentence_is_not_a_web_address(text):
    assert privacy.extract(text)["links"] == []


@pytest.mark.parametrize("text,host", [("go to 500f.top now", "500f.top"), ("https://500F.Top/x", "500f.top"), ("win at Momo-bonus.Top", "momo-bonus.top")])
def test_a_real_address_is_still_read(text, host):
    assert privacy.extract(text)["links"] == [host]


def test_a_curly_apostrophe_reads_like_a_straight_one():
    text = "Bonus d{}inscription : 900 F. Retrait minimum : 900 F. Inscris-toi sur gagne-vite.xyz"
    signs = [agents.platform_signs(privacy.extract(text.format(a))["text"]) for a in ("'", "’", "ʼ")]
    assert signs[0] == signs[1] == signs[2] and len(signs[0]) >= 2
    assert agents.run_check(text.format("’"), persist=False, echo=False)["verdict"] in ("scam", "suspicious")


def test_the_language_given_to_the_dataset_is_the_message_not_the_site():
    fr = "Bonjour, vous avez reçu un dépôt sur votre compte, merci de renvoyer l'argent"
    assert store._written_in(fr, "en") == "fr"
    assert store._written_in("Abeg make you send am back, na for ma pikin", "en") == "pcm"
    assert store._written_in("OK 1234", "fr") == "fr"
    assert textlang.detect("") == "unknown"


def test_a_low_estimate_is_never_worded_as_mostly_scams():
    import inspect
    assert "mostly scams" not in inspect.getsource(agents) and "surtout des arnaques" not in inspect.getsource(agents)


@pytest.mark.parametrize("name,said", [("le gouvernement", "du gouvernement"), ("les impôts", "des impôts"), ("Orange", "d'Orange"), ("MTN", "de MTN"), ("la CNPS", "de la CNPS")])
def test_french_joins_de_to_the_name(name, said):
    assert agents._de(name) == said
