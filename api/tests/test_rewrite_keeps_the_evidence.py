"""The hosted model rewords each finding. The evidence stays ours: a rewording that adds or drops a number is not shown."""
from checkam.agents import rewrite_of

FOUND = "L'adresse copie le nom Orange avec une lettre changée, ajoutée ou doublée (le leur finit par orange.cm)"


def test_a_list_number_in_front_is_taken_off():
    """Seen live on 23 Dec 2026: "1 Il prétend venir d'Orange..." The model numbered the findings."""
    plain = "L'adresse copie le nom Orange avec une lettre changée ajoutée ou doublée (le leur finit par orange.cm)"
    for mark in ("1 ", "2. ", "3) ", "- "):
        assert rewrite_of(FOUND, mark + plain, "fr") == plain


def test_a_number_the_evidence_does_not_have_is_refused():
    assert rewrite_of("It asks you to send money to a number nobody has reported.", "It asks you to send 5000 FCFA to a stranger.", "en") == ""


def test_a_number_from_the_evidence_must_stay():
    assert rewrite_of("The site was created only 8 days ago.", "The site is very new.", "en") == ""
    assert rewrite_of("The site was created only 8 days ago.", "This site is only 8 days old.", "en") == "This site is only 8 days old."


def test_nothing_written_is_nothing_shown():
    assert rewrite_of(FOUND, "", "fr") == "" and rewrite_of(FOUND, None, "fr") == ""
