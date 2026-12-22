"""The person's answers to our questions are tied to the questions, change the reasoning, and are never asked again.
Also: a CV is not an identity document, and a kind of scam is named only when the message tells its story.
The messages are invented."""
import pytest

from checkam import advice, agents, claims
from checkam.adapters import nvidia

JOB = ("SoftLink recrute à Douala ! Chargé(e) de clientèle (H/F). Bac+2 en commerce, aisance à l'oral. "
       "Envoyez CV + lettre de motivation à recrutement@softlink.cm avant le 15 février.")
CREDIT = "Vous avez reçu 25 000 FCFA de NKENG PAUL. Nouveau solde : 26 300 FCFA. Merci d'utiliser nos services."


@pytest.mark.parametrize("text,said", [
    ("Noo they don't", "no"), ("Non", "no"), ("ils ne demandent rien", "no"), ("jamais", "no"),
    ("yes", "yes"), ("Oui ils demandent 5000", "yes"), ("I don't know", "unsure"), ("je sais pas", "unsure"), ("", "unsure"),
])
def test_yes_no_answers_are_read_in_both_languages(text, said):
    assert claims.polarity(text) == said


def test_a_cv_is_not_an_identity_document():
    assert not agents.footprint_holds("personal_info", "Envoyez CV + lettre de motivation + portfolio à contact@softlink.cm")
    assert agents.footprint_holds("personal_info", "Envoyez une copie de votre CNI et de vos diplômes")


def test_a_job_post_asking_for_a_cv_is_no_bait():
    card = agents.run_check(JOB, language="fr", persist=False, echo=False)
    assert "personal_info" not in card["facts"]["asks"]
    assert card["verdict"] != "scam"


def test_a_borrower_is_not_called_money_sent_by_mistake():
    text = "Mon frère, fais-moi un transfert de 12 500 F ce soir, je te rembourse lundi sans faute."
    assert advice.scheme_of(text, []) != "reversal"
    card = agents.run_check(text, language="fr", persist=False, echo=False)
    assert card["scheme"] != "reversal"
    assert not any("par erreur" in d for d in card["dont"])


def test_questions_carry_ids_and_kinds():
    card = agents.run_check(JOB, language="en", persist=False, echo=False)
    for q in card["asks_back"]:
        assert set(q) == {"id", "text", "kind"} and q["kind"] in ("yesno", "text")
    assert [q["text"] for q in card["asks_back"]] == card["questions"]


def test_an_answered_question_is_never_asked_again():
    first = agents.run_check(JOB, language="en", persist=False, echo=False)
    asked = {q["id"] for q in first["asks_back"]}
    assert "opportunity" in asked
    again = agents.run_check(JOB, language="en", persist=False, echo=False, context={"answers": {"opportunity": "No, they don't"}})
    assert "opportunity" not in {q["id"] for q in again["asks_back"]}
    assert any("You answered" in w["text"] for w in again["why"])
    assert again["verdict"] in ("cant_tell", "looks_genuine")


def test_a_risky_answer_becomes_the_demand_it_reveals():
    card = agents.run_check(JOB, language="en", persist=False, echo=False, context={"answers": {"opportunity": "yes, 10 000 F for the file"}})
    assert {"send_money", "personal_info"} <= set(card["facts"]["asks"])
    assert card["verdict"] in ("scam", "suspicious")


def test_a_claim_the_reader_shows_false_is_hard_evidence():
    card = agents.run_check(CREDIT, language="fr", persist=False, echo=False, context={"answers": {"money_received": "Non, rien dans mon solde"}})
    assert card["verdict"] == "scam"


