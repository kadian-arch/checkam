from checkam import agents
from checkam.wording import typeset_fr

NB = " "


def test_marks_get_a_non_breaking_space_and_links_times_codes_stay():
    assert typeset_fr("Attention : ne payez rien !") == f"Attention{NB}: ne payez rien{NB}!"
    assert typeset_fr("Vraiment?") == f"Vraiment{NB}?"
    assert typeset_fr("« arnaque »") == f"«{NB}arnaque{NB}»"
    assert typeset_fr("Voir https://mtn.cm/aide à 10:30 ou tapez *126#") == "Voir https://mtn.cm/aide à 10:30 ou tapez *126#"
    assert typeset_fr(typeset_fr("Oui : non ?")) == typeset_fr("Oui : non ?")


def test_a_french_answer_has_no_plain_space_before_a_mark():
    card = agents.run_check("Bonjour, je vous ai envoyé 25000 FCFA par erreur sur votre compte Mobile Money. Renvoyez vite svp, mon enfant est malade.",
                            persist=False, echo=False)
    assert card["language"] == "fr"
    texts = [card["headline"], card["explain"], *card["do_now"], *card["dont"], *[w["text"] for w in card["why"]]]
    for t in texts:
        for mark in ":;?!":
            assert f" {mark}" not in t, t


def test_que_is_shortened_before_a_vowel():
    assert typeset_fr("ce que aucun opérateur ne fait, jusque à ce que il paie") == "ce qu'aucun opérateur ne fait, jusqu'à ce qu'il paie"
    assert typeset_fr("que les agents") == "que les agents"
