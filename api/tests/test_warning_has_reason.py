"""A warning the reader cannot understand is no help: every scam or suspicious answer says what raised it.
When only the message's own ask or promise raised it, that ask or promise is the reason, ahead of any score.
The messages are invented."""
import pytest

from checkam import agents, learned

WARNED = [
    "Bonjour cher ami ! S'il te plaît envoie-moi vite 20 000 FCFA, je t'expliquerai après.",
    "Félicitations ! Pour fêter ses 30 ans, notre réseau offre 25 000 FCFA à chaque abonné. Participez à notre sondage spécial pour les recevoir.",
    "Bonne nouvelle ! Gagnez 5 000 F pour chaque ami parrainé ce mois-ci. Bonus versé chaque heure.",
    "Congratulations! To celebrate our anniversary every subscriber wins a 50,000 FCFA gift. Take our short survey to claim it.",
    "Hello my dear, please send me 15,000 FCFA urgently, I will explain later.",
]


@pytest.fixture(params=[True, False], ids=["with_score", "without_score"])
def score(request, monkeypatch):
    if not request.param:
        monkeypatch.setattr(learned, "probability", lambda *a, **k: None)
    return request.param


@pytest.mark.parametrize("text", WARNED)
def test_every_warning_carries_a_reason(text, score):
    card = agents.run_check(text, persist=False, echo=False)
    assert card["verdict"] in ("scam", "suspicious"), card["verdict"]
    assert card["why"], f"{card['verdict']} with no reason for: {text}"
    assert all(w["text"].strip() for w in card["why"])


def test_a_bare_money_demand_says_it_asks_for_money(score):
    card = agents.run_check("Mon frère, fais-moi un transfert de 12 500 F ce soir, je te rembourse lundi sans faute.", persist=False, echo=False)
    assert card["verdict"] in ("scam", "suspicious"), card["verdict"]
    assert card["language"] == "fr"
    assert any("argent" in w["text"] for w in card["why"]), card["why"]


def test_a_promise_says_it_promises(score):
    card = agents.run_check(WARNED[3], persist=False, echo=False)
    assert any("promises" in w["text"] for w in card["why"]), card["why"]


@pytest.mark.parametrize("text,lang", [
    ("Bonjour cher ami ! S'il te plaît envoie-moi vite 20 000 FCFA, je t'expliquerai après.", "fr"),
    ("Salut, c'est moi. Tu peux me faire un dépôt de 10 000 ce soir ?", "fr"),
    ("Votre colis est arrivé, merci de confirmer.", "fr"),
    ("Hello my dear, please send me 15,000 FCFA urgently, I will explain later.", "en"),
    ("You have received 5000 FCFA from JOHN.", "en"),
    ("Abeg, wetin dey happen for your side?", "pcm"),
])
def test_language_is_read_from_how_the_message_is_written(text, lang):
    assert agents._guess_lang(text) == lang
