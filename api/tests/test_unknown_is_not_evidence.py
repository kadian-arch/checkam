"""What a check could not learn counts neither way. A registry that does not answer, or fails, must never make a verdict
harsher than the real answer would have, and must never add trust either. A sender name is what the message says about
itself: it can be spoofed, so it never excuses a demand for a code, a PIN or money. No lookups leave the machine."""
import pytest

from checkam import agents
from checkam.adapters import linkcheck

SEVERITY = {"looks_genuine": 0, "cant_tell": 1, "suspicious": 2, "scam": 3}

# invented messages, genuine and scam, each with a link the registry is asked about
MESSAGES = [
    "REPUBLIQUE DU CAMEROUN\nMINISTERE DE L'ENSEIGNEMENT SUPERIEUR\nCOMMUNIQUE\nLe Ministre communique : la Chine offre 06 bourses de licence. "
    "Informations : https://www.cscac.cn",
    "MINISTRY OF PUBLIC HEALTH\nPRESS RELEASE\nThe vaccination campaign starts on Monday in all health districts. Details: https://www.who.int",
    "Dear customer, your MoMo statement for November is ready. See our fees at https://www.mtn.cm/momo",
    "Before you buy a phone, check that it is registered on https://phonecheck-cm.cm. Dial *#06# to see its IMEI number.",
    "Nouveau ! Ecoutez les meilleurs titres de l'annee sur https://www.musique-box.cm pour 250F/30J. Repondez 11 pour vous abonner.",
    "Northlake University announces 20 graduate scholarships for African students. Read the call at https://www.northlake-univ.org",
    "MTN MoMo: votre compte sera bloque. Confirmez votre code PIN ici https://momo-verif.com avant 18h",
    "Congratulations! You won 500 000 FCFA from Orange. Send 5000 FCFA fees to 677123456 then claim at https://orange-prix.net",
]

OLD, NEW = 4000, 20


def _run(monkeypatch, age, text, sender=""):
    monkeypatch.setattr(linkcheck, "enabled", lambda: True)
    monkeypatch.setattr(linkcheck, "prefetch", lambda hosts: None)
    monkeypatch.setattr(linkcheck, "age_days", lambda host, budget=5.0: age)
    return agents.run_check(text, sender=sender, persist=False, echo=False)


@pytest.mark.parametrize("text", MESSAGES)
def test_a_silent_registry_is_never_harsher_than_an_old_site(monkeypatch, text):
    silent = SEVERITY[_run(monkeypatch, None, text)["verdict"]]
    old = SEVERITY[_run(monkeypatch, OLD, text)["verdict"]]
    # not knowing may leave us unsure, never more accusing than the innocent answer
    assert silent <= max(old, SEVERITY["cant_tell"])


@pytest.mark.parametrize("text", MESSAGES)
def test_a_silent_registry_gives_no_trust(monkeypatch, text):
    c = _run(monkeypatch, None, text)
    said = " ".join(f.get("en", "") if isinstance(f, dict) else str(f) for f in c.get("why", []))
    assert "has existed for" not in said
    assert SEVERITY[c["verdict"]] >= SEVERITY[_run(monkeypatch, OLD, text)["verdict"]] or c["verdict"] == "cant_tell"


@pytest.mark.parametrize("text", MESSAGES + [
    "Congratulations, your Orange Money account is ready. Enjoy the best rates: https://rates-cm.click/ref and enter your referrer code.",
    "Getty invites applications for 2027 graduate internships, grant of 52,500 dollars. Apply on https://www.jobs-and-grants.com/getty",
])
def test_what_a_silent_registry_could_not_learn_counts_neither_way(monkeypatch, text):
    # the verdict with no answer lies between the verdict for an old site and the one for a new site
    lo, hi = sorted((SEVERITY[_run(monkeypatch, OLD, text)["verdict"]], SEVERITY[_run(monkeypatch, NEW, text)["verdict"]]))
    silent = _run(monkeypatch, None, text)["verdict"]
    assert lo <= SEVERITY[silent] <= hi or silent == "cant_tell", silent


@pytest.mark.parametrize("text", MESSAGES[6:])
def test_a_scam_stays_flagged_whatever_the_registry_says(monkeypatch, text):
    for age in (None, OLD, NEW):
        assert _run(monkeypatch, age, text)["verdict"] in ("scam", "suspicious")


@pytest.mark.parametrize("sender", ["MTN MoMo", "MobileMoney", "OrangeMoney", "Orange"])
def test_an_operator_sender_name_never_excuses_asking_for_the_code(monkeypatch, sender):
    text = "Votre compte Mobile Money est suspendu. Pour le reactiver, envoyez votre code PIN par SMS au 677123456"
    assert _run(monkeypatch, None, text, sender)["verdict"] in ("scam", "suspicious")


@pytest.mark.parametrize("sender", ["MTN MoMo", "OrangeMoney"])
def test_an_operator_sender_name_never_excuses_a_fee_for_a_prize(monkeypatch, sender):
    text = "Felicitations! Vous avez gagne 300 000 FCFA. Pour recevoir vos gains, payez 5 000 FCFA de frais au 699887766"
    assert _run(monkeypatch, None, text, sender)["verdict"] in ("scam", "suspicious")
