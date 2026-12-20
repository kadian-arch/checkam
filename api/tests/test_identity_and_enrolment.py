import pytest
from fastapi.testclient import TestClient

from checkam import privacy, security, store, totp
from checkam.app import app

client = TestClient(app)
PW = "a long enough passphrase"


def admin_headers():
    store.add_analyst("boss@enrol.example", PW, "boss", "Desk", role="admin")
    return {"Authorization": "Bearer " + store.make_token("boss@enrol.example")}


def test_emails_accounts_cards_and_identity_numbers_are_hidden_the_same_way_each_time_and_can_be_recovered(monkeypatch):
    kept = {}
    text = "mail me at john.doe@gmail.com or john.doe@gmail.com, IBAN FR7630006000011234567890189, card 4111 1111 1111 1111, CNI no 123456789 thanks"
    out = privacy.mask(text, lambda kind, tok, original: kept.__setitem__(tok, original))
    for secret in ("john.doe@gmail.com", "FR7630006000011234567890189", "4111 1111 1111 1111", "123456789"):
        assert secret not in out, out
    assert out.count("[EMAIL:") == 2 and len(set(t for t in kept if t.startswith("[EMAIL:"))) == 1
    assert kept[next(t for t in kept if t.startswith("[CARD:"))] == "4111 1111 1111 1111"
    assert privacy.mask("order 1234 5678 9012 3456 shipped") == "order 1234 5678 9012 3456 shipped"  # fails the card check, so it is not a card
    assert privacy.mask("call me at 12345 about job 2024") == "call me at 12345 about job 2024"


def _flagged(cid, text, verdict="scam", numbers=()):
    store.save_check({"id": cid, "created": store.now(), "masked_text": text, "verdict": verdict, "confidence": 0.9, "language": "en",
                      "numbers": list(numbers), "links": [], "scam_types": [], "campaign_id": None, "run_id": "r", "channel": "text"})


def test_break_glass_recovers_a_hidden_value_only_with_a_purpose_and_a_reason_and_is_audited():
    h = admin_headers()
    _flagged("C-5ea1ed0001", "write to [EMAIL:deadbeef] to claim")
    store.vault_put("EMAIL", "[EMAIL:deadbeef]", "who@example.com", "C-5ea1ed0001")
    ask = {"token": "[EMAIL:deadbeef]", "purpose": "authority", "reference": "Court order 12/2026", "reason": "The prosecutor asked for the sender"}
    look = client.post("/admin/vault/lookup", json={"token": "[EMAIL:deadbeef]"}, headers=h).json()
    assert look["held"] and look["checks"] == 1 and "value" not in look
    assert client.post("/admin/vault/reveal", json={**ask, "reason": "short"}, headers=h).status_code == 422
    assert client.post("/admin/vault/reveal", json={**ask, "purpose": "curiosity"}, headers=h).status_code == 422
    r = client.post("/admin/vault/reveal", json=ask, headers=h)
    assert r.json()["value"] == "who@example.com" and r.json()["show_seconds"] == 60
    assert any(a["action"] == "vault_reveal" and "authority" in a["detail"] and "Court order" in a["detail"] for a in store.admin_audit(20))
    assert client.post("/admin/vault/reveal", json=ask).status_code == 401


def test_a_sealed_detail_lives_as_long_as_the_flagged_checks_that_name_it_and_never_comes_from_a_trial():
    h = admin_headers()
    assert store.sealer("C-x", "looks_genuine", False) is None and store.sealer("C-x", "scam", True) is None  # genuine or trial: nothing sealed
    _flagged("C-5ea1ed0002", "pay [ACCOUNT:0badc0de] now")
    store.vault_put("ACCOUNT", "[ACCOUNT:0badc0de]", "CM21 1000", "C-5ea1ed0002")
    store.mark_tests(["C-5ea1ed0002"], True)
    st = client.post("/admin/vault/lookup", json={"token": "[ACCOUNT:0badc0de]"}, headers=h).json()
    assert not st["held"] and st["why"] == "trial"
    ask = {"token": "[ACCOUNT:0badc0de]", "purpose": "campaign", "reason": "Following the wave of fake prizes"}
    assert client.post("/admin/vault/reveal", json=ask, headers=h).json()["detail"] == {"why": "trial"}
    store.purge_old()
    assert store.conn().execute("SELECT count(*) FROM vault WHERE token = ?", ("[ACCOUNT:0badc0de]",)).fetchone()[0] == 0
    _flagged("C-5ea1ed0003", "a message from a friend [EMAIL:00c0ffee]", verdict="looks_genuine")
    assert client.post("/admin/vault/lookup", json={"token": "[EMAIL:00c0ffee]"}, headers=h).json()["why"] == "not_flagged"
    assert client.post("/admin/vault/lookup", json={"token": "[EMAIL:0000beef]"}, headers=h).json()["why"] == "none"


