"""A follow-up continues a case: it is never counted as another check, and never counts as evidence against itself."""
import json
import re

import pytest

from checkam import agents, store, telegram

MSG = "Bonjour, vous avez recu un transfert de 47 300 FCFA par erreur. Reference {n}. Merci de renvoyer au 655 44 33 22"


def figures():
    s = store.check_stats()
    return s["unique"], s["unique_flagged"], s["total"], store.radar()["checks"], store.analytics()["total"]


def grew(before):
    return [a - b for a, b in zip(figures(), before)]


def check(text, **k):
    return agents.run_check(text, echo=False, **k)


def test_the_sender_and_an_answer_add_nothing_to_the_number_of_checks():
    text = MSG.format(n="A1")
    before = figures()
    first = check(text)
    one = grew(before)
    assert one[0] == one[2] == one[3] == one[4] == 1
    second = check(text, sender="677 11 22 33", follows=first["check_id"])
    third = check(text + "\n\n(The person adds: he called me twice)", sender="677 11 22 33", follows=second["check_id"])
    assert grew(before)[0] == grew(before)[2] == grew(before)[3] == grew(before)[4] == 1
    # each answer keeps its own signed record
    assert len({first["check_id"], second["check_id"], third["check_id"]}) == 3
    assert all(store.get_receipt(c["check_id"]) for c in (first, second, third))


def test_two_people_with_one_message_still_count_once_when_one_of_them_adds_something():
    text = MSG.format(n="B2")
    before = figures()
    first = check(text)
    check(text)
    check(text + "\n\n(The person adds: a man called)", follows=first["check_id"])
    assert grew(before)[0] == 1 and grew(before)[2] == 2


def test_the_same_message_and_sender_again_is_the_same_message():
    before = figures()
    for _ in range(3):
        check(MSG.format(n="B3"), sender="MobileMoney")
    assert grew(before)[0] == 1 and grew(before)[2] == 3


def test_the_case_counts_with_its_latest_verdict():
    text = MSG.format(n="C3")
    before = figures()
    first = check(text)
    row = {"id": "C-feedfeed01", "created": store.now(), "masked_text": next(c["masked_text"] for c in store.recent_checks(20) if c["id"] == first["check_id"]), "verdict": "looks_genuine",
           "confidence": 0.5, "language": "fr", "campaign_id": None, "run_id": "r", "channel": "text"}
    store.save_check({**row, **store.case_of(first["check_id"], row["masked_text"])})
    assert grew(before)[0] == 1 and grew(before)[1] == 0
    store.delete_check("C-feedfeed01")  # without the later answer, the first one counts again
    assert grew(before)[0] == 1 and grew(before)[1] == int(first["verdict"] in ("scam", "suspicious"))


def test_a_different_message_cannot_hide_behind_someone_elses_check():
    """The id is in every shared link, so an id alone proves nothing."""
    first = check(MSG.format(n="D4"))
    before = figures()
    check("Felicitations vous avez gagne 900 000 FCFA, envoyez 5 000 au 699 88 77 66 pour recevoir", follows=first["check_id"])
    assert grew(before)[0] == 1
    assert store.case_of("C-doesnotexist", "x") == {} and store.case_of("", "x") == {}


def test_a_follow_up_is_not_evidence_against_itself():
    text = MSG.format(n="E5").replace("655 44 33 22", "651 90 80 71")
    first = check(text)
    again = check(text, sender="651 90 80 72", follows=first["check_id"])
    assert "CheckAm l'a vu" not in " ".join(f["claim"] for f in again["findings"] if f["tool"] == "number_history")


def earlier_check(check_id, day, n):
    """Another risky message naming the same number, stored as if checked on that day."""
    row = dict(store.conn().execute("SELECT * FROM checks WHERE id = ?", (check_id,)).fetchone())
    for k in ("numbers", "links", "scam_types", "carriers"):
        row[k] = json.loads(row[k] or "[]")
    phone = re.search(r"\[PHONE[^\]]*\]", row["masked_text"]).group(0)
    row.update(id=f"C-0ld{n:07d}", created=f"{day}T09:00:00+00:00", masked_text=f"Gagnant numero {n} du jeu, payez les frais au {phone} avant ce soir",
               verdict="scam", case_id=None, superseded_by=None)
    store.save_check(row)


