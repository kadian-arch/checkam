"""Reports in English and French, and email that starts only when the holder of the address says so."""
import ast
import inspect
import re

import pytest
from fastapi.testclient import TestClient

from checkam import notifier, reports, security, store, weekly
from checkam.app import app

client = TestClient(app)
PW = "a long enough passphrase"


def sign_in(email, role="regulator", org="ANTIC"):
    store.add_analyst(email, PW, email.split("@")[0], org, role=role)
    security._hits.clear()
    return {"Authorization": "Bearer " + store.make_token(email)}


def saved(cid, created, scheme="reversal"):
    store.save_check({"id": cid, "created": created + "T10:00:00+00:00", "masked_text": "send back to [PHONE]", "verdict": "scam", "confidence": 0.9, "language": "en", "numbers": ["zzlg01"],
                      "links": ["lang-example.xyz"], "scam_types": [], "campaign_id": None, "run_id": "r", "channel": "text", "operator": "nexttel", "amount_fcfa": 1250000, "scheme": scheme})


def words(rep):
    return " ".join([rep.title, rep.subject, rep.audience] + [b.text for b in rep.blocks] + [str(c) for b in rep.blocks for row in b.rows for c in row])


ENGLISH = re.compile(r"\b(the|week|people|message was|asked|scams?|seen|phone|number|answer given|kind|checked|genuine|report)\b", re.I)


@pytest.fixture
def mailbox(monkeypatch):
    """A mail server that keeps what it is given."""
    out = []
    monkeypatch.setenv("CHECKAM_SMTP_HOST", "mail.example")
    monkeypatch.setenv("CHECKAM_MAIL_FROM", "hello@mail.example")
    monkeypatch.setattr(notifier.Smtp, "send", lambda self, audience, emails, subject, plain, page: out.extend((e, subject, plain, page) for e in emails))
    return out


def turn_on(headers, mailbox, lang="en"):
    assert client.post("/analyst/mail/code", json={"lang": lang}, headers=headers).status_code == 200
    code = re.search(r"\b\d{6}\b", mailbox[-1][2]).group()
    assert client.post("/analyst/mail/confirm", json={"code": code}, headers=headers).status_code == 200


def test_every_kind_of_report_is_fully_french():
    saved("C-aa320001", "2032-03-02")
    made = [reports.weekly("ART", "nexttel", "2032-03-08", "fr"), reports.period(366, "nexttel", "fr"), reports.case_file("zzlg01", "number", "", "fr"), reports.check_report("C-aa320001", "fr")]
    for rep in made:
        # the message itself, and the English half of the public warning, stay as they are
        text = words(rep).replace("send back to [PHONE]", "")
        text = re.sub(r"Beware of .*?(?=Périmètre et limites)", "", text)
        assert not ENGLISH.search(text), (rep.kind, ENGLISH.search(text).group(), text)
    text = words(made[0])
    assert "Du 1er mars 2032 au 7 mars 2032" in text and "1 250 000 FCFA" in text
    assert text.index("Attention :") < text.index("Beware of")  # the reader's language first


def test_every_fixed_sentence_of_the_page_has_a_french_side():
    """In the renderer, a sentence drawn on the page must go through Words: a bare English one would show up in a French report."""
    for node in ast.walk(ast.parse(inspect.getsource(reports.PdfRenderer))):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "Paragraph" and isinstance(node.args[0], ast.Constant):
            raise AssertionError(node.args[0].value)


def test_the_language_asked_for_is_the_language_issued():
    h = sign_in("lang@reports2.example")
    r = client.post("/analyst/reports", json={"kind": "period", "days": 7, "lang": "fr"}, headers=h)
    assert r.status_code == 200 and r.content[:5] == b"%PDF-"
    row = store.report_get(r.headers["x-report-id"])
    assert row["lang"] == "fr" and row["subject"].startswith("Les 7 derniers jours")
    assert client.post("/analyst/reports", json={"kind": "period", "lang": "de"}, headers=h).status_code == 422


def test_the_weekly_report_is_made_once_in_each_language(monkeypatch):
    from datetime import datetime, timezone
    store.add_analyst("w@weekly2.example", PW, "W", "Delegation Two", role="regulator")
    mine_only = [o for o in weekly.organisations() if o.org == "Delegation Two"]
    monkeypatch.setattr(weekly, "organisations", lambda: mine_only)  # the other tests share this database
    monkeypatch.setattr(store, "now", lambda: "2032-03-08T07:00:00+00:00")
    said = []
    now = datetime(2032, 3, 8, 8, tzinfo=timezone.utc)
    weekly.run(tell=lambda a, t, link="", fr="", notices=None: said.append((a, t, fr)), now=now)
    mine = [r for r in store.reports_list("Delegation Two") if r["kind"] == "weekly"]
    assert sorted(r["lang"] for r in mine) == ["en", "fr"]
    told = [x for x in said if x[0] == "org:delegation two"]
    assert len(told) == 1 and "1 to 7 March 2032" in told[0][1] and "du 1er au 7 mars 2032" in told[0][2]
    assert weekly.run(tell=lambda *a, **k: None, now=now) == []


