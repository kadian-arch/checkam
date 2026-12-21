"""A weekly report is read by fraud managers and officials, not engineers: it follows the usual layout of a fraud intelligence report,
marks its handling (TLP), writes web addresses so they cannot be clicked, quotes short clean extracts, and is verified with a short code
or a QR code instead of printed hashes and signatures."""
from fastapi.testclient import TestClient

from checkam import reports, store
from checkam.app import app

client = TestClient(app)
MONDAY = "2033-05-09"


def saved(cid, day, operator, verdict="scam", scheme="prize", text="You WON 500 000 FCFA, send 5 000 FCFA fee", links=(), numbers=("zzpr01",)):
    store.save_check({"id": cid, "created": f"{day}T10:00:00Z", "masked_text": text, "verdict": verdict, "confidence": 0.9, "language": "en", "numbers": list(numbers),
                      "links": list(links), "scam_types": [], "campaign_id": None, "run_id": "r", "channel": "text", "operator": operator, "amount_fcfa": 5000, "scheme": scheme})


def words(rep):
    return " ".join([rep.title, rep.subject] + [b.text for b in rep.blocks] + [str(x) for b in rep.blocks for row in b.rows for x in row])


def test_the_sections_are_those_of_a_fraud_intelligence_report():
    saved("C-ab330001", "2033-05-03", "mtn")
    heads = [b.text for b in reports.weekly("MTN: Fraud desk", "mtn", MONDAY).blocks if b.kind == "heading"]
    assert heads[:4] == ["Key findings", "Activity", "Fraud types", "Indicators"]
    assert "Recommended actions" in heads and heads[-1] == "Scope and limits"


def test_web_addresses_are_defanged_and_extracts_are_cut_cleanly():
    long = "Join our group now and earn daily. " * 12 + "https://bad-example.buzz/x"
    saved("C-ab330002", "2033-05-04", "orange", scheme="investment", text=long, links=("bad-example.buzz",), numbers=())
    text = words(reports.weekly("Orange", "orange", MONDAY))
    assert "bad-example[.]buzz" in text and "bad-example.buzz" not in text
    ex = [r[2] for b in reports.weekly("Orange", "orange", MONDAY).blocks if b.kind == "table" for r in b.rows if r[2:] and "Join our group" in r[2]][0]
    assert len(ex) <= 225 and ex.endswith("…") and ex[-3] in ".y"  # ends on a whole sentence


def test_unclassified_fraud_is_counted_so_the_types_add_up():
    saved("C-ab330003", "2033-05-05", "camtel", scheme=None, numbers=("zzpr03",))
    rows = next(b.rows for b in reports.weekly("Camtel", "camtel", MONDAY).blocks if b.kind == "table")
    assert ["Not yet classified", "1", "-"] in rows


def test_a_message_that_names_no_operator_stays_out_of_an_operator_report():
    saved("C-ab330004", "2033-05-05", "other", scheme="investment", text="I got 16 000 F CFA, try it https://zz-invest.buzz", links=("zz-invest.buzz",), numbers=())
    assert "zz-invest" not in words(reports.weekly("MTN: Demo operator", "mtn", MONDAY))
    assert "zz-invest" in words(reports.weekly("Demo authority", "", MONDAY))


def test_the_page_carries_no_hashes_and_the_short_code_verifies(monkeypatch):
    saved("C-ab330005", "2033-05-06", "nexttel")
    rid, pdf = reports.issue(reports.weekly("Nexttel", "nexttel", MONDAY), "n@example.org", "CheckAm", "Nexttel", "operator", "nexttel")
    row = store.report_get(rid)
    code = reports.code_of(row["sha256"])
    assert len(code) == 19
    assert client.get(f"/verify/report/{rid}?code={code}").json()["genuine"] is True
    assert client.get(f"/verify/report/{rid}?code={code.lower().replace('-', '')}").json()["genuine"] is True
    assert client.get(f"/verify/report/{rid}?sha={row['sha256']}").json()["genuine"] is True  # the QR code
    assert client.get(f"/verify/report/{rid}?code=0000-0000-0000-0000").json()["genuine"] is False
    assert client.get(f"/verify/report/{rid}?code=12345").status_code == 400
    page = client.get(f"/verify/report/{rid}", headers={"accept": "text/html"})
    assert page.status_code == 200 and 'name="code"' in page.text
    import inspect
    src = inspect.getsource(reports.PdfRenderer)
    assert "SHA-256" not in src and "Signature" not in src and "By:" not in src  # nothing technical printed on the page
