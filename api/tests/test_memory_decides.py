"""What an analyst decides about a message must decide the next check of that same message.

Before 6 Dec 2026 a 'genuine' correction only added a medium reason on the genuine side, and the verdict counted only
the scam side: the same message was flagged again after an analyst had cleared it."""
import pytest

from checkam import agents

TEXT = "Congratulations! You are one of 20 customers selected for our December raffle. Visit bit.ly/dec-raffle-26 to see the list."
SENDER = "+237 677 12 34 56"


@pytest.fixture(autouse=True)
def no_model(monkeypatch):
    monkeypatch.setattr(agents.nvidia, "chat_json", lambda *a, **k: None)
    monkeypatch.setattr(agents.nvidia, "chat", lambda *a, **k: None)
    monkeypatch.setattr(agents.store, "cache_get", lambda *a, **k: None, raising=False)


def remembers(monkeypatch, verdict, relevance=0.93, source="analyst:desk@checkam.me"):
    mem = [{"id": "m-1", "content": TEXT, "verdict": verdict, "kind": "correction", "layer": "long_term", "relevance": relevance, "source": source}]
    monkeypatch.setattr(agents.memory, "recall", lambda *a, **k: mem)


def test_without_memory_this_message_is_flagged(monkeypatch):
    monkeypatch.setattr(agents.memory, "recall", lambda *a, **k: [])
    assert agents.run_check(TEXT, sender=SENDER, persist=False, echo=False)["verdict"] in ("scam", "suspicious")


def test_an_analyst_who_cleared_this_message_is_heard_next_time(monkeypatch):
    remembers(monkeypatch, "looks_genuine")
    card = agents.run_check(TEXT, sender=SENDER, persist=False, echo=False)
    assert card["verdict"] not in ("scam", "suspicious")
    assert any("checkam team" in str(w).lower() for w in card["why"])


def test_an_analyst_who_confirmed_a_scam_is_heard_next_time(monkeypatch):
    remembers(monkeypatch, "scam")
    assert agents.run_check(TEXT, sender=SENDER, persist=False, echo=False)["verdict"] == "scam"


def test_a_loosely_similar_cleared_message_does_not_clear_this_one(monkeypatch):
    other = "Congratulations! Our shop raffle results are out. Winners collect their prize at the Molyko branch with an ID card."
    mem = [{"id": "m-2", "content": other, "verdict": "looks_genuine", "kind": "correction", "layer": "long_term", "relevance": 0.6}]
    monkeypatch.setattr(agents.memory, "recall", lambda *a, **k: mem)
    assert agents.run_check(TEXT, sender=SENDER, persist=False, echo=False)["verdict"] in ("scam", "suspicious")


def test_a_clearance_never_overrules_what_the_message_itself_asks(monkeypatch):
    text = TEXT + " Then send your PIN to 677 12 34 56 to claim."
    mem = [{"id": "m-1", "content": text, "verdict": "looks_genuine", "kind": "correction", "layer": "long_term", "relevance": 0.95}]
    monkeypatch.setattr(agents.memory, "recall", lambda *a, **k: mem)
    assert agents.run_check(text, sender=SENDER, persist=False, echo=False)["verdict"] in ("scam", "suspicious")
