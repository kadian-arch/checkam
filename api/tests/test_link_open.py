"""Opening a link for the reader: what it may reach, what the page is judged on, and who owns a form. Nothing leaves the machine."""
import base64
import socket
import uuid

import pytest

from checkam import agents, privacy
from checkam.adapters import linkcheck, linkopen

MTN, OTHER = "c9b9cb50-3644-4db4-a267-fa84df2f4ceb", "11111111-2222-3333-4444-555555555555"
AGES = {"forms.cloud.microsoft": 900, "docs.google.com": 9000, "bit.ly": 6000, "mtn.cm": 2700, "old-school.org": 4000}


def form(owner):
    ident = base64.urlsafe_b64encode(uuid.UUID(owner).bytes_le + bytes(range(40))).decode().rstrip("=")
    return f"https://forms.cloud.microsoft/Pages/ResponsePage.aspx?id={ident}&origin=QRCode"


def page(final, **k):
    return {"ok": True, "final": final, "hops": 0, "text": "", "password": False, "secret": False, "fields": 0, "app": False, **k}


@pytest.fixture
def web(monkeypatch):
    """A small pretend web: address -> the page it opens."""
    pages = {}
    monkeypatch.setenv("CHECKAM_OPEN_LINKS", "1")
    monkeypatch.setattr(linkcheck, "enabled", lambda: True)
    monkeypatch.setattr(linkcheck, "prefetch", lambda hosts: None)
    monkeypatch.setattr(linkcheck, "age_days", lambda host, budget=5.0: AGES.get(host))
    monkeypatch.setattr(linkopen, "prefetch", lambda urls: None)
    monkeypatch.setattr(linkopen, "visit", lambda url, trace=None, budget=7.0: pages.get(url))
    monkeypatch.setattr(linkopen, "organisation", lambda d: {"mtn.com": MTN}.get(d))
    return pages


def check(text):
    return agents.run_check(text, persist=False, echo=False)


JOB = "MTN needs applicants for several roles. To apply, scan the QR Code or open {}"


def test_a_form_made_inside_the_company_it_speaks_for_is_not_called_a_scam(web):
    card = check(JOB.format(form(MTN)))
    assert card["verdict"] in ("looks_genuine", "cant_tell") and "own Microsoft account" in str(card["why"])


@pytest.mark.parametrize("link", [form(OTHER), form(linkopen.MS_PERSONAL), "https://docs.google.com/forms/d/e/1FAI/viewform"])
def test_the_same_words_with_a_form_nobody_can_tie_to_the_company_stay_a_warning(web, link):
    assert check(JOB.format(link))["verdict"] in ("suspicious", "scam")


@pytest.mark.parametrize("extra", [" Pay 5000 FCFA to 677123456 before.", " Send your PIN to 677123456.", " Also register on https://mtn-jobs.xyz"])
def test_a_genuine_form_does_not_excuse_what_else_the_message_asks(web, extra):
    assert check(JOB.format(form(MTN)) + extra)["verdict"] in ("suspicious", "scam")


def test_a_short_link_is_judged_on_where_it_ends(web):
    web["https://bit.ly/a"] = page("https://mtn.cm/offres")
    web["https://bit.ly/b"] = page("https://mtn-cadeau.xyz/win")
    say = "MTN : choisissez votre nouveau forfait ici https://bit.ly/{}"
    good, bad = check(say.format("a")), check(say.format("b"))
    assert good["verdict"] not in ("scam", "suspicious") and bad["verdict"] in ("scam", "suspicious")
    assert "mtn-cadeau.xyz" in str(bad["why"])


@pytest.mark.parametrize("found", [{"secret": True}, {"app": True}, {"text": "Entrez votre code secret pour continuer. Donnez votre code PIN"}])
def test_what_the_page_asks_counts_even_when_the_message_asks_nothing(web, found):
    web["https://monsite-aide.com/x"] = page("https://monsite-aide.com/x", **found)
    assert check("Bonjour, regarde https://monsite-aide.com/x")["verdict"] in ("scam", "suspicious")


