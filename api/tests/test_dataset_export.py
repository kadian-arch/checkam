"""What analysts decide and what people give must reach the next dataset release, one row per message."""
from fastapi.testclient import TestClient

from checkam import store
from checkam.app import app

client = TestClient(app)


def _check(cid, text, verdict="scam"):
    store.save_check({"id": cid, "created": store.now(), "masked_text": text, "verdict": verdict, "confidence": 0.9, "language": "en",
                      "numbers": [], "links": [], "scam_types": [], "campaign_id": None, "run_id": "r", "channel": "text"})


def test_an_analyst_decision_reaches_the_dataset_and_outranks_the_person():
    _check("C-ds000001", "dataset wording one for the export test")
    store.add_contribution("C-ds000001", "scam")
    store.record_decision("C-ds000001", "looks_genuine", "desk@checkam.me")
    rows = [r for r in store.dataset_records() if "C-ds000001" in r["notes"]]
    assert len(rows) == 1
    r = rows[0]
    assert r["label"] == "genuine" and r["source"] == "checkam_analyst"
    assert "the person who gave it said scam" in r["notes"]
    assert "desk@checkam.me" not in str(r) and r["who"] == ""


def test_a_contribution_without_a_decision_keeps_the_persons_label():
    _check("C-ds000002", "dataset wording two for the export test")
    store.add_contribution("C-ds000002", "not_sure")
    rows = [r for r in store.dataset_records() if "C-ds000002" in r["notes"]]
    assert len(rows) == 1 and rows[0]["label"] == "unsure" and rows[0]["source"] == "checkam_contribution"


def test_a_decision_outlives_the_check_it_was_made_on():
    _check("C-ds000003", "dataset wording three for the export test")
    store.record_decision("C-ds000003", "scam", "desk@checkam.me")
    with store._lock:
        store.conn().execute("DELETE FROM checks WHERE id = 'C-ds000003'")
        store.conn().commit()
    rows = [r for r in store.dataset_records() if "C-ds000003" in r["notes"]]
    assert rows and rows[0]["text"] == "dataset wording three for the export test"


def test_the_desk_route_needs_a_signed_in_analyst():
    assert client.get("/analyst/dataset.csv").status_code in (401, 403)


def test_a_contribution_outlives_its_check_and_is_archived_not_deleted(tmp_path, monkeypatch):
    import gzip
    import json
    from checkam import config, retention
    _check("C-ds000004", "dataset wording four for the export test")
    store.add_contribution("C-ds000004", "scam")
    with store._lock:
        store.conn().execute("DELETE FROM checks WHERE id = 'C-ds000004'")
        store.conn().commit()
    assert any(r["text"] == "dataset wording four for the export test" for r in store.dataset_records())
    monkeypatch.setattr(config, "ARCHIVE_DIR", tmp_path)
    with store._lock:
        store.conn().execute("UPDATE contributions SET created = '2020-01-01T00:00:00+00:00' WHERE check_id = 'C-ds000004'")
        store.conn().commit()
    retention._expire_records(store.settings())
    assert not any("C-ds000004" in r["notes"] for r in store.dataset_records())
    archived = [json.loads(line) for f in tmp_path.glob("dataset-contributions-*.jsonl.gz") for line in gzip.open(f, "rt", encoding="utf-8")]
    assert any(r["check_id"] == "C-ds000004" and r["masked_text"] == "dataset wording four for the export test" for r in archived)


def test_a_person_who_deletes_their_check_takes_the_contribution_with_it():
    _check("C-ds000005", "dataset wording five for the export test")
    store.add_contribution("C-ds000005", "genuine")
    store.record_decision("C-ds000005", "looks_genuine", "desk@checkam.me")
    store.delete_check("C-ds000005")
    assert not any("C-ds000005" in r["notes"] for r in store.dataset_records())
