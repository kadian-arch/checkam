"""A campaign is a claim to operators and authorities: only graded groups are shown, and a weak one never decides a check
or reaches the public without an analyst's own reading. The grading itself is tested in engines/world-model/test."""
from fastapi.testclient import TestClient

from checkam import agents, dossier, store
from checkam.adapters import world
from checkam.app import app


def camp(cid, tier, sightings, days, kinds, fingerprints=()):
    return {"id": cid, "members": [f"observation:{world.CHECKS}:C-{cid}{i}" for i in range(sightings)], "links": [], "review": [],
            "numbers": [], "links_": [], "brands": [], "scamTypes": [], "firstSeenAt": "2026-12-01T00:00:00Z", "lastSeenAt": "2026-12-09T00:00:00Z",
            "kinds": kinds, "tier": tier, "sightings": sightings, "days": days, "sourceKinds": sorted(kinds), "fingerprints": list(fingerprints)}


GROUPS = [camp("cmp_watch", "watch", 1, 1, {"check": 2}), camp("cmp_likely", "likely", 2, 2, {"check": 2}, ["number 655-aaaaaa"]),
          camp("cmp_conf", "confirmed", 4, 3, {"check": 3, "report": 1}, ["number 655-bbbbbb"])]


def test_the_desk_sees_confirmed_then_likely_and_only_a_count_of_the_rest(monkeypatch):
    monkeypatch.setattr(world, "campaigns", lambda trace=None, agent="": GROUPS)
    r = dossier.overview()
    assert [c["id"] for c in r["campaigns"]] == ["cmp_conf", "cmp_likely"] and r["watching"] == 1
    assert r["campaigns"][0]["sightings"] == 4 and r["campaigns"][0]["fingerprints"] == ["number 655-bbbbbb"]


def test_only_a_confirmed_campaign_with_outside_records_is_evidence_against_a_message(monkeypatch):
    monkeypatch.setattr(world, "ingest", lambda obs, trace=None, agent="": {"changed": False})
    case = agents.Case(run_id="r", text="x", facts={"text": "x", "numbers": [], "links": [], "scam_types": []}, case_id="C-new")
    for group, direction in ((GROUPS[0], "context"), (GROUPS[1], "context"), (GROUPS[2], "scam")):
        monkeypatch.setattr(world, "context", lambda obs_id, source=world.CHECKS, trace=None, agent="", g=group: {"campaign": g})
        case.campaign = None
        f = agents._tool_campaign(case, agents.Trace(echo=False))[0]
        assert f.direction == direction, group["id"]
        assert (case.campaign is None) == (group["tier"] == "watch")


def test_a_public_alert_from_an_unconfirmed_campaign_needs_the_analysts_own_reading(monkeypatch):
    monkeypatch.setattr(world, "campaigns", lambda trace=None, agent="": GROUPS)
    store.add_analyst("pub@grades.example", "a long enough passphrase", "pub", "CheckAm", role="analyst")
    h = {"Authorization": "Bearer " + store.make_token("pub@grades.example")}
    body = {"campaign_id": "cmp_likely", "title": "t", "body_en": "b"}
    assert TestClient(app).post("/analyst/alerts", json=body, headers=h).status_code == 409
