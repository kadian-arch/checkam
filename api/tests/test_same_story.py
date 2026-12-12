"""Checks close in meaning are put side by side for an analyst. A lead only: no verdict or count changes."""
import pytest

from checkam import samestory, store
from checkam.adapters import nvidia
from test_access_levels import client, sign_in


def row(i, text, camp=None):
    return {"id": f"C-{i}", "created": f"2026-12-0{i}T10:00:00", "verdict": "scam", "masked_text": text, "campaign_id": camp, "language": "fr"}


A, A2, B = [1.0, 0.0, 0.0], [0.9, 0.436, 0.0], [0.0, 0.0, 1.0]


@pytest.fixture
def model(monkeypatch):
    vec = {"money sent by mistake": A, "argent envoyé par erreur": A2, "you won a prize": B}
    sent = []
    monkeypatch.setattr(nvidia, "enabled", lambda: True)
    monkeypatch.setattr(nvidia, "embed", lambda texts, *a, **k: sent.extend(texts) or [vec[t] for t in texts])
    samestory._vecs.clear()
    yield sent
    samestory._vecs.clear()


def test_close_messages_are_grouped_and_sent_to_the_model_once(model, monkeypatch):
    rows = [row(1, "money sent by mistake"), row(2, "argent envoyé par erreur"), row(3, "you won a prize")]
    monkeypatch.setattr(store, "flagged_texts", lambda d, n: rows)
    got = samestory.suggest()
    assert got["available"] and [[c["id"] for c in g["checks"]] for g in got["groups"]] == [["C-1", "C-2"]]
    samestory.suggest()
    assert len(model) == 3


def test_a_chain_of_small_steps_is_not_one_story():
    middle, far = [0.8, 0.6], [0.28, 0.96]   # each close to the next, the ends far apart
    assert [len(g) for g in samestory.group([row(1, "a"), row(2, "b"), row(3, "c")], [[1.0, 0.0], middle, far])] == [2, 1]


def test_what_the_graph_already_shows_is_left_out(model, monkeypatch):
    for rows in ([row(1, "money sent by mistake", "K1"), row(2, "argent envoyé par erreur", "K1")],
                 [row(1, "money sent by mistake"), row(2, "money sent by mistake")]):
        monkeypatch.setattr(store, "flagged_texts", lambda d, n, rows=rows: rows)
        assert samestory.suggest()["groups"] == []


def test_without_the_model_it_says_so_and_invents_nothing(monkeypatch):
    monkeypatch.setattr(nvidia, "enabled", lambda: False)
    assert samestory.suggest() == {"available": False, "groups": []}
    monkeypatch.setattr(nvidia, "enabled", lambda: True)
    monkeypatch.setattr(nvidia, "embed", lambda *a, **k: None)
    monkeypatch.setattr(store, "flagged_texts", lambda d, n: [row(1, "a message nobody embedded")])
    assert samestory.suggest() == {"available": False, "groups": []}


def test_who_may_see_it_and_that_the_query_runs():
    assert isinstance(store.flagged_texts(90, 5), list)
    assert client.get("/analyst/same-story").status_code == 401
    assert client.get("/analyst/same-story", headers=sign_in("story@levels.example", "analyst", "Desk")).json()["available"] is False
    assert client.get("/analyst/same-story", headers=sign_in("story.op@levels.example", "operator", "MTN")).status_code == 403
