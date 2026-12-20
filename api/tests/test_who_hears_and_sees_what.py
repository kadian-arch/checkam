"""Who belongs to the desk is a permission (REVIEW), not "every account without an operator". The judge, an authority, or any
account kind added later hears the desk's news and sees every organisation's reports only if it is given that permission."""
from checkam import access, app as app_module, notifier, store
from checkam.access import Account, Perm, ROLES


def test_only_accounts_that_review_are_the_desk():
    for role, perms in ROLES.items():
        assert Account("x@t.test", role, "Org").desk == (Perm.REVIEW in perms), role
    assert not Account("j@t.test", "judge", "Open Agent Hackathon").desk
    assert not Account("a@t.test", "regulator", "ANTIC").desk


def test_desk_news_reaches_the_desk_and_nobody_else(monkeypatch):
    people = [{"email": "admin@t.test", "role": "admin", "org": "CheckAm"}, {"email": "an@t.test", "role": "analyst", "org": "CheckAm"},
              {"email": "reg@t.test", "role": "regulator", "org": "ANTIC"}, {"email": "judge@t.test", "role": "judge", "org": "Open Agent Hackathon"},
              {"email": "op@t.test", "role": "operator", "org": "MTN"}, {"email": "new@t.test", "role": "some_future_kind", "org": "X"}]
    monkeypatch.setattr(store, "list_analysts", lambda: people)
    assert sorted(notifier.recipients("desk")) == ["admin@t.test", "an@t.test"]
    assert notifier.recipients("admin") == ["admin@t.test"]
    for p in people:
        heard = app_module._audiences(Account(p["email"], p["role"], p["org"]))
        assert ("desk" in heard) == (p["role"] in ("admin", "analyst")), p["role"]


def test_an_account_outside_the_desk_sees_only_its_own_organisations_reports():
    assert app_module._report_org(Account("an@t.test", "analyst", "CheckAm")) is None          # the desk: every report
    assert app_module._report_org(Account("j@t.test", "judge", "Open Agent Hackathon")) == "Open Agent Hackathon"
    assert app_module._report_org(Account("r@t.test", "regulator", "ANTIC")) == "ANTIC"
    assert app_module._report_org(Account("n@t.test", "some_future_kind", "")) == ""


def test_an_empty_organisation_lists_no_report():
    assert store.reports_list("") == []