def test_a_safe_answer_rules_out_only_what_the_model_read(monkeypatch):
    text = "Concours de recrutement à la mairie de Kribi. Dossier : CNI, diplômes, acte de naissance. Dépôt avant le 30 janvier."
    real = nvidia.chat_json

    def reader(msgs, *a, **k):
        if k.get("action") == "extract":
            return {"language": "fr", "asks": ["personal_info"], "promise": False}
        return real(msgs, *a, **k)
    monkeypatch.setattr(nvidia, "chat_json", reader)
    before = agents.run_check(text, language="fr", persist=False, echo=False)
    assert "personal_info" in before["facts"]["asks"]
    after = agents.run_check(text, language="fr", persist=False, echo=False, context={"answers": {"opportunity": "non"}})
    assert "personal_info" not in after["facts"]["asks"]


def test_the_rest_of_a_message_is_read_with_it():
    card = agents.run_check("Bonjour, c'est urgent", language="fr", persist=False, echo=False,
                            context={"answers": {"rest": "Envoie-moi ton code secret Orange Money tout de suite"}})
    assert "pin" in card["facts"]["asks"]
    assert card["verdict"] == "scam"


def test_a_chat_reply_answers_a_yes_no_question_only_when_it_is_a_plain_yes_or_no():
    assert claims.from_reply(CREDIT, "non") == {"ask": "non", "money_received": "non"}
    long = claims.from_reply(CREDIT, "Yes, a man called and asked me to send it back")
    assert "money_received" not in long and "send_money" in claims.read_answers(long)["ask"]["reveals"]


def test_the_reader_seeing_the_money_clears_the_anyone_can_type_this_warning():
    before = agents.run_check(CREDIT, language="fr", persist=False, echo=False)
    after = agents.run_check(CREDIT, language="fr", persist=False, echo=False, context={"answers": {"money_received": "oui"}})
    assert not any("N'importe qui peut taper" in w["text"] for w in after["why"])
    assert after["verdict"] != "scam" and (before["verdict"], after["verdict"]) != ("cant_tell", "suspicious")


def test_a_contest_you_enter_is_not_a_windfall_but_a_sure_payout_still_is():
    assert agents.contest_entry("Play the Flash Quiz now and win 30K. Dial *444#")
    assert agents.contest_entry("Subscribe to a bundle for a chance to win 50,000F every hour")
    assert not agents.contest_entry("Congratulations! You have won 500,000F in the promo, our agent will call you")
    assert not agents.contest_entry("Participez à cette enquête pour recevoir jusqu'à 35 000 FCFA")
    assert not agents.contest_entry("MTN offre 10 000 FCFA à toute personne souscrivant au code")


def test_a_story_of_money_sent_to_the_wrong_number_is_read_without_the_words_by_mistake():
    text = "Salut, j'ai envoye 50.000 sur ton compte, c'est le mauvais numero. Rends-moi 30.000 en cash."
    assert "sent_by_mistake" in claims.found(text)
    assert advice.scheme_of(text, [], "") == "reversal"


def test_what_the_reader_saw_in_their_balance_decides_a_credit_notice_both_ways():
    notice = "Vous avez reçu 25 000 FCFA de NKENG PAUL. Nouveau solde : 26 300 FCFA. Merci d'utiliser nos services."
    seen = agents.run_check(notice, language="en", persist=False, echo=False, context={"answers": {"money_received": "yes"}})
    assert seen["verdict"] == "looks_genuine" and "real" in seen["headline"]
    assert not any("look at your balance" in s for s in seen["do_now"])  # they already did
    assert not any(q["id"] == "money_received" for q in seen["asks_back"])
    unseen = agents.run_check(notice, language="en", persist=False, echo=False, context={"answers": {"money_received": "no"}})
    assert unseen["verdict"] == "scam"


def test_real_money_does_not_clear_a_request_to_send_it_back():
    text = "Je vous ai envoyé 25 000 FCFA par erreur, c'était pour mon frère. Renvoyez-les au 677 00 00 00 svp."
    card = agents.run_check(text, language="en", persist=False, echo=False, context={"answers": {"sent_by_mistake": "yes"}})
    assert card["verdict"] == "scam"
