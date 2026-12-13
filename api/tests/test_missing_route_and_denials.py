"""Two mechanisms found on messages the system had not seen before: a message that points at a number the
reader left out was cleared as "gives no number to pay", and official denials of fake recruitments were flagged as fakes."""
import pytest

from checkam import agents

FLAGGED = ("scam", "suspicious")


def card(text, sender=""):
    return agents.run_check(text, sender=sender, persist=False, echo=False)


@pytest.mark.parametrize("text", [
    "Il faut envoyer 40.000 Fcfa à ce numéro avant demain pour que la prière commence",
    "The spirits showed me your name. Send 25,000 FCFA to this number so that the work can start",
    "You have won a bonus of 150,000 FCFA. Contact the reception through the following number to claim the money",
    "Offre Orange : 50 Go gratuits pendant 6 mois ! Cliquez sur ce lien et entrez vos identifiants",
])
def test_a_number_that_is_mentioned_but_not_shown_is_never_cleared(text):
    c = card(text)
    assert c["verdict"] in FLAGGED
    assert any(f["tool"] == "missing_route" for f in c["findings"])


def test_ordinary_sentences_about_a_number_are_left_alone():
    for text in ("I have saved this number, thank you", "Mon frere, ce compte rendu est bien ecrit, bravo", "The house number is on the gate, see you at 5"):
        assert not agents.missing_route(text)


def test_the_number_in_the_text_is_not_missing():
    c = card("Send 25,000 FCFA to this number 677001122 so that the work can start")
    assert not any(f["tool"] == "missing_route" for f in c["findings"])


@pytest.mark.parametrize("text", [
    "L'Université de Buea n'est en aucun cas à l'origine de l'avis de recrutement de 900 agents qui circule sur WhatsApp. Il s'agit d'un faux communiqué.",
    "Camtel informs the public that the recruitment notice going round on Facebook is a fake notice. Camtel has not launched any recruitment.",
])
def test_an_official_denial_is_not_flagged(text):
    assert card(text)["verdict"] not in FLAGGED


@pytest.mark.parametrize("text", [
    "Ignorez les faux communiqués. Le vrai recrutement de 900 agents de Camtel : envoyez vos dossiers à camtel.recrute@gmail.com",
    "Attention aux faux communiqués. L'Université de Buea recrute 900 agents dans toutes les villes du pays",
    "Do not believe the fake notices. MTN Cameroon is recruiting 500 youths, apply on bit.ly/mtn-jobs-cm",
    "Ce n'est pas un faux recrutement : Camtel recrute 900 jeunes dans toutes les villes du Cameroun",
])
def test_a_fake_that_borrows_the_tone_of_a_denial_is_never_cleared(text):
    assert card(text)["verdict"] != "looks_genuine"


def test_an_operator_notice_with_a_free_mailbox_does_not_depend_on_the_sender():
    c = card("Le vrai recrutement de 900 agents de Camtel : envoyez vos dossiers à camtel.recrute@gmail.com")
    assert c["verdict"] in FLAGGED


def test_borrowed_authority_is_a_claim_to_check():
    c = card("Sur hautes instructions du Président de la République, un forum des jeunes est organisé dans toutes les régions")
    assert c["verdict"] != "looks_genuine"


def test_receipts_and_written_examples_are_never_scam_wording():
    """A victim's own transfer receipt is the operator's wording, and an example was written by us: neither is what a scammer sent."""
    rows = agents._scam_messages(agents.Trace(echo=False))
    ids = {r["id"] for r in agents.data().sql(f"SELECT id FROM {agents.DB}.messages WHERE text_type = 'receipt' OR origin = 'example'")}
    assert rows and not ids & {r["id"] for r in rows}