def test_a_login_page_on_a_site_that_has_existed_for_years_is_not_held_against_it(web):
    web["https://old-school.org/results"] = page("https://old-school.org/results", password=True, secret=True)
    assert check("Les résultats sont sur https://old-school.org/results")["verdict"] not in ("scam", "suspicious")


# ---------------------------------------------------------------- the visit itself
@pytest.mark.parametrize("ip", ["127.0.0.1", "10.0.0.5", "192.168.1.1", "169.254.169.254", "100.64.0.1", "0.0.0.0", "224.0.0.1"])
def test_a_private_address_is_never_reached_however_it_is_named(monkeypatch, ip):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 0)), (2, 1, 6, "", (ip, 0))])
    monkeypatch.setattr(linkopen.httpx, "Client", lambda **k: pytest.fail("a connection was attempted"))
    assert linkopen._visit("https://innocent.example/")["ok"] is False


@pytest.mark.parametrize("url", ["ftp://a.com/x", "https://a.com:8443/", "https://user:pw@a.com/", "file:///etc/passwd"])
def test_odd_addresses_are_refused_before_any_lookup(monkeypatch, url):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: pytest.fail("looked up"))
    assert linkopen._visit(url)["ok"] is False


def test_every_redirect_is_checked_again_and_they_are_limited(monkeypatch):
    asked = []
    monkeypatch.setattr(linkopen, "_get", lambda url, left: asked.append(url) or (302, {"location": f"/{len(asked)}"}, b""))
    linkopen._visit("https://loop.example/")
    assert len(asked) == linkopen.HOPS + 1


def test_the_page_is_read_for_what_it_asks_and_its_scripts_are_ignored(monkeypatch):
    body = b"<title>t</title><script>code secret</script><p>Bonjour</p><input type=hidden name=pin><input type=password name=a><input name='code_secret'>"
    monkeypatch.setattr(linkopen, "_get", lambda url, left: (200, {}, body))
    p = linkopen._visit("https://x.example/")
    assert p["ok"] and p["password"] and p["secret"] and p["fields"] == 2 and p["text"] == "Bonjour"


@pytest.mark.parametrize("url", ["https://x.com/unsubscribe?u=1", "https://x.com/reset?token=abc", "https://x.com/confirm/0123456789abcdef0123"])
def test_an_address_that_would_act_for_the_reader_is_not_opened(monkeypatch, url):
    monkeypatch.setenv("CHECKAM_OPEN_LINKS", "1")
    monkeypatch.setattr(linkopen, "_visit", lambda u: pytest.fail("opened"))
    assert linkopen.visit(url) is None


# ---------------------------------------------------------------- endings and names
def test_only_endings_that_check_who_registers_count_as_closed():
    assert all(linkcheck.closed(h) for h in ("minesup.gov.cm", "www.gov.uk", "state.gov", "ox.ac.uk", "who.int"))
    assert not any(linkcheck.closed(h) for h in ("mtn.cm", "bourse.cm", "minesup-gov.cm", "gov.cm.example.com", "mygov.com", "a.org"))


def test_a_name_inside_the_address_alone_is_not_a_claim():
    f = agents.intake("https://aide-mtn.example.com/x", agents.Trace(echo=False))
    assert agents._claim(agents.Case("r", "", f)) is None
    f = agents.intake("MTN : https://aide.example.com/x", agents.Trace(echo=False))
    assert agents._claim(agents.Case("r", "", f))[0] == "MTN"


def test_the_full_address_is_kept_out_of_the_facts():
    a = form(MTN)
    assert list(privacy.addresses("Apply: " + a)) == ["forms.cloud.microsoft"]
    assert a not in str(privacy.extract("Apply: " + a)["links"])
