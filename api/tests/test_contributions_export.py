"""Contributed checks can be taken out for the dataset: the curation columns, masked text only, a file Excel reads."""
import csv
import io
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from checkam import security, store
from checkam.app import app

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import dataset_curate  # noqa: E402
import export_contributions  # noqa: E402

client = TestClient(app)
PW = "a long enough passphrase"
MASKED = "Félicitations, envoyez 5000 FCFA au 652-qwerty pour recevoir votre prix"


def sign_in(email, role, org):
    store.add_analyst(email, PW, email.split("@")[0], org, role=role)
    security._hits.clear()
    r = client.post("/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def contributed(cid, label, text=MASKED, language="fr"):
    store.save_check({"id": cid, "created": store.now(), "masked_text": text, "verdict": "scam", "confidence": 0.9, "language": language, "numbers": [], "links": [],
                      "scam_types": [], "campaign_id": None, "run_id": "r", "channel": "text", "operator": "mtn", "amount_fcfa": 5000, "scheme": "prize"})
    assert store.add_contribution(cid, label)


def test_only_the_desk_may_export_and_the_export_is_logged():
    desk = sign_in("desk@export.example", "analyst", "Desk")
    assert client.get("/analyst/contributions.csv").status_code == 401
    for role, org in (("operator", "MTN"), ("regulator", "ANTIC"), ("judge", "Jury")):
        assert client.get("/analyst/contributions.csv", headers=sign_in(f"{role}@export.example", role, org)).status_code == 403
    assert client.get("/analyst/contributions.csv", headers=desk).status_code == 200
    assert any(a["action"] == "contributions_export" and a["who"] == "desk@export.example" for a in store.admin_audit(20))


def test_the_csv_has_the_curation_columns_a_bom_and_the_masked_text_only():
    contributed("C-e0e0e001", "not_sure")
    contributed("C-e0e0e002", "genuine", "=cmd Votre code est prêt", "en")
    desk = sign_in("desk2@export.example", "analyst", "Desk")
    r = client.get("/analyst/contributions.csv", headers=desk)
    assert r.content[:3] == b"\xef\xbb\xbf" and r.headers["content-type"].startswith("text/csv") and "noindex" in r.headers["x-robots-tag"]
    rows = list(csv.DictReader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert list(rows[0]) == ["date", "who", "source", "link", "text", "language", "label", "organisation_or_scam_type", "notes"]
    template = (Path(__file__).resolve().parents[2] / "huawei_ict" / "message_log_template.csv").read_text(encoding="utf-8-sig").splitlines()[0]
    assert list(rows[0]) == template.split(",")
    one = next(x for x in rows if "C-e0e0e001" in x["notes"])
    assert one["text"] == MASKED and one["label"] == "unsure" and one["source"] == "checkam_contribution" and one["who"] == "" and one["language"] == "fr"
    assert "C-e0e0e001" not in one["text"] + one["link"]                                  # the check number stays out of anything published
    two = next(x for x in rows if "C-e0e0e002" in x["notes"])
    assert two["text"] == "'=cmd Votre code est prêt"                                     # a formula is neutralised in the file a person opens


def test_a_contribution_whose_check_was_deleted_is_not_exported():
    contributed("C-e0e0e003", "scam")
    store.delete_check("C-e0e0e003")
    assert not any("C-e0e0e003" in r["notes"] for r in store.contribution_records())


def test_the_script_writes_the_same_file_and_curation_reads_it(tmp_path, capsys):
    contributed("C-e0e0e004", "scam")
    out = tmp_path / "contrib.csv"
    assert export_contributions.main([str(out)]) == 0
    assert out.read_bytes()[:3] == b"\xef\xbb\xbf" and "contributions written" in capsys.readouterr().out
    recs = dataset_curate.read_records(out)
    mine = next(r for r in recs if "C-e0e0e004" in r["notes"])
    assert mine["text"] == MASKED and mine["label"] == "scam"
    res = dataset_curate.curate([mine])
    assert res["report"]["rejected"] == 0 and (res["clean"] + res["held"])[0]["source"] == "checkam_contribution"
