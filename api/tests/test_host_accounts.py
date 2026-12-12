"""The administrator and judge passwords set on the host: applied once, never silently ignored, never undoing a change made in the app."""
from checkam import store


def test_a_password_changed_in_the_app_survives_a_restart():
    go = lambda pw: store.host_account("judge@host.example", pw, "Judge", "Assessors", "judge")  # noqa: E731
    assert go("first host password") == "applied"
    store.update_analyst("judge@host.example", None, None, "changed in the app")
    assert go("first host password") == "same"
    assert store.verify_analyst("judge@host.example", "changed in the app") and not store.verify_analyst("judge@host.example", "first host password")
    assert go("second host password") == "applied" and store.verify_analyst("judge@host.example", "second host password")


def test_a_restart_does_not_end_open_sessions():
    store.host_account("boss@host.example", "a long host password", "Judge", "x", "judge")
    token = store.make_token("boss@host.example")
    store.host_account("boss@host.example", "a long host password", "Judge", "x", "judge")
    assert store.read_token(token) == "boss@host.example"


def test_a_short_host_password_is_refused_out_loud(monkeypatch, capsys):
    from checkam import app
    monkeypatch.setenv("CHECKAM_JUDGE_EMAIL", "judge@host.example")
    monkeypatch.setenv("CHECKAM_JUDGE_PASSWORD", "elevenchars")
    app.host_accounts()
    assert "CHECKAM_JUDGE_PASSWORD" in capsys.readouterr().out and any("12 characters" in p for p in app._host_problems)
    assert not store.verify_analyst("judge@host.example", "elevenchars")
    monkeypatch.delenv("CHECKAM_JUDGE_EMAIL")
    app.host_accounts()
    assert not [p for p in app._host_problems if "JUDGE" in p]
