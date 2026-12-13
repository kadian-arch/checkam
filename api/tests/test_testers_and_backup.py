"""Test mode leaves the team's checks out of every figure; a backup is locked, proven, and opens again."""
import importlib.util
import io
import json
import sqlite3
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from checkam import agents, backup, config, crowd, security, store, telegram, testers
from checkam.app import app

client = TestClient(app)
SCAM = "You have won {n} FCFA in the MTN lottery. Send 5000 FCFA to 677 12 34 {n} to receive it today."


def figures():
    s = store.check_stats()
    return s["unique"], s["unique_flagged"], s["total"] if "total" in s else None


# ------------------------------------------------------------------------------------------------------------ test mode
def test_a_check_from_a_test_device_is_answered_saved_and_counted_nowhere():
    security._hits.clear()
    before = figures()
    card = client.post("/check", json={"text": SCAM.format(n=41)}, headers={"X-CheckAm-Test": "1"}).json()
    assert card["verdict"] in ("scam", "suspicious") and store.get_check(card["check_id"])["test"] == "1"
    assert figures() == before and crowd.report_check(card["check_id"], "someone") == 0
    client.post("/check", json={"text": SCAM.format(n=42)})
    assert figures()[0] == before[0] + 1


def test_an_old_check_can_be_taken_out_and_put_back_with_its_follow_ups(capsys):
    first = agents.run_check(SCAM.format(n=43), echo=False)
    second = agents.run_check(SCAM.format(n=43) + " Then a man called me.", echo=False, follows=first["check_id"])
    pair = (first["check_id"], second["check_id"])

    def counted():  # this case only: a check another test left running may be saved at any moment
        return store.conn().execute("SELECT count(*) FROM cases WHERE id IN (?, ?)", pair).fetchone()[0]
    assert counted() == 1
    assert store.mark_tests([second["check_id"]], True) == 2 and counted() == 0
    assert store.mark_tests([first["check_id"]], False) == 2 and counted() == 1
    spec = importlib.util.spec_from_file_location("mark_tests", Path(__file__).resolve().parents[1] / "scripts" / "mark_tests.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    assert script.main(["--mark"]) == 1
    assert script.main(["--mark", first["check_id"]]) == 0 and counted() == 0
    assert script.main(["--last", "40"]) == 0 and "TEST " + second["check_id"] in capsys.readouterr().out


def test_tests_are_left_out_of_the_totals_kept_for_good():
    rows = store.conn().execute("SELECT sum(n) FROM monthly_stats").fetchone()[0] or 0
    store.add_monthly([{"created": "2026-01-01", "scheme": "x", "verdict": "scam", "test": "1"}])
    assert (store.conn().execute("SELECT sum(n) FROM monthly_stats").fetchone()[0] or 0) == rows


def test_a_chat_switches_test_mode_by_saying_so_and_it_ends_by_itself(monkeypatch):
    assert testers.command("tg:1", "Test on") == "on" and testers.active("tg:1") and not testers.active("tg:2")
    now = testers.time.time()
    monkeypatch.setattr(testers.time, "time", lambda: now + 25 * 3600)
    assert not testers.active("tg:1")
    monkeypatch.undo()
    assert testers.command("tg:1", "test off!") == "off" and not testers.active("tg:1")
    assert testers.command("tg:1", "test") == "" and testers.command("tg:1", "I passed the test on Monday") == ""


def test_telegram_passes_the_mode_to_the_check(monkeypatch):
    seen, said = {}, []
    monkeypatch.setattr(telegram, "_send", lambda chat, text, buttons=None: said.append(text) or 1)
    monkeypatch.setattr(telegram, "_edit", lambda *a, **k: None)
    monkeypatch.setattr(telegram, "_call", lambda *a, **k: {})
    monkeypatch.setattr(agents, "run_check", lambda text, **k: seen.update(k) or {"verdict": "cant_tell", "language": "en", "headline": "x"})
    telegram.handle({"message": {"chat": {"id": 8801}, "from": {"language_code": "en"}, "text": "/test on"}})
    assert "not counted" in said[-1]
    telegram._check(8801, "en", "hello", "")
    assert seen["test"] is True
    telegram.handle({"message": {"chat": {"id": 8801}, "from": {"language_code": "en"}, "text": "/test off"}})
    telegram._check(8801, "en", "hello", "")
    assert seen["test"] is False


# -------------------------------------------------------------------------------------------------------------- backups
@pytest.fixture
def place(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "folder", lambda: tmp_path / "backups")
    return tmp_path


def test_a_backup_is_locked_proven_and_gives_everything_back(place):
    agents.run_check(SCAM.format(n=51), echo=False)
    n = store.conn().execute("SELECT count(*) FROM checks").fetchone()[0]
    out = backup.make()
    blob = (backup.folder() / out["name"]).read_bytes()
    assert out["checks"] == n and b"SQLite format" not in blob and b"lottery" not in blob and not zipfile.is_zipfile(io.BytesIO(blob))
    with zipfile.ZipFile(io.BytesIO(backup.unlock(blob))) as z:
        c = sqlite3.connect(z.extract("checkam.db", place))
    assert c.execute("SELECT count(*) FROM checks").fetchone()[0] == n
    c.close()


def test_another_key_or_one_changed_byte_opens_nothing(place):
    blob = backup.lock(b"words")
    assert backup.unlock(blob) == b"words"
    for bad, secret in ((blob, "another"), (blob[:-1] + bytes([blob[-1] ^ 1]), ""), (b"PK" + blob, "")):
        with pytest.raises(ValueError):
            backup.unlock(bad, secret)


def test_a_damaged_database_is_never_kept_as_a_backup(place, monkeypatch):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("checkam.db", b"this is not a database at all" * 50)
    monkeypatch.setattr(backup, "pack", lambda: out.getvalue())
    told = []
    monkeypatch.setattr(store, "notify", lambda who, text, link="": told.append(text))
    monkeypatch.setattr(backup, "due", lambda: True)
    assert backup.daily() is None and list(backup.folder().iterdir()) == [] and "backup failed" in told[0]


def test_old_copies_go_and_the_day_is_not_done_twice(place):
    backup.folder().mkdir()
    for d in range(1, 18):
        (backup.folder() / f"checkam-202601{d:02}-0100.backup").write_bytes(b"x")
    backup.make()
    assert len(backup.copies()) == backup.KEEP and not backup.due() and backup.daily() is None


def test_only_the_administrator_makes_and_downloads_one(place):
    assert client.post("/admin/backup").status_code in (401, 403) and client.get("/admin/backup/checkam-20260101-0100.backup").status_code in (401, 403)


def test_the_script_opens_a_copy_only_into_an_empty_folder(place, capsys):
    out = backup.make()
    spec = importlib.util.spec_from_file_location("backup_data", Path(__file__).resolve().parents[1] / "scripts" / "backup_data.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    src = str(backup.folder() / out["name"])
    assert script.main(["--open", src, str(place / "back")]) == 0 and (place / "back" / "checkam.db").exists()
    assert script.main(["--open", src, str(place / "back")]) == 1 and "not empty" in capsys.readouterr().out