def test_checkams_own_past_answers_count_only_from_different_days():
    """Two messages in one sitting cannot make a number look known; the same number back on another day can."""
    text = MSG.format(n="F6").replace("655 44 33 22", "651 90 80 75")
    first = check(text)
    earlier_check(first["check_id"], "2026-11-02", 1)
    one_day = check(text + " Vite svp")
    assert "CheckAm l'a vu" not in " ".join(f["claim"] for f in one_day["findings"] if f["tool"] == "number_history")
    earlier_check(first["check_id"], "2026-11-09", 2)
    two_days = check(text + " Urgent svp")
    said = " ".join(f["claim"] for f in two_days["findings"] if f["tool"] == "number_history")
    assert re.search(r"CheckAm l'a vu dans \d+ autres messages à risque", said) and "signalé comme arnaque" not in said


def test_an_archived_case_is_counted_once():
    before = sum(r[0] for r in store.conn().execute("SELECT n FROM monthly_stats"))
    store.add_monthly([{"created": "2026-01-02", "scheme": "t", "verdict": "scam", "superseded_by": "C-x"}, {"created": "2026-01-02", "scheme": "t", "verdict": "scam"}])
    after = sum(r[0] for r in store.conn().execute("SELECT n FROM monthly_stats"))
    store.conn().execute("DELETE FROM monthly_stats WHERE scheme = 't'")
    assert after - before == 1


@pytest.mark.parametrize("text,expect", [
    ("677 00 00 01", "sender"), ("MobileMoney", "sender"), ("my brother", "sender"),
    ("he asked me to send the money back", "answer"), ("Then she called and wanted my code", "answer"), ("il m'a demandé le code", "answer"), ("no", "answer"),
    ("thanks", None), ("How are you", None), ("wow nice", None),
    ("Congratulations you won 500000 FCFA send 5000 to 677000001 to claim your prize today", None),
    ("Send 5000 to 677000000 now", None),
])
def test_without_a_swipe_the_words_decide(text, expect):
    asked = (telegram.time.monotonic(), "You have received 30 000 FCFA", "", "C-1")
    assert telegram.answers_unprompted(asked, text, telegram.wants_check({}, text)) == expect


def test_without_a_question_just_asked_nothing_is_a_follow_up():
    old = (telegram.time.monotonic() - telegram.ASKING_SECONDS - 1, "m", "", "C-1")
    assert telegram.answers_unprompted(None, "677 00 00 01", False) is None
    assert telegram.answers_unprompted(old, "677 00 00 01", False) is None


def test_the_bot_passes_the_case_on_and_asks_only_once(monkeypatch):
    ran = []
    monkeypatch.setattr(telegram, "_send", lambda *a, **k: None)
    monkeypatch.setattr(telegram, "_chat", lambda *a: None)
    monkeypatch.setattr(telegram, "_check", lambda *a: ran.append(a))
    monkeypatch.setattr(telegram.threading, "Thread", lambda target, args, daemon: type("T", (), {"start": lambda self: target(*args)})())
    say = lambda text, **x: telegram.handle({"message": {"chat": {"id": 4411}, "from": {"language_code": "en"}, "text": text, **x}})
    telegram._remember(4411, [9], "You have received 30 000 FCFA", "", "C-aa", asked=True)
    say("677 00 00 01")
    assert ran[-1][2] == "You have received 30 000 FCFA" and ran[-1][5] == "C-aa"
    n = len(ran)
    say("677 00 00 01")  # the question has been answered: the same words now belong to no case
    assert all(len(a) < 6 or a[5] != "C-aa" for a in ran[n:])
    say("he asked for my code", reply_to_message={"message_id": 9})  # a swipe always finds its case
    assert ran[-1][5] == "C-aa"
    # the reply goes back tied to the questions, and the message itself is left as it was
    assert ran[-1][2] == "You have received 30 000 FCFA" and ran[-1][6]["answers"]["ask"] == "he asked for my code"


def test_an_answer_that_opens_with_yes_or_no_is_an_answer():
    from checkam import telegram
    for said in ("Yes, he asked me to send it back", "Oui, il a demandé mon code", "No, I do not know the person", "Non, je ne connais pas ce numéro"):
        assert telegram.follow_up_kind(said, "") == "answer", said
    for talk in ("Yes thanks a lot", "Non merci beaucoup", "No, how are you?"):
        assert telegram.follow_up_kind(talk, "") == "chat", talk
