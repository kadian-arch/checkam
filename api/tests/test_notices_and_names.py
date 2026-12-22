"""What the network writes by itself, what a rented sender name is worth, and who CheckAm says has read a message.
Every message here is invented."""
import re

import pytest

from checkam import agents, claims, notices


def check(text, sender=None):
    return agents.run_check(text, sender=sender, persist=False, test=True)


def accused(r):
    return r["verdict"] in ("scam", "suspicious")


MISSED = "Appel manqué : Le numéro 690112233 a essayé de vous joindre. Retrouvez vos journaux sur Orange Mobile News bit.ly/JournalAppels Veuillez rappeler."


@pytest.mark.parametrize("sender", [None, "690112233"])
def test_a_missed_call_notice_is_not_a_scam(sender):
    r = check(MISSED, sender)
    assert not accused(r)
    assert "appel manqué" in r["headline"]


def test_a_missed_call_that_wants_money_is_not_a_notice():
    r = check("Missed call: the number 690112233 tried to reach you. You have won 500,000 FCFA, send 5000 FCFA to 690112233 to claim it.", "690112233")
    assert accused(r)


def test_a_missed_call_does_not_vouch_for_a_wrong_site():
    assert accused(check("Appel manqué : le numéro 690112233 a essayé de vous joindre. Confirmez votre compte Orange Money sur http://orange-verif-compte.xyz avec votre code secret.", "690112233"))


def test_a_top_up_notice_is_not_money_to_give_back():
    assert not agents.topup_notice({"text": "You received 5000 FCFA of airtime from PAUL by mistake"})
    r = check("You 620334455 received 500.00 FCFA of top-up. TransactionID is 000055512345")
    assert not accused(r)


@pytest.mark.parametrize("sender", [None, "OrangeMoney"])
def test_a_withdrawal_you_did_not_start(sender):
    r = check("Vous allez faire un retrait de 8000 FCFA. Veuillez entrer le #150# et suivre les instructions", sender)
    assert r["verdict"] == "cant_tell"
    assert "n'entrez pas votre code" in r["headline"]


def test_a_threat_for_money_is_never_harmless():
    text = "Tu as pris l'argent des gens et tu refuses de rembourser. Si je n'ai pas mes 9 000 f ce soir, tu ne vas pas croire ce qui va t'arriver."
    assert "payment_threat" in claims.found(text)
    assert accused(check(text))
    assert "payment_threat" not in claims.found("Bonjour, peux-tu me rembourser mon argent vendredi ? Merci.")


def test_a_place_in_a_concours_through_a_contact():
    assert accused(check("Salut, mon oncle est chargé du concours de la douane et il me demande trois candidats. Si ça t'intéresse je te donne son contact."))
    assert "insider_place" not in claims.found("Le responsable du concours demande à tous de venir avec la carte d'identité à 7 h.")


@pytest.mark.parametrize("sender", ["KOLISRV", "TRACKINFO", None])
def test_a_rented_name_does_not_clear_a_held_parcel(sender):
    assert accused(check("Votre livraison est suspendue en raison d'un retard de paiement. Régularisez ici https://is.gd/q7Zr2x STOP 36000", sender))


def test_an_unknown_name_with_a_hidden_link_is_not_called_safe():
    r = check("Cher client, vos 40 200 points expirent bientôt. Profitez-en ici https://is.gd/aB3dE9", "PTSCLUB")
    assert r["verdict"] != "looks_genuine"


def test_a_message_with_a_link_is_never_said_to_cost_nothing():
    for lang in ("en", "fr"):
        assert agents.LINKED_HEADLINE[lang] != agents.TEXT["looks_genuine"][lang]
    r = check("Y'ello! Discover our new night bundles. Dial *123# or see https://bit.ly/mtn-night", "MTN")
    if r["verdict"] == "looks_genuine":
        assert r["headline"] != agents.TEXT["looks_genuine"]["en"]


def test_app_links_hide_where_they_go():
    assert "anybrand.onelink.me" in agents.SHORTENERS and "bit.ly" in agents.SHORTENERS
    assert "mtn.cm" not in agents.SHORTENERS


def test_a_receipt_typed_by_a_person():
    assert agents.forged_receipt({"sender_kind": "personal", "text": "Depot effectue par 699000111. Montant de transaction: 40000 FCFA, ID transaction: X, Frais: 0 FCFA"})


def test_missed_call_is_read_by_structure():
    assert notices.missed_call("Missed call: the number 677000111 tried to call you")
    assert not notices.missed_call("Call the number 677000111 now to get your prize")


def test_the_public_never_reads_about_an_analyst():
    """The person is told what was found, or that the CheckAm team reviewed it. Nobody on the public side is called an analyst."""
    import json
    from pathlib import Path
    root = Path(agents.__file__).resolve().parents[2]
    for lang in ("en", "fr"):
        texts = json.loads((root / "web" / "src" / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
        said = [v for v in texts.values() if isinstance(v, str)] + [x for v in texts.values() if isinstance(v, dict) for x in v.values() if isinstance(x, str)]
        assert not [s for s in said if re.search(r"(?i)\banalyst", s)]
    source = Path(agents.__file__).read_text(encoding="utf-8")
    assert not re.search(r"L\(case,[^\n]*(?i:fraud analyst|analyste)", source)


def test_a_busy_registry_is_asked_again_and_never_remembered(monkeypatch):
    from checkam.adapters import linkcheck

    class Busy:
        status_code = 429
        asked = 0

        def get(self, url):
            Busy.asked += 1
            return self

    monkeypatch.setattr(linkcheck, "_client", Busy())
    monkeypatch.setattr(linkcheck, "_registry_for", lambda d: "https://registry.test/")
    monkeypatch.setattr(linkcheck.time, "sleep", lambda s: None)
    assert linkcheck._age("busy-registry-example.com") is None
    assert Busy.asked == 2 and "busy-registry-example.com" not in linkcheck._cache


def _flags(text, sender):
    trace = agents.Trace(echo=False)
    return agents.red_flags(agents.Case("r", text, agents.intake(text, trace, sender=sender)))


def test_naming_an_operator_from_a_number_is_not_claiming_to_be_it():
    # a real missed-call notice names Orange and arrives from the caller's own number
    assert "claims a brand from a personal number" not in _flags(MISSED, "690112233")


def test_speaking_as_an_operator_from_a_number_is_a_red_flag():
    assert "claims a brand from a personal number" in _flags("Orange Money: votre compte sera suspendu aujourd'hui, appelez le service client.", "690112233")
