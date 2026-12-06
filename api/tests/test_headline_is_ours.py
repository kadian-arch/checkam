from checkam import agents

SCAM = ("MobileMoney: You have received 25000 FCFA from 677112233. Hello, I sent 25000 to your number by mistake, "
        "please send it back quickly, my child is sick.")


def test_a_scam_headline_never_repeats_the_scammers_claim(monkeypatch):
    def fake(*a, **k):
        if k.get("action") == "write_card":
            return {"headline": "You received 25000 FCFA by mistake", "explain": None, "findings": None}
        return None
    monkeypatch.setattr(agents.nvidia, "chat_json", fake)
    card = agents.run_check(SCAM, persist=False, echo=False)
    assert card["verdict"] in ("scam", "suspicious")
    assert "received 25000" not in card["headline"]