def test_a_new_account_needs_the_administrators_code_to_set_up_its_phone_and_a_reset_stops_the_old_phone(monkeypatch):
    monkeypatch.setenv("CHECKAM_PARTNER_2FA", "1")
    h = admin_headers()
    body = {"email": "auth@enrol.example", "name": "Auth", "org": "ANTIC", "password": PW, "role": "regulator"}
    code = client.post("/admin/analysts", json=body, headers=h).json()["setup_code"]
    security._hits.clear()
    login = client.post("/auth/login", json={"email": "auth@enrol.example", "password": PW}).json()
    assert login["step"] == "setup" and login["setup_code_required"] is True
    assert client.post("/auth/2fa/start", json={"challenge": login["challenge"]}).status_code == 403
    assert client.post("/auth/2fa/start", json={"challenge": login["challenge"], "setup_code": "0000-0000-0000"}).status_code == 403
    secret = client.post("/auth/2fa/start", json={"challenge": login["challenge"], "setup_code": code}).json()["secret"]
    done = client.post("/auth/2fa/setup", json={"challenge": login["challenge"], "code": totp.code_at(secret)})
    assert done.status_code == 200 and not store.enrol_pending("auth@enrol.example")
    new = client.post("/admin/analysts/setup-code", json={"email": "auth@enrol.example"}, headers=h).json()["setup_code"]
    assert new != code and store.twofa_get("auth@enrol.example") is None


def test_the_desk_analyst_signs_in_with_a_second_step_but_the_public_judge_account_does_not(monkeypatch):
    monkeypatch.setenv("CHECKAM_ANALYST_2FA", "1")
    monkeypatch.setenv("CHECKAM_JUDGE_EMAIL", "judge@enrol.example")
    store.add_analyst("analyst@enrol.example", PW, "a", "Desk", role="analyst")
    store.add_analyst("judge@enrol.example", PW, "j", "Judges", role="analyst")
    security._hits.clear()
    assert client.post("/auth/login", json={"email": "analyst@enrol.example", "password": PW}).json().get("step") in ("setup", "code")
    security._hits.clear()
    assert "token" in client.post("/auth/login", json={"email": "judge@enrol.example", "password": PW}).json()


def test_an_operator_sees_only_its_own_totals_and_anonymous_flag_notes_are_masked():
    store.save_check({"id": "C-5c0be00000000001", "created": store.now(), "masked_text": "x", "verdict": "scam", "confidence": .9, "language": "en", "numbers": [], "links": [],
                      "scam_types": [], "campaign_id": None, "run_id": "r", "channel": "text", "operator": "orange", "amount_fcfa": 1, "scheme": None})
    store.add_analyst("fraud@enrol.example", PW, "f", "MTN", role="operator")
    security._hits.clear()
    h = {"Authorization": "Bearer " + client.post("/auth/login", json={"email": "fraud@enrol.example", "password": PW}).json()["token"]}
    st = client.get("/analyst/stats", headers=h).json()
    assert set(st["by_operator"]) <= {"mtn"}
    assert "orange" not in st["by_operator"] and "orange" not in {k for k in st["by_operator"]}  # the other operators' totals are not shown
    row = store.add_flag("C-5c0be00000000001", "genuine", "the sender was mail@someone.org and card 4111 1111 1111 1111")
    assert "someone.org" not in row["note"] and "4111" not in row["note"]
