"""The drafted analyst note holds only what the case holds, never turns the decision round, and is never saved by itself."""
import pytest

from checkam import agents, notedraft, store
from checkam.adapters import nvidia
from test_access_levels import client, sign_in

CHECK = {"verdict": "cant_tell", "scheme": "investment", "links": ["gagne-vite.xyz"], "amount_fcfa": 5000}
SEEN = {"677-abcdef": 2}


def test_the_plain_draft_states_the_record():
    d = notedraft.draft(CHECK, "scam", [{}], SEEN)
    assert d["by"] == "rules" and d["note"].startswith("Confirmed as a scam.")
    assert all(x in d["note"] for x in ("can't tell", "677-abcdef appears in 2 other checks", "gagne-vite.xyz", "5000 FCFA", "1 report from"))
    assert len(notedraft.draft({**CHECK, "links": ["a" * 200 + ".com"] * 3}, "scam", [], SEEN)["note"]) <= notedraft.LIMIT


@pytest.mark.parametrize("told,kept", [
    ("Confirmed as a scam. Number 677-abcdef is in 2 other checks and the link is gagne-vite.xyz.", True),
    ("Confirmed as a scam. Number 677-abcdef is in 9 other checks.", False),         # a figure we never gave
    ("Confirmed as a scam. The site scam-site.com is known.", False),                # an address we never gave
    ("This message is genuine and safe to follow.", False),                          # the opposite of the decision
    ("", False)])
def test_a_model_version_is_kept_only_when_it_is_faithful(monkeypatch, told, kept):
    monkeypatch.setattr(nvidia, "enabled", lambda: True)
    monkeypatch.setattr(nvidia, "chat", lambda *a, **k: told)
    assert (notedraft.draft(CHECK, "scam", [], SEEN)["by"] == "model") == kept


def test_only_someone_who_may_review_gets_a_draft_and_nothing_is_saved():
    cid = agents.run_check("Investissez 5000 FCFA et gagnez 20000 FCFA en 2h sur gagne-vite.xyz", echo=False)["check_id"]
    desk = sign_in("drafter@levels.example", "analyst", "Desk")
    path = f"/analyst/checks/{cid}/draft-note"
    r = client.post(path, json={"verdict": "scam"}, headers=desk)
    assert r.status_code == 200 and r.json()["note"]
    assert store.conn().execute("SELECT count(*) FROM decisions WHERE check_id = ?", (cid,)).fetchone()[0] == 0
    assert client.post(path, json={"verdict": "whatever"}, headers=desk).status_code == 400
    assert client.post("/analyst/checks/C-00000000/draft-note", json={"verdict": "scam"}, headers=desk).status_code == 404
    for role, org in (("operator", "MTN"), ("judge", "Panel"), ("regulator", "ANTIC")):
        assert client.post(path, json={"verdict": "scam"}, headers=sign_in(f"{role}.draft@levels.example", role, org)).status_code == 403
    assert client.post(path, json={"verdict": "scam"}).status_code == 401
