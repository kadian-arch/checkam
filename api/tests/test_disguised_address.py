"""An address that shows one site before an @ and opens another after it: the browser goes to the second.
Invented messages only."""
import pytest

from checkam import agents, privacy


def test_the_address_is_read_the_way_a_browser_reads_it():
    e = privacy.extract("MTN MoMo security: verify now https://mtn.cm@login-verif.net/momo to avoid suspension")
    assert e["links"] == ["login-verif.net"] and e["email_domains"] == [] and e["official_links"] == []
    assert e["disguised_links"] == [{"shows": "mtn.cm", "opens": "login-verif.net"}]


def test_an_email_address_is_not_a_disguised_link():
    e = privacy.extract("Ecrivez a recrutement@entreprise.cm ou visitez https://www.mtn.cm")
    assert e["disguised_links"] == [] and e["email_domains"] == ["entreprise.cm"]


@pytest.mark.parametrize("text", [
    "MTN MoMo security: verify now https://mtn.cm@login-verif.net/momo to avoid suspension",
    "Orange Money: votre compte est en attente. Activez-le sur https://www.orange.cm@185.22.10.4/activation",
    "Your parcel is held at customs. Track it on https://douanes.cm@track-colis.net/cm",
])
def test_a_disguised_address_is_never_cleared(text):
    c = agents.run_check(text, persist=False, echo=False)
    assert c["verdict"] in ("scam", "suspicious"), c["verdict"]
    assert any("@" in (w["text"] if isinstance(w, dict) else str(w)) for w in c["why"])


@pytest.mark.parametrize("host", ["\u043erange-money.cm", "m\u0442n.cm", "xn--mtn-cm-9ya.com", "m\u0144n.cm"])
def test_look_alike_letters_in_an_address_are_named(host):
    from checkam.adapters import linkcheck
    assert any(w == "strong" and "foreign letters" in en for w, en, _ in linkcheck.shape(host))


def test_a_look_alike_is_read_as_the_brand_it_copies():
    from checkam.adapters import linkcheck
    said = " ".join(en for _, en, _ in linkcheck.shape("\u043erange-money.cm"))
    assert "Orange" in said


def test_plain_addresses_are_not_look_alikes():
    from checkam.adapters import linkcheck
    for host in ("orange.cm", "mtn.cm", "minesup.gov.cm", "campuschina.org"):
        assert not any("foreign letters" in en for _, en, _ in linkcheck.shape(host))


@pytest.mark.parametrize("host", ["mtnn.cm", "orrange.cm", "oragne-money.com", "0range.cm", "ecobanc.com", "facebok.com", "paypa1.com"])
def test_a_brand_misspelt_by_one_keystroke_is_named(host):
    from checkam.adapters import linkcheck
    assert any(w == "strong" and ("copies the name" in en or "contains the name" in en) for w, en, _ in linkcheck.shape(host)), host


@pytest.mark.parametrize("host", ["mtv.com", "range.com", "arange.fr", "neo.com", "orange.cm", "mtn.cm", "eneo.cm", "made.com"])
def test_ordinary_words_are_not_copies(host):
    from checkam.adapters import linkcheck
    assert not any("copies the name" in en for _, en, _ in linkcheck.shape(host)), host
