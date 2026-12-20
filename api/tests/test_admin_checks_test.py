"""The administrator can leave the team's own trials out of every figure and count them again; nothing is deleted."""
from fastapi.testclient import TestClient

from checkam import store
from checkam.app import app, admin


def _check(cid: str, created: str) -> None:
    store.save_check({"id": cid, "created": created, "masked_text": f"trial {cid}", "verdict": "scam", "confidence": 0.9, "language": "en",
                      "numbers": [], "links": [], "scam_types": [], "campaign_id": None, "run_id": "r", "channel": "text"})


def test_a_team_trial_leaves_the_figures_and_comes_back():
    app.dependency_overrides[admin] = lambda: "admin@local.test"
    try:
        c = TestClient(app)
        _check("C-7e57000a01", "2026-11-29T02:41:00+00:00")
        before = store.check_stats()["total"]
        r = c.post("/admin/checks/test", json={"check_id": "C-7e57000a01", "test": True})
        assert r.status_code == 200 and r.json()["checks_after"] == r.json()["checks_before"] - 1
        assert store.conn().execute("SELECT count(*) FROM checks WHERE id = ?", ("C-7e57000a01",)).fetchone()[0] == 1
        r = c.post("/admin/checks/test", json={"check_id": "C-7e57000a01", "test": False})
        assert r.json()["checks_after"] == before
        assert c.post("/admin/checks/test", json={"check_id": "C-0000000000", "test": True}).status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_the_list_of_checks_pages_back_in_time():
    for i in range(3):
        _check(f"C-7e57000b0{i}", f"2026-10-0{i + 1}T08:00:00+00:00")
    rows = store.checks_in_scope("", 2, "2026-10-03T08:00:00+00:00")
    assert [r["id"] for r in rows] == ["C-7e57000b01", "C-7e57000b00"]
    assert all(r["created"] < "2026-10-03" for r in store.checks_in_scope("", 50, "2026-10-03T00:00:00+00:00"))


def test_after_the_development_phase_nothing_can_be_left_out(monkeypatch):
    from checkam import config, testers
    monkeypatch.setattr(config, "PILOT", False)
    app.dependency_overrides[admin] = lambda: "admin@local.test"
    try:
        _check("C-7e57000c01", "2026-11-29T02:42:00+00:00")
        c = TestClient(app)
        assert c.post("/admin/checks/test", json={"check_id": "C-7e57000c01", "test": True}).status_code == 404
        assert testers.command("wa:someone", "test on") == "" and not testers.active("wa:someone")
    finally:
        app.dependency_overrides.clear()


def test_a_team_trial_leaves_the_campaigns_too_and_comes_back_as_it_was(monkeypatch):
    from checkam import retention
    from checkam.adapters import world
    calls = []
    monkeypatch.setattr(world, "forget", lambda before=None, ids=None: calls.append(("forget", sorted(ids or []))) or {})
    monkeypatch.setattr(world, "ingest", lambda obs, trace=None, agent="": calls.append(("ingest", obs)) or {})
    store.save_check({"id": "C-7e57000d01", "created": "2026-11-29T02:43:00+00:00", "masked_text": "trial with codes", "verdict": "scam", "confidence": 0.9,
                      "language": "en", "numbers": ["677-zztrl1"], "links": ["trial-example.xyz"], "scam_types": ["prize"], "campaign_id": None, "run_id": "r", "channel": "text"})
    app.dependency_overrides[admin] = lambda: "admin@local.test"
    try:
        c = TestClient(app)
        c.post("/admin/checks/test", json={"check_id": "C-7e57000d01", "test": True})
        assert calls[-1] == ("forget", ["C-7e57000d01"])
        assert "C-7e57000d01" in store.trial_ids()
        retention.sync_trials()
        assert "C-7e57000d01" in calls[-1][1]
        c.post("/admin/checks/test", json={"check_id": "C-7e57000d01", "test": False})
        kind, (obs,) = calls[-1]
        assert kind == "ingest" and obs["externalId"] == "C-7e57000d01" and obs["kind"] == "check" and obs["source"]["kind"] == world.CHECKS
        assert {"type": "number", "name": "677-zztrl1"} in obs["entities"] and {"type": "link", "name": "trial-example.xyz"} in obs["entities"]
        assert "C-7e57000d01" not in store.trial_ids()
    finally:
        app.dependency_overrides.clear()
