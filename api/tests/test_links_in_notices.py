"""What a link proves. Pointing to somebody else's site is not pretending to be on it, and an old site is an ordinary page,
unless the page sits on a free builder, opens a chat, copies a name or comes with a demand. No lookups leave the machine."""
import pytest

from checkam import agents
from checkam.adapters import linkcheck

AGES = {"campuschina.org": 5700, "cscac.cn": 4000, "scholarshipregion.com": 2500, "whatsapp.com": 6900, "bourses-cm.com": 20,
        "docs.google.com": 9000, "google.com": 9000, "wa.me": 6000, "mtn-cadeau.com": 3000}

NOTICE = ("REPUBLIQUE DU CAMEROUN\nMINISTERE DE L'ENSEIGNEMENT SUPERIEUR\nCOMMUNIQUE INTERNE\nLe Ministre d'Etat, Ministre de l'Enseignement Supérieur communique : "
          "la République Populaire de Chine offre 06 bourses de licence. Les candidats passent l'examen CSCA. Informations : {}")


@pytest.fixture(autouse=True)
def ages(monkeypatch):
    monkeypatch.setattr(linkcheck, "enabled", lambda: True)
    monkeypatch.setattr(linkcheck, "prefetch", lambda hosts: None)
    monkeypatch.setattr(linkcheck, "age_days", lambda host, budget=5.0: AGES.get(host))


def verdict(text, **k):
    return agents.run_check(text, persist=False, echo=False, **k)["verdict"]


def test_a_ministry_notice_that_names_its_partners_sites_is_not_accused():
    assert verdict(NOTICE.format("https://www.campuschina.org et https://www.cscac.cn")) == "cant_tell"


@pytest.mark.parametrize("link", ["https://bourses-cm.com", "https://docs.google.com/forms/d/1", "https://wa.me/message/X"])
def test_the_same_notice_with_a_new_site_a_free_form_or_a_chat_is_flagged(link):
    assert verdict(NOTICE.format(link)) in ("scam", "suspicious")


def test_the_same_notice_that_asks_for_a_fee_is_flagged():
    assert verdict(NOTICE.format("https://www.campuschina.org") + " Frais de dossier : envoyez 15000 FCFA au 677123456") in ("scam", "suspicious")


def test_a_scholarship_post_on_an_old_site_does_not_depend_on_the_order_of_its_links():
    post = "SCHOLARSHIP AWARD FOR AFRICANS\nThe Foundation supports female undergraduates.\nClick here to apply: {}\nFollow us: {}"
    a, b = "https://www.scholarshipregion.com/waaw/", "https://whatsapp.com/channel/abc"
    assert verdict(post.format(a, b)) == verdict(post.format(b, a)) == "cant_tell"


def test_an_old_address_that_copies_a_name_still_counts():
    assert verdict("MTN vous informe : cliquez ici pour recevoir votre cadeau https://mtn-cadeau.com") in ("scam", "suspicious")


def test_your_name_on_a_thing_is_not_a_request_for_your_name():
    f = agents.ASKS["personal_info"]
    import re
    assert not re.search(f, "Imagine a water well with YOUR NAME on it! Subscribe from 237F")
    assert re.search(f, "Send me your momo number and the name on it")


@pytest.mark.parametrize("text", ["Congratulations, you just won an MTN Say Yes BONUS. Dial *237# to discover and activate it.",
                                  "Yello Agent! Atteins 100% des obj depot MoMo. Top15/jour de ta region: gagne 750F-2000F."])
def test_an_operator_prize_that_leads_nowhere_depends_on_who_sent_it(text):
    card = agents.run_check(text, persist=False, echo=False)
    assert card["verdict"] == "cant_tell" and "sender" in str(card["why"]).lower() + str(card).lower()


@pytest.mark.parametrize("text", ["Congratulations, you just won an MTN BONUS of 500000 FCFA. Call 677123456 to receive it.",
                                  "Félicitations vous avez gagné 500000 FCFA MTN. Cliquez ici https://bourses-cm.com",
                                  "MTN Cameroon offre 10 000 FCFA à toute personne souscrivant au code #237#",
                                  "MTN: you have received 500000 FCFA. New balance: 512000 FCFA."])
def test_a_prize_that_leads_to_a_person_or_a_fake_credit_is_still_flagged(text):
    assert verdict(text) in ("scam", "suspicious")


def test_site_age_comes_from_the_older_registry_where_the_new_one_has_no_answer(monkeypatch):
    asked = []
    monkeypatch.setattr(linkcheck, "_whois", lambda server, q: asked.append(server) or ("whois:  whois.nic.cm\n" if q == "cm" else "Domain Name: x.cm\nCreation Date: 2019-05-05T13:55:04Z\n"))
    monkeypatch.setattr(linkcheck, "_whois_server", {})
    assert linkcheck._born_whois("mtn.cm").year == 2019 and asked == ["whois.iana.org", "whois.nic.cm"]
    for line in ("Registration Time: 2015-12-24 11:04:38", "created:     2011-03-02", "Registered on: 2020-01-05"):
        assert linkcheck.CREATED.search("Registrar: x\n" + line), line
