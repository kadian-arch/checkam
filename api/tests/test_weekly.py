"""The weekly report makes itself: once a week, for each partner organisation, from that week's records only."""
from datetime import datetime, timedelta, timezone

from checkam import advice, reports, store, weekly

PW = "a long enough passphrase"
MONDAY = "2031-03-10"  # far from every other test's records
NOW = datetime(2031, 3, 10, 7, 0, tzinfo=timezone.utc)


def saved(cid, day, operator="mtn", code="zzwk01", scheme="job", links=(), verdict="scam", amount=5000):
    store.save_check({"id": cid, "created": f"{day}T10:00:00Z", "masked_text": f"weekly {cid}", "verdict": verdict, "confidence": 0.9, "language": "en", "numbers": [code],
                      "links": list(links), "scam_types": [], "campaign_id": None, "run_id": "r", "channel": "text", "operator": operator, "amount_fcfa": amount, "scheme": scheme})


def words(rep):
    return " ".join([b.text for b in rep.blocks] + [str(x) for b in rep.blocks for row in b.rows for x in row])


def test_a_period_counts_only_its_own_days():
    saved("C-aa310001", "2031-02-01")
    saved("C-aa310002", "2031-03-04")
    week = store.analytics(operator="mtn", since="2031-03-03", until=MONDAY)
    assert week["total"] == 1 and week["kept_fcfa"] == 5000 and [x["id"] for x in week["flagged"]] == ["C-aa310002"]
    assert store.analytics(since="2031-03-03", until=MONDAY)["by_operator"] == {"mtn": {"checks": 1, "flagged": 1}}


def test_the_fraud_summary_says_no_more_than_the_days_it_names():
    old = (datetime.now(timezone.utc) - timedelta(days=200)).strftime("%Y-%m-%d")
    saved("C-aa310009", old, operator="camtel", code="zzwk99")
    assert "Nobody" in words(reports.period(7, "camtel")) or "zzwk99" not in words(reports.period(7, "camtel"))
    assert "zzwk99" in words(reports.period(366, "camtel"))


def test_the_weekly_report_says_what_changed_and_what_is_new():
    saved("C-aa310003", "2031-03-05", code="zzwk02", scheme="prize", links=("prize-example.xyz",))
    saved("C-aa310005", "2031-03-06", code="zzwk02", scheme="prize")
    text = words(reports.weekly("MTN", "mtn", MONDAY))
    assert "3 March 2031 to 9 March 2031" in " ".join([text, reports.weekly("MTN", "mtn", MONDAY).subject])
    assert "zzwk02" in text and "prize-example.xyz" in text and "no, it is new" in text
    assert "Beware of a fake prize." in text and "Attention : un faux gain." in text  # ready to share, in both languages
    assert "C-aa310001" not in text  # a month earlier


def test_an_operator_never_gets_the_records_of_another():
    saved("C-aa310004", "2031-03-06", operator="orange", code="zzwk77")
    assert "zzwk77" not in words(reports.weekly("MTN", "mtn", MONDAY))
    assert "zzwk77" in words(reports.weekly("DGSN", "", MONDAY))


def test_every_organisation_gets_one_report_a_week_and_nobody_gets_two(monkeypatch):
    store.add_analyst("one@weekly.example", PW, "One", "Weekly Police", role="regulator")
    store.add_analyst("two@weekly.example", PW, "Two", "weekly police", role="regulator")
    monkeypatch.setattr(store, "now", lambda: "2031-03-10T07:00:00Z")
    said = []
    made = weekly.run(tell=lambda audience, text, link="", fr="": said.append((audience, text)), now=NOW)
    mine = [r for r in store.reports_list("Weekly Police") if r["kind"] == "weekly"]
    assert sorted(r["lang"] for r in mine) == ["en", "fr"] and all(r["id"] in made and r["has_copy"] and r["issued_name"] == weekly.BY for r in mine)
    assert ("org:weekly police" in [a for a, _ in said]) and any("Weekly Police" in t and "week of 3 March 2031" in t for _, t in said)
    assert "desk" not in [a for a, _ in said]  # another organisation never hears about this one's report
    assert weekly.run(tell=lambda *a, **k: None, now=NOW) == []
    assert weekly.due("Weekly Police", "2031-03-17")


def test_the_week_starts_on_monday_in_cameroon():
    assert weekly.this_monday(datetime(2031, 3, 9, 22, 30, tzinfo=timezone.utc)) == "2031-03-03"
    assert weekly.this_monday(datetime(2031, 3, 9, 23, 30, tzinfo=timezone.utc)) == MONDAY


def test_each_scheme_has_a_warning_to_share_in_both_languages():
    for kind in advice.SCHEMES:
        for lang in ("en", "fr"):
            do, dont = advice.steps("scam", kind, {"text": "", "asks": [], "brands": [], "links": [], "numbers": []}, lang, "", None)
            assert do and advice.label(kind, lang)
