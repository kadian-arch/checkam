"""What an outside tester found on 12 December 2026: a made-up receipt passed because a good sender name had been typed, and answers
said more than was known."""
import pytest

from checkam import agents

REAL = "You have received 15000 XAF from JEAN MBARGA (237677000111) on your mobile money account at 2026-12-11 10:22:31. Message from sender: . Your new balance:18250 XAF. Financial Transaction Id: 8827364511."
ORANGE = "Vous avez recu 5000 FCFA du 699000111 JEAN MBARGA. Nouveau solde : 7250 FCFA. Transaction ID : PP261211.1022.A12345."


def check(text, sender="", **k):
    return agents.run_check(text, sender=sender, persist=False, echo=False, **k)


@pytest.mark.parametrize("text", [
    "You have recieve 85.000F from PAUL ESSOMBA (676000222). Your new balance is availlable after the sender confirm. Transaction ID 4417730921.",
    "You have received 85000 FCFA from PAUL. Your balance: 90000. Transaction ID 0000000000. 2026-12-11 10:22",
    "Vous avez reçu 85000 FCFA de PAUL ESSOMBA. Le montant sera disponible après confirmation de l'expéditeur. Transaction ID 7716253412."])
@pytest.mark.parametrize("sender", ["MobileMoney", ""])
def test_a_receipt_no_operator_writes_is_flagged_whatever_name_was_typed(text, sender):
    assert check(text, sender)["verdict"] in ("scam", "suspicious")


def test_a_receipt_with_no_moment_is_not_called_genuine_on_a_name_alone():
    card = check("You have received 15,000 FCFA from JEAN MBARGA (677000111). Your new balance is 18,250 FCFA. Transaction ID 8827364511.", "MobileMoney")
    assert card["verdict"] != "looks_genuine"


@pytest.mark.parametrize("text,sender,code", [(REAL, "MobileMoney", "*126#"), (ORANGE, "OrangeMoney", "#150#")])
def test_a_real_receipt_passes_and_still_sends_you_to_your_balance(text, sender, code):
    card = check(text, sender)
    assert card["verdict"] == "looks_genuine"
    assert code in card["do_now"][0] and ("balance" in card["headline"] or "solde" in card["headline"])
    assert card["genuine_twin"] is None


@pytest.mark.parametrize("text", ["The landlord asked for the December rent, 30000 FCFA, same number as always", "Madam I don reach with your goods for Carrefour. Come collect am, na 1500 for transport"])
def test_an_amount_in_the_message_is_never_described_as_no_money(text):
    card = check(text)
    said = " ".join([card["headline"], card["explain"]] + [w["text"] for w in card["why"]])
    assert card["verdict"] == "looks_genuine" and "no money" not in said and "asks you for nothing" not in said


def test_a_quiet_message_with_a_link_is_not_said_to_have_none():
    f = agents.Case("r", "", agents.intake("Réunion samedi à 9h. Infos sur https://www.minesup.gov.cm", agents.Trace(echo=False)))
    f.language, f.facts["old_sites"] = "fr", ["minesup.gov.cm"]
    card = agents.report(f, "looks_genuine", 0.8, agents.Trace(echo=False))
    assert "ni lien" not in card["explain"]


def test_our_own_codes_are_not_shown_to_the_reader():
    card = check("Votre compte est bloqué. Envoyez votre code PIN au 677123456")
    assert "[PHONE" not in " ".join([card["headline"], card["explain"]] + [w["text"] for w in card["why"]])


def test_words_that_claim_proof_are_caught():
    assert agents._says(agents.SAYS_PROVEN, "This was verified as genuine request") and not agents._says(agents.SAYS_PROVEN, "It is not verified")
    assert agents.SAYS_NO_MONEY.search("The message asks for no money") and agents.SAYS_NO_MONEY.search("Il ne demande ni argent, ni code")


def test_security_contact_is_published_and_never_out_of_date():
    import time
    from fastapi.testclient import TestClient
    from checkam.app import app
    r = TestClient(app).get("/.well-known/security.txt")
    if r.status_code == 404:
        pytest.skip("the web app is not built")
    assert "Contact: mailto:" in r.text and r.text.split("Expires: ")[1][:10] > time.strftime("%Y-%m-%d")


def test_a_greeting_before_a_cut_receipt_is_not_just_a_greeting():
    assert check("Bonjour, vous avez reçu...")["verdict"] in ("cant_tell", "suspicious")
    assert agents.run_check("Bonjour, comment vas-tu ?", persist=False, echo=False).get("nothing")


def test_a_models_opinion_cannot_make_an_undated_receipt_genuine():
    text = "You have received 15,000 FCFA from JEAN MBARGA (677000111). Your new balance is 18,250 FCFA. Transaction ID 8827364511."
    for body, want in ((text, "cant_tell"), (REAL, "looks_genuine")):
        case = agents.Case("r", "", agents.intake(body, agents.Trace(echo=False), sender="MobileMoney"))
        case.findings = [agents.Finding("F1", "model_judgement", "reads it as a real message", "genuine", "strong", [], status="accepted"),
                         agents.Finding("F2", "sender", "official name", "genuine", "medium", [], status="accepted")]
        assert agents.decide(case)[0] == want
