"""An issued report can be opened again by the people allowed to list it, and the list links to the public check."""
from fastapi.testclient import TestClient

from checkam import retention, security, store
from checkam.app import NO_COPY, app

client = TestClient(app)
PW = "a long enough passphrase"


def sign_in(email, role, org):
    store.add_analyst(email, PW, email.split("@")[0], org, role=role)
    security._hits.clear()
    if role == "admin":
        return {"Authorization": "Bearer " + store.make_token(email)}  # the admin code step is tested in test_totp.py
    r = client.post("/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def issue(headers):
    r = client.post("/analyst/reports", json={"kind": "period", "days": 7}, headers=headers)
    assert r.status_code == 200
    return r.headers["x-report-id"], r.content


def test_the_admin_opens_a_report_an_operator_issued_and_gets_the_same_pdf():
    mtn = sign_in("fraud@copies.example", "operator", "MTN")
    rid, pdf = issue(mtn)
    boss = sign_in("boss@copies.example", "admin", "CheckAm")
    r = client.get(f"/analyst/reports/{rid}/pdf", headers=boss)
    assert r.status_code == 200 and r.content == pdf and r.headers["content-type"] == "application/pdf"
    assert f"CheckAm-{rid}.pdf" in r.headers["content-disposition"] and "noindex" in r.headers["x-robots-tag"]
    assert any(a["action"] == "report_download" and a["detail"] == rid and a["who"] == "boss@copies.example" for a in store.admin_audit(20))
    assert client.get(f"/analyst/reports/{rid}/pdf", headers=mtn).content == pdf   # the issuer's own organisation too


def test_an_operator_cannot_open_another_organisations_report():
    antic = sign_in("auditor@copies.example", "regulator", "ANTIC")
    rid, _ = issue(antic)
    orange = sign_in("orange@copies.example", "operator", "Orange")
    assert client.get(f"/analyst/reports/{rid}/pdf", headers=orange).status_code == 404
    assert client.get("/analyst/reports/R-0000000000/pdf", headers=orange).status_code == 404
    assert client.get("/analyst/reports/not-an-id/pdf", headers=orange).status_code == 404
    assert client.get(f"/analyst/reports/{rid}/pdf").status_code == 401


def test_the_list_carries_the_hash_so_the_public_check_link_works():
    desk = sign_in("desk@copies.example", "analyst", "Desk")
    rid, _ = issue(desk)
    row = next(x for x in client.get("/analyst/reports", headers=desk).json()["reports"] if x["id"] == rid)
    assert len(row["sha256"]) == 64 and row["has_copy"] is True
    assert client.get(f"/verify/report/{rid}?sha={row['sha256']}").json()["genuine"] is True


def test_a_report_from_before_copies_were_kept_says_so_plainly():
    store.report_add({"id": "R-0000000001", "created": "2026-11-01T10:00:00+00:00", "kind": "period", "subject": "all", "issued_to": "x@old.example",
                      "sha256": "a" * 64, "signature": "s", "issued_name": "Old", "issued_org": "Desk", "scope": "all"})
    boss = sign_in("boss2@copies.example", "admin", "CheckAm")
    row = next(x for x in client.get("/analyst/reports", headers=boss).json()["reports"] if x["id"] == "R-0000000001")
    assert row["has_copy"] is False
    r = client.get("/analyst/reports/R-0000000001/pdf", headers=boss)
    assert r.status_code == 410 and r.json()["detail"] == NO_COPY


def test_kept_copies_have_the_same_written_limit_as_the_register():
    keep = {t: d for t, _, d, *_ in retention.RECORDS}
    assert keep["report_files"] == keep["reports_issued"] == 1095