def test_an_address_nobody_confirmed_receives_nothing(mailbox):
    sign_in("stranger@mail2.example", org="Org Silent")
    notifier.dispatch("org:org silent", "hello", wait=True)
    assert mailbox == []


def test_mail_starts_with_the_code_follows_the_language_and_stops_on_request(mailbox):
    h = sign_in("holder@mail2.example", org="Org Heard")
    turn_on(h, mailbox, "fr")
    assert client.get("/analyst/mail", headers=h).json() == {"available": True, "email": "holder@mail2.example", "on": True, "lang": "fr"}
    mailbox.clear()
    notifier.dispatch("org:org heard", "Your report is ready", fr="Votre rapport est prêt", wait=True)
    (to, subject, plain, page), = mailbox
    assert to == "holder@mail2.example" and subject == "CheckAm: Votre rapport est prêt" and "Ouvrir l'espace" in page.replace("&#x27;", "'") and "Connectez-vous" in plain
    client.post("/analyst/mail/lang", json={"lang": "en"}, headers=h)
    notifier.dispatch("org:org heard", "Your report is ready", fr="Votre rapport est prêt", wait=True)
    assert mailbox[-1][1] == "CheckAm: Your report is ready"
    client.post("/analyst/mail/off", headers=h)
    n = len(mailbox)
    notifier.dispatch("org:org heard", "again", wait=True)
    assert len(mailbox) == n


def test_a_code_cannot_be_guessed_and_dies_with_the_account(mailbox):
    h = sign_in("guess@mail2.example")
    code = store.mail_code_issue("guess@mail2.example", "en")
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(store.MAIL_TRIES):
        assert client.post("/analyst/mail/confirm", json={"code": wrong}, headers=h).status_code == 400
    assert client.post("/analyst/mail/confirm", json={"code": code}, headers=h).status_code == 400  # right, but too late
    turn_on(h, mailbox)
    store.delete_analyst("guess@mail2.example")
    assert store.mail_pref("guess@mail2.example")["on"] is False


def test_codes_are_limited_and_the_shared_judge_account_has_no_mail(mailbox):
    h = sign_in("many@mail2.example")
    answers = [client.post("/analyst/mail/code", json={"lang": "en"}, headers=h).status_code for _ in range(4)]
    assert answers == [200, 200, 200, 429]
    assert client.post("/analyst/mail/code", json={"lang": "en"}, headers=sign_in("judge@mail2.example", "judge", "Public")).status_code == 403
    assert client.get("/analyst/mail").status_code == 401


def test_an_email_never_quotes_what_a_person_wrote(mailbox):
    h = sign_in("boss@mail2.example", "admin", "CheckAm")
    turn_on(h, mailbox)
    mailbox.clear()
    import threading
    before = set(threading.enumerate())
    client.post("/feedback", json={"kind": "bug", "message": "my private story zzprivate"})
    for t in set(threading.enumerate()) - before:
        t.join(5)
    assert mailbox and not any("zzprivate" in x for m in mailbox for x in m)


def test_the_message_on_the_wire_is_complete_and_its_headers_cannot_be_broken():
    plain, page = notifier.render("Alert <b>", lang="fr")
    m = notifier.Smtp.message("hello@mail.example", "to@mail.example", "CheckAm: one\r\nBcc: other@mail.example", plain, page)
    assert m["Bcc"] is None and "\n" not in m["Subject"] and m["Date"] and m["Message-ID"].endswith("@checkam.me>")
    kinds = [p.get_content_type() for p in m.walk()]
    assert kinds == ["multipart/alternative", "text/plain", "multipart/related", "text/html", "image/png"]
    assert "cid:checkam-logo" in page and "&lt;b&gt;" in page and 'lang="fr"' in page


def test_a_person_who_opens_the_confirm_address_gets_a_page_and_a_program_gets_the_record():
    h = sign_in("page@reports2.example")
    rid = client.post("/analyst/reports", json={"kind": "period", "days": 7}, headers=h).headers["x-report-id"]
    sha = store.report_get(rid)["sha256"]
    page = client.get(f"/verify/report/{rid}?sha={sha}", headers={"Accept": "text/html", "Accept-Language": "fr-CM"})
    assert "Ce rapport est authentique" in page.text and page.headers["content-type"].startswith("text/html")
    assert "could not be confirmed" in client.get(f"/verify/report/{rid}?sha={'0' * 64}", headers={"Accept": "text/html"}).text
    assert client.get(f"/verify/report/{rid}?sha={sha}").json()["genuine"] is True
